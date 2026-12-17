"""End-to-end tests for the members REST API.

These exercise the real authentication path (OAuth2 bearer tokens) and the
object/row-level permission model, mirroring the guarantees of
``members/tests/rules.py`` but through the HTTP API.
"""

import base64
import hashlib
import secrets
import time
from functools import partial
from urllib.parse import parse_qs
from urllib.parse import urlencode
from urllib.parse import urlparse

from contrib.testing import ApiTestMixin
from contrib.testing import grant_permissions
from contrib.testing import make_member_user
from django.conf import settings
from django.contrib.auth.models import User
from django.core import mail
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings
from django.test import TestCase
from django.utils import timezone
from members.models import DIVERSE
from members.models import Group
from members.models import Member
from oauth2_provider.models import get_access_token_model
from oauth2_provider.models import get_application_model

Application = get_application_model()
AccessToken = get_access_token_model()

CLIENT_ID = "kompass-frontend-dev"
# The provider is mounted inside i18n_patterns, where every registered
# client already expects it.
OAUTH_BASE = "/de/o"
REDIRECT_URI = "https://kompass.example.org/callback"


grant = partial(grant_permissions, app_label="members")


class MembersApiTestCase(ApiTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.owner_user, cls.owner = make_member_user("owner")
        cls.other_user, cls.other = make_member_user("other")
        cls.admin_user, cls.admin = make_member_user("admin")
        cls.admin_user = grant(
            cls.admin_user,
            "list_global_member",
            "view_global_member",
            "view_group",
        )
        cls.group = Group.objects.create(name="Alpenfuechse", year_from=2010, year_to=2015)

    # --- list scoping -----------------------------------------------------

    def test_list_scoped_to_self_without_permissions(self):
        r = self.client.get("/api/members/", **self.auth(self.owner_user))
        self.assertEqual(r.status_code, 200)
        ids = {m["id"] for m in r.json()}
        self.assertEqual(ids, {self.owner.pk})

    def test_list_all_with_global_permission(self):
        r = self.client.get("/api/members/", **self.auth(self.admin_user))
        self.assertEqual(r.status_code, 200)
        ids = {m["id"] for m in r.json()}
        self.assertEqual(ids, {self.owner.pk, self.other.pk, self.admin.pk})

    # --- object retrieval -------------------------------------------------

    def test_retrieve_self_allowed(self):
        r = self.client.get("/api/members/{}".format(self.owner.pk), **self.auth(self.owner_user))
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["id"], self.owner.pk)
        self.assertEqual(body["name"], self.owner.name)

    def test_retrieve_other_forbidden(self):
        r = self.client.get("/api/members/{}".format(self.other.pk), **self.auth(self.owner_user))
        self.assertEqual(r.status_code, 403)

    def test_retrieve_other_allowed_with_global_permission(self):
        r = self.client.get("/api/members/{}".format(self.other.pk), **self.auth(self.admin_user))
        self.assertEqual(r.status_code, 200)

    # --- groups -----------------------------------------------------------

    def test_groups_scoped_to_led_groups_without_permission(self):
        """A leader without ``view_group`` still sees the groups they lead.

        The dashboard builds "Meine Gruppen" from this list, so refusing it
        outright rendered as "Du leitest aktuell keine Gruppe." — a false
        statement rather than a permission error.
        """
        self.group.leiters.add(self.owner)
        Group.objects.create(name="Steinboecke", year_from=2010, year_to=2015)
        r = self.client.get("/api/members/groups", **self.auth(self.owner_user))
        self.assertEqual(r.status_code, 200)
        self.assertEqual([g["name"] for g in r.json()], ["Alpenfuechse"])

    def test_groups_empty_without_permission_and_without_led_groups(self):
        r = self.client.get("/api/members/groups", **self.auth(self.owner_user))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), [])

    def test_groups_empty_for_account_without_member(self):
        bare = User.objects.create_user(username="bare", password="secret", is_staff=True)
        r = self.client.get("/api/members/groups", **self.auth(bare))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), [])

    def test_group_leiters_carry_only_an_id_and_a_name(self):
        # The field is typed MemberRef, not MemberBrief: a group listing has no
        # business shipping every youth leader's birth date, email and phone.
        self.group.leiters.add(self.owner)
        r = self.client.get("/api/members/groups", **self.auth(self.admin_user))
        self.assertEqual(r.status_code, 200)
        group = next(g for g in r.json() if g["id"] == self.group.pk)
        self.assertEqual(group["leiters"], [{"id": self.owner.pk, "name": self.owner.name}])

    def test_groups_listed_with_permission(self):
        r = self.client.get("/api/members/groups", **self.auth(self.admin_user))
        self.assertEqual(r.status_code, 200)
        names = {g["name"] for g in r.json()}
        self.assertIn("Alpenfuechse", names)

    # --- OAuth2 Authorization-Code + PKCE login (the SPA's flow) ----------

    def _pkce_pair(self):
        """A verifier and its S256 challenge, exactly as the SPA derives them."""
        verifier = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode()
        digest = hashlib.sha256(verifier.encode("ascii")).digest()
        challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
        return verifier, challenge

    def _authorize(self, challenge, redirect_uri):
        """Run the authorize leg as a logged-in user; returns the code."""
        self.client.force_login(self.owner_user)
        # Where OIDC is configured, `SessionRefresh` bounces any session whose
        # id token has expired back to the provider — and a `force_login`
        # session has no token at all. A real browser arrives here just after
        # signing in, so give the session the freshness that login would leave.
        session = self.client.session
        session["oidc_id_token_expiration"] = time.time() + 3600
        session.save()
        res = self.client.get(
            OAUTH_BASE + "/authorize/",
            {
                "response_type": "code",
                "client_id": CLIENT_ID,
                "redirect_uri": redirect_uri,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "scope": "profile email",
            },
        )
        # skip_authorization means the provider redirects straight back rather
        # than rendering a consent form for our own first-party frontend.
        self.assertEqual(res.status_code, 302, res.content)
        self.client.logout()
        return parse_qs(urlparse(res["Location"]).query)["code"][0]

    def test_authorization_code_pkce_login_then_api_access(self):
        call_command("ensure_frontend_oauth_app", "--redirect-uri", REDIRECT_URI)
        verifier, challenge = self._pkce_pair()
        code = self._authorize(challenge, REDIRECT_URI)

        res = self.client.post(
            OAUTH_BASE + "/token/",
            data=urlencode(
                {
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": REDIRECT_URI,
                    "client_id": CLIENT_ID,
                    "code_verifier": verifier,
                }
            ),
            content_type="application/x-www-form-urlencoded",
        )
        self.assertEqual(res.status_code, 200, res.content)
        token = res.json()["access_token"]

        r = self.client.get("/api/members/", HTTP_AUTHORIZATION="Bearer {}".format(token))
        self.assertEqual(r.status_code, 200)
        self.assertEqual({m["id"] for m in r.json()}, {self.owner.pk})

    def test_authorization_code_without_verifier_is_refused(self):
        # The whole point of PKCE: a stolen code is useless on its own.
        call_command("ensure_frontend_oauth_app", "--redirect-uri", REDIRECT_URI)
        _verifier, challenge = self._pkce_pair()
        code = self._authorize(challenge, REDIRECT_URI)

        res = self.client.post(
            OAUTH_BASE + "/token/",
            data=urlencode(
                {
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": REDIRECT_URI,
                    "client_id": CLIENT_ID,
                }
            ),
            content_type="application/x-www-form-urlencoded",
        )
        self.assertEqual(res.status_code, 400, res.content)

    def test_authorization_code_with_wrong_verifier_is_refused(self):
        call_command("ensure_frontend_oauth_app", "--redirect-uri", REDIRECT_URI)
        _verifier, challenge = self._pkce_pair()
        code = self._authorize(challenge, REDIRECT_URI)
        other_verifier, _ = self._pkce_pair()

        res = self.client.post(
            OAUTH_BASE + "/token/",
            data=urlencode(
                {
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": REDIRECT_URI,
                    "client_id": CLIENT_ID,
                    "code_verifier": other_verifier,
                }
            ),
            content_type="application/x-www-form-urlencoded",
        )
        self.assertEqual(res.status_code, 400, res.content)

    def test_password_grant_is_no_longer_accepted(self):
        # The SPA no longer handles passwords, and neither should the provider.
        call_command("ensure_frontend_oauth_app", "--redirect-uri", REDIRECT_URI)
        self.owner_user.set_password("secret123")
        self.owner_user.save()

        res = self.client.post(
            OAUTH_BASE + "/token/",
            data=urlencode(
                {
                    "grant_type": "password",
                    "username": self.owner_user.username,
                    "password": "secret123",
                    "client_id": CLIENT_ID,
                }
            ),
            content_type="application/x-www-form-urlencoded",
        )
        self.assertNotEqual(res.status_code, 200)

    def test_anonymous_authorize_is_sent_to_the_configured_login(self):
        call_command("ensure_frontend_oauth_app", "--redirect-uri", REDIRECT_URI)
        _verifier, challenge = self._pkce_pair()
        res = self.client.get(
            OAUTH_BASE + "/authorize/",
            {
                "response_type": "code",
                "client_id": CLIENT_ID,
                "redirect_uri": REDIRECT_URI,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "scope": "profile email",
            },
        )
        self.assertEqual(res.status_code, 302)
        self.assertTrue(res["Location"].startswith(settings.LOGIN_URL), res["Location"])

    def test_ensure_frontend_oauth_app_adds_a_new_origin(self):
        # A deployment re-runs the command to register another frontend origin;
        # the one already registered has to survive it.
        call_command("ensure_frontend_oauth_app", "--redirect-uri", REDIRECT_URI)
        call_command(
            "ensure_frontend_oauth_app",
            "--redirect-uri",
            "https://neu.example.org/callback",
        )
        app = Application.objects.get(client_id=CLIENT_ID)
        self.assertEqual(Application.objects.filter(client_id=CLIENT_ID).count(), 1)
        self.assertIn(REDIRECT_URI, app.redirect_uris.split())
        self.assertIn("https://neu.example.org/callback", app.redirect_uris.split())
        self.assertEqual(app.client_type, Application.CLIENT_PUBLIC)
        self.assertEqual(app.authorization_grant_type, Application.GRANT_AUTHORIZATION_CODE)

    def test_ensure_frontend_oauth_app_run_bare_keeps_production_uris(self):
        # The command name invites an argument-less run. That must not replace a
        # configured production origin with the local development defaults.
        call_command("ensure_frontend_oauth_app", "--redirect-uri", REDIRECT_URI)
        call_command("ensure_frontend_oauth_app")
        app = Application.objects.get(client_id=CLIENT_ID)
        self.assertEqual(app.redirect_uris.split(), [REDIRECT_URI])

    def test_ensure_frontend_oauth_app_creates_with_dev_defaults(self):
        Application.objects.filter(client_id=CLIENT_ID).delete()
        call_command("ensure_frontend_oauth_app")
        app = Application.objects.get(client_id=CLIENT_ID)
        self.assertIn("http://localhost:5173/callback", app.redirect_uris.split())

    @override_settings(FRONTEND_OAUTH_CLIENT_ID="kompass-spa")
    def test_ensure_frontend_oauth_app_registers_the_configured_client(self):
        # The entrypoint passes no client id: the one the provider enforces PKCE
        # for (`[oauth] frontend_client_id`) is the one that gets the URIs.
        call_command("ensure_frontend_oauth_app", "--redirect-uri", REDIRECT_URI)
        app = Application.objects.get(client_id="kompass-spa")
        self.assertEqual(app.redirect_uris.split(), [REDIRECT_URI])
        self.assertFalse(Application.objects.filter(client_id=CLIENT_ID).exists())

    @override_settings(FRONTEND_OAUTH_CLIENT_ID="kompass-spa")
    def test_ensure_frontend_oauth_app_explicit_client_id_wins(self):
        call_command(
            "ensure_frontend_oauth_app", "--client-id", "other", "--redirect-uri", REDIRECT_URI
        )
        self.assertTrue(Application.objects.filter(client_id="other").exists())
        self.assertFalse(Application.objects.filter(client_id="kompass-spa").exists())

    def test_ensure_frontend_oauth_app_replace_drops_the_others(self):
        # The entrypoint's run: what lingered from a bare run (the dev defaults)
        # or from an origin given up is unregistered.
        Application.objects.filter(client_id=CLIENT_ID).delete()
        call_command("ensure_frontend_oauth_app")
        call_command(
            "ensure_frontend_oauth_app",
            "--replace",
            "--redirect-uri",
            REDIRECT_URI,
            "--redirect-uri",
            REDIRECT_URI,
        )
        app = Application.objects.get(client_id=CLIENT_ID)
        self.assertEqual(app.redirect_uris.split(), [REDIRECT_URI])

    @override_settings(FRONTEND_BASE_URL="https://jdav-town.de/")
    def test_ensure_frontend_oauth_app_deployment_default_adds_the_main_domain(self):
        # The entrypoint's run without FRONTEND_OAUTH_REDIRECT_URIS: a fresh
        # install can sign in on its main domain, and the URIs an installation
        # registered itself stay.
        Application.objects.filter(client_id=CLIENT_ID).delete()
        call_command("ensure_frontend_oauth_app", "--deployment-default")
        app = Application.objects.get(client_id=CLIENT_ID)
        self.assertEqual(app.redirect_uris.split(), ["https://jdav-town.de/callback"])
        call_command("ensure_frontend_oauth_app", "--redirect-uri", REDIRECT_URI)
        call_command("ensure_frontend_oauth_app", "--deployment-default")
        app.refresh_from_db()
        self.assertEqual(app.redirect_uris.split(), ["https://jdav-town.de/callback", REDIRECT_URI])

    @override_settings(FRONTEND_BASE_URL="", PROTOCOL="https", BASE_URL="jdav-town.de")
    def test_ensure_frontend_oauth_app_deployment_default_without_frontend_base_url(self):
        Application.objects.filter(client_id=CLIENT_ID).delete()
        call_command("ensure_frontend_oauth_app", "--deployment-default")
        app = Application.objects.get(client_id=CLIENT_ID)
        self.assertEqual(app.redirect_uris.split(), ["https://jdav-town.de/callback"])

    def test_ensure_frontend_oauth_app_replace_needs_a_uri(self):
        call_command("ensure_frontend_oauth_app", "--redirect-uri", REDIRECT_URI)
        with self.assertRaisesMessage(CommandError, "--replace needs at least one"):
            call_command("ensure_frontend_oauth_app", "--replace")
        app = Application.objects.get(client_id=CLIENT_ID)
        self.assertEqual(app.redirect_uris.split(), [REDIRECT_URI])

    def test_ensure_frontend_oauth_app_refuses_malformed_uris(self):
        cases = {
            "": "is not an absolute",
            "neu.example.org/callback": "is not an absolute",
            "ftp://neu.example.org/callback": "is not an absolute",
            "https:///callback": "is not an absolute",
            "http://[::1/callback": "is not a URL",
            "https://neu.example.org/callback#x": "has a fragment",
            "https://neu.example.org/callback#": "has a fragment",
            "https://neu.example.org/call back": "contains whitespace",
        }
        for uri, problem in cases.items():
            with self.subTest(uri=uri):
                with self.assertRaisesMessage(CommandError, problem):
                    call_command("ensure_frontend_oauth_app", "--replace", "--redirect-uri", uri)
        self.assertFalse(Application.objects.filter(client_id=CLIENT_ID).exists())

    # --- member update (write) -------------------------------------------

    def test_update_self_allowed(self):
        r = self.client.patch(
            "/api/members/{}".format(self.owner.pk),
            data={"phone_number": "+49 111", "town": "Ludwigsburg"},
            content_type="application/json",
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 200)
        self.owner.refresh_from_db()
        self.assertEqual(self.owner.phone_number, "+49 111")
        self.assertEqual(self.owner.town, "Ludwigsburg")

    def test_update_null_on_blank_string_field_coerced(self):
        # ``iban`` is ``blank=True, null=False``; an explicit ``null`` from the
        # client must be stored as "" rather than raising an IntegrityError.
        r = self.client.patch(
            "/api/members/{}".format(self.owner.pk),
            data={"iban": None},
            content_type="application/json",
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 200)
        self.owner.refresh_from_db()
        self.assertEqual(self.owner.iban, "")

    def test_update_other_forbidden(self):
        r = self.client.patch(
            "/api/members/{}".format(self.other.pk),
            data={"phone_number": "+49 222"},
            content_type="application/json",
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 403)
        self.other.refresh_from_db()
        self.assertNotEqual(self.other.phone_number, "+49 222")

    # --- excursions -------------------------------------------------------

    def test_excursion_listing_scoped_to_leadership(self):
        from members.models import Freizeit
        from members.models import GEMEINSCHAFTS_TOUR

        excursion = Freizeit.objects.create(
            name="Zugspitze", tour_type=GEMEINSCHAFTS_TOUR, kilometers_traveled=10, difficulty=1
        )
        excursion.jugendleiter.add(self.owner)

        # The leader sees it...
        r = self.client.get("/api/members/excursions", **self.auth(self.owner_user))
        self.assertEqual(r.status_code, 200)
        self.assertEqual({e["id"] for e in r.json()}, {excursion.pk})

        # ...an unrelated member does not.
        r = self.client.get("/api/members/excursions", **self.auth(self.other_user))
        self.assertEqual(r.json(), [])

    def test_excursion_detail_authorized(self):
        from members.models import Freizeit
        from members.models import GEMEINSCHAFTS_TOUR

        excursion = Freizeit.objects.create(
            name="Zugspitze", tour_type=GEMEINSCHAFTS_TOUR, kilometers_traveled=10, difficulty=1
        )
        excursion.jugendleiter.add(self.owner)

        r = self.client.get(
            "/api/members/excursions/{}".format(excursion.pk), **self.auth(self.owner_user)
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["code"], excursion.code)

        r = self.client.get(
            "/api/members/excursions/{}".format(excursion.pk), **self.auth(self.other_user)
        )
        self.assertEqual(r.status_code, 403)

    # --- trainings --------------------------------------------------------

    def test_training_retrieve_own_vs_other(self):
        from members.models import MemberTraining
        from members.models import TrainingCategory

        category = TrainingCategory.objects.create(name="Grundkurs", permission_needed=False)
        training = MemberTraining.objects.create(
            member=self.owner, title="Kletterkurs", category=category
        )

        # The owner may view their own training (is_oneself)...
        r = self.client.get(
            "/api/members/trainings/{}".format(training.pk), **self.auth(self.owner_user)
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["category"], "Grundkurs")

        # ...another member may not.
        r = self.client.get(
            "/api/members/trainings/{}".format(training.pk), **self.auth(self.other_user)
        )
        self.assertEqual(r.status_code, 403)

    # --- workflow actions -------------------------------------------------

    def make_unconfirmed(self, prename, mail_confirmed=True):
        """An unconfirmed registration (``confirmed=False`` → in the proxy qs)."""
        return Member.objects.create(
            prename=prename,
            lastname="Reg",
            birth_date=timezone.now().date(),
            email=settings.TEST_MAIL,
            gender=DIVERSE,
            confirmed=False,
            confirmed_mail=mail_confirmed,
            confirmed_alternative_mail=mail_confirmed,
        )

    def test_request_echo_self_allowed(self):
        r = self.client.post(
            "/api/members/{}/request-echo".format(self.owner.pk), **self.auth(self.owner_user)
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(len(mail.outbox) >= 1)

    def test_request_echo_other_forbidden(self):
        r = self.client.post(
            "/api/members/{}/request-echo".format(self.other.pk), **self.auth(self.owner_user)
        )
        self.assertEqual(r.status_code, 403)

    def test_request_echo_without_newsletter_sends_mail(self):
        # The newsletter opt-out covers bulk mail, not the echo (Feedback #8).
        self.owner.gets_newsletter = False
        self.owner.save()
        mail.outbox = []
        r = self.client.post(
            "/api/members/{}/request-echo".format(self.owner.pk), **self.auth(self.owner_user)
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(len(mail.outbox), 1)
        self.owner.refresh_from_db()
        self.assertFalse(self.owner.gets_newsletter)

    def test_unconfirm_self_allowed(self):
        r = self.client.post(
            "/api/members/{}/unconfirm".format(self.owner.pk), **self.auth(self.owner_user)
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.owner.refresh_from_db()
        self.assertFalse(self.owner.confirmed)

    def test_unconfirm_other_forbidden(self):
        r = self.client.post(
            "/api/members/{}/unconfirm".format(self.other.pk), **self.auth(self.owner_user)
        )
        self.assertEqual(r.status_code, 403)

    def test_invite_as_user_forbidden_without_permission(self):
        r = self.client.post(
            "/api/members/{}/invite-as-user".format(self.other.pk), **self.auth(self.owner_user)
        )
        self.assertEqual(r.status_code, 403)

    def test_invite_as_user_success(self):
        from django.core import mail

        inviter = grant(self.admin_user, "may_invite_as_user")
        domain = settings.ALLOWED_EMAIL_DOMAINS_FOR_INVITE_AS_USER[0]
        member = Member.objects.create(
            prename="Invitee",
            lastname="Test",
            birth_date=timezone.now().date(),
            email="invitee@{}".format(domain),
            gender=DIVERSE,
        )
        r = self.client.post(
            "/api/members/{}/invite-as-user".format(member.pk), **self.auth(inviter)
        )
        self.assertEqual(r.status_code, 204, r.content)
        self.assertEqual(r.content, b"")
        member.refresh_from_db()
        self.assertTrue(member.invite_as_user_key)
        self.assertTrue(len(mail.outbox) >= 1)

    def test_invite_and_reset_need_to_view_the_member(self):
        # The admin only offers these on members the caller can open; the
        # global ``may_invite_as_user`` alone does not reach any member.
        from django.core import mail

        domain = settings.ALLOWED_EMAIL_DOMAINS_FOR_INVITE_AS_USER[0]
        invitee = Member.objects.create(
            prename="Invitee",
            lastname="Test",
            birth_date=timezone.now().date(),
            email="invitee@{}".format(domain),
            gender=DIVERSE,
        )
        account = User.objects.create_user("linked", password="secret")
        linked = Member.objects.create(
            prename="Linked",
            lastname="Test",
            birth_date=timezone.now().date(),
            email="linked@{}".format(domain),
            gender=DIVERSE,
            user=account,
        )
        inviter = grant(self.owner_user, "may_invite_as_user")
        mail.outbox = []
        for member, path in ((invitee, "invite-as-user"), (linked, "request-password-reset")):
            r = self.client.post("/api/members/{}/{}".format(member.pk, path), **self.auth(inviter))
            self.assertEqual(r.status_code, 403, r.content)
            self.assertNotIn(member.email, r.content.decode())
            member.refresh_from_db()
            self.assertEqual(member.invite_as_user_key, "")
        self.assertEqual(mail.outbox, [])

    def test_invite_as_user_rejected_for_external_email(self):
        inviter = grant(self.admin_user, "may_invite_as_user")
        # self.other has the (external) TEST_MAIL address → cannot be invited.
        r = self.client.post(
            "/api/members/{}/invite-as-user".format(self.other.pk), **self.auth(inviter)
        )
        self.assertEqual(r.status_code, 422)

    def test_request_password_reset_requires_linked_user(self):
        inviter = grant(self.admin_user, "may_invite_as_user")
        domain = settings.ALLOWED_EMAIL_DOMAINS_FOR_INVITE_AS_USER[0]
        member = Member.objects.create(
            prename="NoUser",
            lastname="Test",
            birth_date=timezone.now().date(),
            email="nouser@{}".format(domain),
            gender=DIVERSE,
        )
        r = self.client.post(
            "/api/members/{}/request-password-reset".format(member.pk), **self.auth(inviter)
        )
        self.assertEqual(r.status_code, 422)

    def test_confirm_registration_success(self):
        manager = grant(self.admin_user, "may_manage_all_registrations")
        reg = self.make_unconfirmed("Confirmable", mail_confirmed=True)
        r = self.client.post("/api/members/{}/confirm".format(reg.pk), **self.auth(manager))
        self.assertEqual(r.status_code, 200, r.content)
        reg.refresh_from_db()
        self.assertTrue(reg.confirmed)

    def test_confirm_registration_rejected_with_unconfirmed_mail(self):
        manager = grant(self.admin_user, "may_manage_all_registrations")
        reg = self.make_unconfirmed("Pending", mail_confirmed=False)
        r = self.client.post("/api/members/{}/confirm".format(reg.pk), **self.auth(manager))
        self.assertEqual(r.status_code, 422)
        reg.refresh_from_db()
        self.assertFalse(reg.confirmed)

    def test_confirm_registration_forbidden_without_permission(self):
        reg = self.make_unconfirmed("Guarded")
        r = self.client.post("/api/members/{}/confirm".format(reg.pk), **self.auth(self.owner_user))
        self.assertEqual(r.status_code, 403)

    def make_alt_unconfirmed(self, prename, mail_confirmed=True):
        """A registration whose alternative email is set but unconfirmed."""
        reg = self.make_unconfirmed(prename, mail_confirmed=mail_confirmed)
        reg.alternative_email = "alt@example.com"
        reg.confirmed_alternative_mail = False
        reg.save()
        return reg

    def force_confirm(self, reg, user, body):
        return self.client.post(
            "/api/members/{}/force-confirm".format(reg.pk),
            data=body,
            content_type="application/json",
            **self.auth(user),
        )

    def test_force_confirm_registration_success(self):
        manager = grant(self.admin_user, "may_manage_all_registrations")
        reg = self.make_alt_unconfirmed("Override")
        # The plain confirmation is blocked by the alternative email...
        r = self.client.post("/api/members/{}/confirm".format(reg.pk), **self.auth(manager))
        self.assertEqual(r.status_code, 422)
        # ...the override confirms and marks the alternative email confirmed.
        r = self.force_confirm(reg, manager, {"acknowledge": True})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["confirmed_alternative_mail"])
        reg.refresh_from_db()
        self.assertTrue(reg.confirmed)
        self.assertTrue(reg.confirmed_alternative_mail)

    def test_force_confirm_registration_by_object_permission(self):
        # ``change_obj`` admits whoever may change the registration, without
        # ``may_manage_all_registrations`` -- as for the plain confirmation.
        from members.models import PermissionMember

        reg = self.make_alt_unconfirmed("Delegated")
        reg.group.add(self.group)
        PermissionMember.objects.create(member=self.owner).change_groups.add(self.group)
        r = self.force_confirm(reg, self.owner_user, {"acknowledge": True})
        self.assertEqual(r.status_code, 200, r.content)
        reg.refresh_from_db()
        self.assertTrue(reg.confirmed)

    def test_force_confirm_registration_requires_acknowledgement(self):
        manager = grant(self.admin_user, "may_manage_all_registrations")
        reg = self.make_alt_unconfirmed("Hasty")
        for body in ({}, {"acknowledge": False}):
            r = self.force_confirm(reg, manager, body)
            self.assertEqual(r.status_code, 422, r.content)
            self.assertIn("acknowledge", r.json()["errors"])
        reg.refresh_from_db()
        self.assertFalse(reg.confirmed)
        self.assertFalse(reg.confirmed_alternative_mail)

    def test_force_confirm_acknowledgement_must_be_json_true(self):
        """Only a real ``true`` acknowledges; truthy strings and numbers do not."""
        manager = grant(self.admin_user, "may_manage_all_registrations")
        reg = self.make_alt_unconfirmed("Sloppy")
        for value in ("true", "yes", 1):
            r = self.force_confirm(reg, manager, {"acknowledge": value})
            self.assertEqual(r.status_code, 422, r.content)
        reg.refresh_from_db()
        self.assertFalse(reg.confirmed)
        self.assertFalse(reg.confirmed_alternative_mail)

    def test_clearing_unconfirmed_alternative_mail_allows_confirmation(self):
        """Without an alternative address there is nothing left to confirm, so
        clearing a pending one must not leave the registration unconfirmable."""
        manager = grant(self.admin_user, "may_manage_all_registrations")
        for cleared in ("", None):
            reg = self.make_alt_unconfirmed("Cleared")
            reg.request_mail_confirmation(rerequest=False)
            r = self.client.patch(
                "/api/members/registrations/{}".format(reg.pk),
                data={"alternative_email": cleared},
                content_type="application/json",
                **self.auth(manager),
            )
            self.assertEqual(r.status_code, 200, r.content)
            self.assertTrue(r.json()["confirmed_alternative_mail"])
            reg.refresh_from_db()
            self.assertEqual(reg.confirm_alternative_mail_key, "")
            r = self.client.post("/api/members/{}/confirm".format(reg.pk), **self.auth(manager))
            self.assertEqual(r.status_code, 200, r.content)
            reg.refresh_from_db()
            self.assertTrue(reg.confirmed)

    def test_confirm_registration_stuck_without_alternative_mail(self):
        """A row cleared before ``save`` dropped the pending flag can still be
        confirmed: without an alternative address the flag is moot."""
        manager = grant(self.admin_user, "may_manage_all_registrations")
        reg = self.make_unconfirmed("Stuck")
        # ``update`` bypasses ``save``, as the data written before the fix did.
        Member.all_objects.filter(pk=reg.pk).update(
            alternative_email="", confirmed_alternative_mail=False
        )
        r = self.client.post("/api/members/{}/confirm".format(reg.pk), **self.auth(manager))
        self.assertEqual(r.status_code, 200, r.content)
        reg.refresh_from_db()
        self.assertTrue(reg.confirmed)

    def test_force_confirm_registration_rejected_with_unconfirmed_primary_mail(self):
        manager = grant(self.admin_user, "may_manage_all_registrations")
        reg = self.make_alt_unconfirmed("Unreachable", mail_confirmed=False)
        r = self.force_confirm(reg, manager, {"acknowledge": True})
        self.assertEqual(r.status_code, 422)
        reg.refresh_from_db()
        self.assertFalse(reg.confirmed)
        self.assertFalse(reg.confirmed_alternative_mail)

    def test_force_confirm_registration_rejected_without_unconfirmed_alternative_mail(self):
        manager = grant(self.admin_user, "may_manage_all_registrations")
        # No alternative email at all, and one that is already confirmed: the
        # plain confirmation applies, there is nothing to override.
        plain = self.make_unconfirmed("Plain")
        confirmed_alt = self.make_unconfirmed("ConfirmedAlt")
        confirmed_alt.alternative_email = "alt@example.com"
        confirmed_alt.save()
        for reg in (plain, confirmed_alt):
            r = self.force_confirm(reg, manager, {"acknowledge": True})
            self.assertEqual(r.status_code, 422)
            reg.refresh_from_db()
            self.assertFalse(reg.confirmed)

    def test_force_confirm_registration_forbidden_without_permission(self):
        reg = self.make_alt_unconfirmed("Guarded")
        r = self.force_confirm(reg, self.owner_user, {"acknowledge": True})
        self.assertEqual(r.status_code, 403)
        # Viewing all members is not enough either.
        r = self.force_confirm(reg, self.admin_user, {"acknowledge": True})
        self.assertEqual(r.status_code, 403)
        reg.refresh_from_db()
        self.assertFalse(reg.confirmed)
        self.assertFalse(reg.confirmed_alternative_mail)

    def test_force_confirm_confirmed_member_not_found(self):
        manager = grant(self.admin_user, "may_manage_all_registrations")
        r = self.force_confirm(self.other, manager, {"acknowledge": True})
        self.assertEqual(r.status_code, 404)

    def test_request_registration_form_for_registration(self):
        manager = grant(self.admin_user, "may_manage_all_registrations")
        reg = self.make_unconfirmed("Uploader")
        r = self.client.post(
            "/api/members/{}/request-registration-form".format(reg.pk), **self.auth(manager)
        )
        self.assertEqual(r.status_code, 200, r.content)
        reg.refresh_from_db()
        self.assertTrue(reg.upload_registration_form_key)
        self.assertEqual(len(mail.outbox), 1)

    def test_request_registration_form_for_registration_forbidden_without_permission(self):
        reg = self.make_unconfirmed("Guarded")
        r = self.client.post(
            "/api/members/{}/request-registration-form".format(reg.pk),
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 403)
        reg.refresh_from_db()
        self.assertFalse(reg.upload_registration_form_key)
        self.assertEqual(len(mail.outbox), 0)

    def test_request_registration_form_for_member_needs_member_permission(self):
        # Managing registrations does not reach confirmed members.
        manager = grant(self.admin_user, "may_manage_all_registrations")
        r = self.client.post(
            "/api/members/{}/request-registration-form".format(self.other.pk),
            **self.auth(manager),
        )
        self.assertEqual(r.status_code, 403)
        self.assertEqual(len(mail.outbox), 0)

    def test_request_registration_form_unknown_member(self):
        manager = grant(self.admin_user, "may_manage_all_registrations")
        r = self.client.post("/api/members/999999/request-registration-form", **self.auth(manager))
        self.assertEqual(r.status_code, 404)

    def test_demote_to_waiter_success(self):
        from members.models import MemberWaitingList

        manager = grant(self.admin_user, "may_manage_all_registrations")
        reg = self.make_unconfirmed("Demotable")
        r = self.client.post(
            "/api/members/{}/demote-to-waiter".format(reg.pk), **self.auth(manager)
        )
        self.assertEqual(r.status_code, 204, r.content)
        self.assertFalse(Member.objects.filter(pk=reg.pk).exists())
        self.assertTrue(MemberWaitingList.objects.filter(prename="Demotable").exists())

    def test_request_mail_confirmation_success(self):
        from django.core import mail

        manager = grant(self.admin_user, "may_manage_all_registrations")
        reg = self.make_unconfirmed("Reminded", mail_confirmed=False)
        r = self.client.post(
            "/api/members/{}/request-mail-confirmation".format(reg.pk), **self.auth(manager)
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(len(mail.outbox) >= 1)
