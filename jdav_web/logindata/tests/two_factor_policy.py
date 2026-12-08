"""A mandatory second factor: the precedence, its enforcement, and who may change it."""

import datetime
import json
import time
import uuid

from contrib.api.auth import NO_ACCESS
from contrib.api.auth import NO_ACCESS_CODE
from contrib.api.auth import SETUP_REQUIRED
from contrib.api.auth import user_for_token
from contrib.api.perms import Forbidden
from django.conf import settings
from django.contrib.auth.models import Permission
from django.contrib.auth.models import User
from django.core import mail
from django.test import override_settings
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from logindata import login_views
from logindata import two_factor
from logindata.api.two_factor_router import LAST_FACTOR
from logindata.login_views import PENDING_KEY
from logindata.models import AuthGroup
from logindata.models import GroupTwoFactorPolicy
from logindata.models import PersonalAccessToken
from logindata.models import TOTPDevice
from logindata.models import TwoFactorAttempts
from logindata.models import TwoFactorElevation
from logindata.models import UserTwoFactorPolicy
from logindata.models import WebAuthnCredential
from logindata.rights import EXEMPT_GROUP
from logindata.rights import EXEMPT_OWN_ACCOUNT
from logindata.rights import MEMBER_RIGHTS
from logindata.rights import SUPERUSER_ACCOUNT
from members.models import DIVERSE
from members.models import Group as MemberGroup
from members.models import Member
from oauth2_provider.models import get_access_token_model
from oauth2_provider.models import get_application_model

from .api_two_factor import add_member
from .authenticator import SoftAuthenticator
from .two_factor import add_key
from .two_factor import add_totp
from .two_factor import local_login
from .two_factor import next_code

AccessToken = get_access_token_model()
Application = get_application_model()
PASSWORD = "ein-langes-pw-42"
REQUIRED = "required"
NOT_REQUIRED = "not_required"
INHERIT = "inherit"

mandatory = override_settings(TWO_FACTOR_REQUIRED=True)


def group_with(name, setting=None, *users):
    group = AuthGroup.objects.create(name=name)
    if setting:
        two_factor.set_group_requirement(group, setting)
    for user in users:
        user.groups.add(group)
    return group


def grant(user, *perms):
    for perm in perms:
        app_label, codename = perm.split(".")
        user.user_permissions.add(
            Permission.objects.get(content_type__app_label=app_label, codename=codename)
        )
    return User.objects.get(pk=user.pk)


def lead_a_group(user):
    member = Member.objects.create(
        prename="Jule", lastname="Leiter", gender=DIVERSE, email="j@example.org", user=user
    )
    MemberGroup.objects.create(name="Gemsen").leiters.add(member)


@local_login
class PrecedenceTestCase(TestCase):
    """``mandatory_for``: the account, then its groups, then the configured default."""

    def setUp(self):
        self.user = User.objects.create_user("person", password=PASSWORD)

    def assertRequirement(self, mandatory, source, groups=()):
        self.assertEqual(two_factor.requirement(self.user), (mandatory, source, list(groups)))
        self.assertEqual(two_factor.mandatory_for(self.user), mandatory)

    def test_the_default_applies_without_any_setting(self):
        self.assertRequirement(False, "default")
        with mandatory:
            self.assertRequirement(True, "default")

    def test_inheriting_groups_leave_it_to_the_default(self):
        group_with("Alle", INHERIT, self.user)
        with mandatory:
            self.assertRequirement(True, "default")

    def test_a_group_requiring_it_makes_it_mandatory(self):
        group_with("Kasse", REQUIRED, self.user)
        self.assertRequirement(True, "group", ["Kasse"])

    def test_a_group_exempting_it_overrides_the_default(self):
        group_with("Gäste", NOT_REQUIRED, self.user)
        with mandatory:
            self.assertRequirement(False, "group", ["Gäste"])

    def test_requiring_beats_exempting_among_groups(self):
        group_with("Gäste", NOT_REQUIRED, self.user)
        group_with("Kasse", REQUIRED, self.user)
        group_with("Admin", REQUIRED, self.user)
        self.assertRequirement(True, "group", ["Admin", "Kasse"])

    def test_the_accounts_own_setting_comes_first(self):
        group_with("Kasse", REQUIRED, self.user)
        two_factor.set_own_requirement(self.user, NOT_REQUIRED)
        with mandatory:
            self.assertRequirement(False, "user")
        two_factor.set_own_requirement(self.user, REQUIRED)
        group_with("Gäste", NOT_REQUIRED, self.user)
        self.assertRequirement(True, "user")

    def test_inherit_keeps_no_row(self):
        group = group_with("Kasse", REQUIRED)
        two_factor.set_own_requirement(self.user, REQUIRED)
        two_factor.set_own_requirement(self.user, INHERIT)
        two_factor.set_group_requirement(group, INHERIT)
        self.assertFalse(UserTwoFactorPolicy.objects.exists())
        self.assertFalse(GroupTwoFactorPolicy.objects.exists())
        self.assertEqual(two_factor.own_requirement(self.user), INHERIT)
        self.assertEqual(two_factor.group_requirement(group), INHERIT)

    @override_settings(OIDC_ENABLED=True, TWO_FACTOR_REQUIRED=True)
    def test_nothing_is_mandatory_where_the_identity_provider_signs_in(self):
        two_factor.set_own_requirement(self.user, REQUIRED)
        self.assertRequirement(False, None)
        self.assertFalse(two_factor.needs_setup(self.user))
        self.assertFalse(two_factor.required_for(self.user))

    def test_the_login_needs_a_second_step_with_a_factor_or_the_duty_to_have_one(self):
        self.assertFalse(two_factor.required_for(self.user))
        with mandatory:
            self.assertTrue(two_factor.required_for(self.user))
            self.assertTrue(two_factor.needs_setup(self.user))
            add_totp(self.user)
            self.assertTrue(two_factor.required_for(self.user))
            self.assertFalse(two_factor.needs_setup(self.user))

    def test_weakening(self):
        self.assertTrue(two_factor.weakens(REQUIRED, INHERIT))
        self.assertTrue(two_factor.weakens(INHERIT, NOT_REQUIRED))
        self.assertFalse(two_factor.weakens(NOT_REQUIRED, INHERIT))
        self.assertFalse(two_factor.weakens(INHERIT, REQUIRED))
        self.assertFalse(two_factor.weakens(REQUIRED, REQUIRED))


@local_login
@mandatory
class ForcedSetupTestCase(TestCase):
    """A correct password of an account that must have a factor leads to setting one up."""

    def setUp(self):
        self.user = User.objects.create_user("pflicht", password=PASSWORD)

    def password(self, next_url=""):
        data = {"username": "pflicht", "password": PASSWORD}
        if next_url:
            data["next"] = next_url
        return self.client.post("/accounts/login/", data)

    def secret(self):
        return two_factor.decrypt_secret(self.client.session[PENDING_KEY]["secret"])

    def assertNotLoggedIn(self):
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_the_password_leads_to_the_setup_only(self):
        r = self.password()
        self.assertRedirects(r, "/accounts/login/two-factor/setup/", fetch_redirect_response=False)
        self.assertNotLoggedIn()
        self.assertEqual(self.client.get("/de/kompass/").status_code, 302)
        page = self.client.get("/accounts/login/two-factor/setup/")
        self.assertContains(page, "<svg")
        self.assertContains(page, self.secret())
        self.assertContains(page, "data-webauthn-create")
        # The same secret until it is used.
        page = self.client.get("/accounts/login/two-factor/setup/")
        self.assertEqual(page.context["secret"], self.secret())
        # It may take longer than the second step.
        pending = self.client.session[PENDING_KEY]
        self.assertGreater(pending["expires"], time.time() + settings.TWO_FACTOR_PENDING_SECONDS)

    def test_an_app_shows_the_recovery_codes_before_the_login(self):
        token = AccessToken.objects.create(
            user=self.user,
            token="alt",
            expires=timezone.now() + datetime.timedelta(hours=1),
            scope="read",
        )
        self.password(next_url="/de/kompass/members/")
        self.client.get("/accounts/login/two-factor/setup/")
        r = self.client.post(
            "/accounts/login/two-factor/setup/",
            {"method": "totp", "name": "Handy", "code": next_code(self.secret())},
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.context["codes"]), two_factor.RECOVERY_CODE_COUNT)
        self.assertContains(r, r.context["codes"][0])
        self.assertNotLoggedIn()
        self.assertEqual(TOTPDevice.objects.get(user=self.user).name, "Handy")
        self.assertFalse(AccessToken.objects.filter(pk=token.pk).exists())
        # Shown once: reloading the page goes on without them.
        r = self.client.get("/accounts/login/two-factor/setup/")
        self.assertEqual(r.context["codes"], [])
        self.assertNotLoggedIn()
        r = self.client.post("/accounts/login/two-factor/setup/")
        self.assertEqual(r["Location"], "/de/kompass/members/")
        self.assertEqual(self.client.session["_auth_user_id"], str(self.user.pk))
        self.assertNotIn(PENDING_KEY, self.client.session)

    def test_an_empty_name_gets_a_default(self):
        self.password()
        self.client.get("/accounts/login/two-factor/setup/")
        self.client.post(
            "/accounts/login/two-factor/setup/",
            {"method": "totp", "name": " ", "code": next_code(self.secret())},
        )
        self.assertEqual(TOTPDevice.objects.get(user=self.user).name, "Authenticator-App")

    def test_a_security_key_can_be_set_up_instead(self):
        self.password()
        self.client.get("/accounts/login/two-factor/setup/")
        options = self.client.post("/accounts/login/two-factor/setup/options/").json()
        credential = SoftAuthenticator().create(options["publicKey"])
        r = self.client.post(
            "/accounts/login/two-factor/setup/",
            {"method": "webauthn", "name": "", "credential": json.dumps(credential)},
        )
        self.assertEqual(len(r.context["codes"]), two_factor.RECOVERY_CODE_COUNT)
        self.assertEqual(
            WebAuthnCredential.objects.get(user=self.user).name, "Sicherheitsschlüssel"
        )
        self.client.post("/accounts/login/two-factor/setup/")
        self.assertEqual(self.client.session["_auth_user_id"], str(self.user.pk))

    def test_a_key_that_does_not_verify_is_refused(self):
        self.password()
        options = self.client.post("/accounts/login/two-factor/setup/options/").json()
        credential = SoftAuthenticator().create(options["publicKey"])
        credential["response"]["clientDataJSON"] = "kaputt"
        r = self.client.post(
            "/accounts/login/two-factor/setup/",
            {"method": "webauthn", "credential": json.dumps(credential)},
        )
        self.assertEqual(r.context["error"], login_views.WRONG)
        # Without a challenge, or without an answer, nothing either.
        for data in ({"credential": json.dumps(credential)}, {"credential": "kein json"}):
            r = self.client.post(
                "/accounts/login/two-factor/setup/", {"method": "webauthn", **data}
            )
            self.assertEqual(r.context["error"], login_views.WRONG)
        self.assertFalse(two_factor.enabled_for(self.user))
        self.assertNotLoggedIn()

    @override_settings(TWO_FACTOR_MAX_FAILURES=2)
    def test_wrong_codes_count_towards_the_lockout(self):
        self.password()
        for _i in range(2):
            r = self.client.post(
                "/accounts/login/two-factor/setup/", {"method": "totp", "code": "000000"}
            )
            self.assertEqual(r.context["error"], login_views.WRONG)
        r = self.client.post(
            "/accounts/login/two-factor/setup/",
            {"method": "totp", "code": next_code(self.secret())},
        )
        self.assertEqual(r.context["error"], login_views.LOCKED)
        self.assertFalse(two_factor.enabled_for(self.user))
        self.assertTrue(TwoFactorAttempts.objects.filter(user=self.user).exists())
        self.assertNotLoggedIn()

    def test_an_abandoned_setup_gives_no_session(self):
        self.password()
        self.client.get("/accounts/login/two-factor/setup/")
        session = self.client.session
        session[PENDING_KEY]["expires"] = time.time() - 1
        session.save()
        r = self.client.get("/accounts/login/two-factor/setup/")
        self.assertEqual(r["Location"], settings.LOGIN_URL)
        self.assertNotIn(PENDING_KEY, self.client.session)
        self.assertNotLoggedIn()
        self.assertEqual(self.client.get("/de/kompass/").status_code, 302)

    def test_a_password_change_ends_the_setup(self):
        self.password()
        self.user.set_password("ein-ganz-anderes-pw-7")
        self.user.save()
        r = self.client.post(
            "/accounts/login/two-factor/setup/", {"method": "totp", "code": "123456"}
        )
        self.assertEqual(r["Location"], settings.LOGIN_URL)
        self.assertNotLoggedIn()

    def test_without_a_password_there_is_no_setup(self):
        self.assertEqual(
            self.client.get("/accounts/login/two-factor/setup/")["Location"], settings.LOGIN_URL
        )
        self.assertEqual(
            self.client.post("/accounts/login/two-factor/setup/options/").status_code, 404
        )

    def test_a_factor_set_up_meanwhile_is_asked_for_instead(self):
        self.password()
        add_totp(self.user)
        r = self.client.get("/accounts/login/two-factor/setup/")
        self.assertEqual(r["Location"], reverse("login-two-factor"))

    def test_the_second_step_sends_an_account_without_a_factor_to_the_setup(self):
        secret = add_totp(self.user)
        self.password()
        self.assertEqual(self.client.get("/accounts/login/two-factor/").status_code, 200)
        two_factor.remove_all(self.user)
        r = self.client.post(
            "/accounts/login/two-factor/", {"method": "totp", "code": next_code(secret)}
        )
        self.assertEqual(r["Location"], reverse("login-two-factor-setup"))
        self.assertNotLoggedIn()

    def test_a_reset_while_the_codes_are_shown_starts_again(self):
        self.password()
        self.client.get("/accounts/login/two-factor/setup/")
        self.client.post(
            "/accounts/login/two-factor/setup/",
            {"method": "totp", "code": next_code(self.secret())},
        )
        two_factor.remove_all(self.user)
        r = self.client.post("/accounts/login/two-factor/setup/")
        self.assertEqual(r.status_code, 200)
        self.assertIn("secret", r.context)
        self.assertNotLoggedIn()

    def test_an_abandoned_codes_page_leaves_the_factor_for_the_next_login(self):
        self.password()
        self.client.get("/accounts/login/two-factor/setup/")
        secret = self.secret()
        self.client.post(
            "/accounts/login/two-factor/setup/", {"method": "totp", "code": next_code(secret)}
        )
        self.client.logout()
        r = self.password()
        self.assertEqual(r["Location"], reverse("login-two-factor"))
        self.assertNotLoggedIn()

    def test_a_passkey_still_signs_in_on_its_own(self):
        authenticator = SoftAuthenticator()
        add_key(self.user, authenticator)
        options = self.client.post("/accounts/login/passkey/options/").json()["publicKey"]
        r = self.client.post(
            "/accounts/login/passkey/", {"credential": json.dumps(authenticator.get(options))}
        )
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.client.session["_auth_user_id"], str(self.user.pk))

    def test_an_exempt_account_signs_in_with_the_password(self):
        two_factor.set_own_requirement(self.user, NOT_REQUIRED)
        self.password()
        self.assertEqual(self.client.session["_auth_user_id"], str(self.user.pk))

    @override_settings(OIDC_ENABLED=True)
    def test_no_setup_where_the_identity_provider_signs_in(self):
        self.assertEqual(self.client.get("/accounts/login/two-factor/setup/").status_code, 404)
        self.assertEqual(
            self.client.post("/accounts/login/two-factor/setup/options/").status_code, 404
        )


@local_login
@mandatory
class MandatoryPasswordGrantTestCase(TestCase):
    def test_an_account_that_must_have_a_factor_gets_no_token(self):
        Application.objects.create(
            name="Skript",
            client_id="skript",
            client_secret="skript-secret",
            client_type=Application.CLIENT_CONFIDENTIAL,
            authorization_grant_type=Application.GRANT_PASSWORD,
        )
        user = User.objects.create_user("pflicht", password=PASSWORD)
        data = {
            "grant_type": "password",
            "username": "pflicht",
            "password": PASSWORD,
            "client_id": "skript",
            "client_secret": "skript-secret",
        }
        r = self.client.post("/o/token/", data)
        self.assertEqual(r.status_code, 400)
        self.assertFalse(AccessToken.objects.exists())
        two_factor.set_own_requirement(user, NOT_REQUIRED)
        self.assertEqual(self.client.post("/o/token/", data).status_code, 200)


@local_login
class TokenTestCase(TestCase):
    """No token of an account that still has to set up its mandatory factor is accepted."""

    def setUp(self):
        self.user = User.objects.create_user("pflicht", password=PASSWORD, is_staff=True)
        self.oauth = self.token()
        self.personal = self.token()
        PersonalAccessToken.objects.create(
            access_token=self.personal, name="Skript", read_only=True
        )

    def token(self):
        return AccessToken.objects.create(
            user=self.user,
            token="t-{}".format(uuid.uuid4().hex),
            expires=timezone.now() + datetime.timedelta(hours=1),
            scope="read write kompass-api",
        )

    def get(self, token):
        return self.client.get("/api/members/me", HTTP_AUTHORIZATION="Bearer " + token.token)

    def test_tokens_are_refused_until_a_factor_is_set_up(self):
        for token in (self.oauth, self.personal):
            self.assertEqual(self.get(token).status_code, 200)
        with mandatory:
            for token in (self.oauth, self.personal):
                r = self.get(token)
                self.assertEqual(r.status_code, 403)
                self.assertEqual(r.json()["detail"], str(SETUP_REQUIRED))
                self.assertTrue(r.json()["displayable"])
            with self.assertRaises(Forbidden):
                user_for_token(self.oauth.token)
            # Signing out still works, so the user can sign in again to set one up.
            r = self.client.post(
                "/api/logindata/logout", HTTP_AUTHORIZATION="Bearer " + self.oauth.token
            )
            self.assertEqual(r.status_code, 204)
            add_totp(self.user)
            self.assertEqual(self.get(self.personal).status_code, 200)

    def test_an_account_without_kompass_access_is_told_so_first(self):
        # Setting up a factor would not let it in, so that is not what it is asked to do.
        self.user.is_staff = False
        self.user.save()
        with mandatory:
            r = self.get(self.oauth)
            self.assertEqual(r.status_code, 403)
            self.assertEqual(r.json()["code"], NO_ACCESS_CODE)
            self.assertEqual(r.json()["detail"], str(NO_ACCESS))

    def test_a_group_requiring_it_refuses_them_too(self):
        group_with("Kasse", REQUIRED, self.user)
        self.assertEqual(self.get(self.oauth).status_code, 403)

    @override_settings(OIDC_ENABLED=True, TWO_FACTOR_REQUIRED=True)
    def test_tokens_are_accepted_where_the_identity_provider_signs_in(self):
        self.assertEqual(self.get(self.oauth).status_code, 200)


@local_login
class LastFactorTestCase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("pflicht", password=PASSWORD, is_staff=True)
        frontend = Application.objects.create(
            name="Kompass",
            client_id=settings.FRONTEND_OAUTH_CLIENT_ID,
            client_type=Application.CLIENT_PUBLIC,
            authorization_grant_type=Application.GRANT_AUTHORIZATION_CODE,
            client_secret="test-secret",
        )
        self.session = AccessToken.objects.create(
            user=self.user,
            application=frontend,
            token="sitzung",
            expires=timezone.now() + datetime.timedelta(hours=1),
            scope="read write kompass-api",
        )
        TwoFactorElevation.objects.create(
            access_token=self.session, expires=timezone.now() + datetime.timedelta(minutes=10)
        )
        self.app = TOTPDevice.objects.get(pk=self.add_app())
        two_factor.generate_recovery_codes(self.user)

    def add_app(self):
        add_totp(self.user, name="App {}".format(TOTPDevice.objects.count()))
        return TOTPDevice.objects.latest("pk").pk

    def remove(self, device):
        return self.client.post(
            "/api/logindata/two-factor/totp/{}/remove".format(device.pk),
            HTTP_AUTHORIZATION="Bearer sitzung",
        )

    def status(self):
        return self.client.get(
            "/api/logindata/two-factor", HTTP_AUTHORIZATION="Bearer sitzung"
        ).json()

    @mandatory
    def test_the_last_factor_stays_where_one_is_mandatory(self):
        status = self.status()
        self.assertTrue(status["mandatory"])
        self.assertEqual(status["mandatory_source"], "default")
        r = self.remove(self.app)
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.json()["detail"], str(LAST_FACTOR))
        self.assertTrue(TOTPDevice.objects.filter(pk=self.app.pk).exists())
        self.assertTrue(self.user.recovery_codes.exists())

    @mandatory
    def test_one_of_several_can_go(self):
        other = TOTPDevice.objects.get(pk=self.add_app())
        self.assertEqual(self.remove(other).status_code, 204)
        self.assertEqual(self.remove(self.app).status_code, 403)

    def test_without_the_duty_the_last_one_goes_too(self):
        group_with("Gäste", NOT_REQUIRED, self.user)
        self.assertEqual(self.status()["mandatory_groups"], ["Gäste"])
        self.assertEqual(self.remove(self.app).status_code, 204)
        self.assertFalse(two_factor.enabled_for(self.user))


@local_login
@mandatory
class AdminResetTestCase(TestCase):
    def test_a_reset_leads_to_the_setup_at_the_next_login(self):
        admin = User.objects.create_superuser("chef", password=PASSWORD)
        add_totp(admin)
        user = User.objects.create_user("pflicht", password=PASSWORD)
        add_totp(user)
        token = AccessToken.objects.create(
            user=admin,
            token="chef",
            expires=timezone.now() + datetime.timedelta(hours=1),
            scope="read write kompass-api",
        )
        with self.assertLogs("logindata.api.admin_router", "WARNING"):
            r = self.client.post(
                "/api/logindata/users/{}/reset-two-factor".format(user.pk),
                HTTP_AUTHORIZATION="Bearer " + token.token,
            )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["two_factor_mandatory"])
        r = self.client.post("/accounts/login/", {"username": "pflicht", "password": PASSWORD})
        self.assertEqual(r["Location"], reverse("login-two-factor-setup"))
        self.assertNotIn("_auth_user_id", self.client.session)


@local_login
class EditRightsTestCase(TestCase):
    """Requiring a factor is open to whoever may change the account; exempting is not."""

    def setUp(self):
        self.manager = grant(
            User.objects.create_user("verwaltung", password=PASSWORD, is_staff=True),
            "logindata.change_logindatum",
            "logindata.view_logindatum",
            "logindata.change_authgroup",
            "logindata.add_authgroup",
            "logindata.view_authgroup",
        )
        self.superuser = User.objects.create_superuser("chef", password=PASSWORD)
        self.subject = User.objects.create_user("subject", password=PASSWORD)
        # Where a factor is mandatory, the callers' tokens need one to be accepted.
        add_totp(self.manager)
        add_totp(self.superuser)

    def headers(self, user):
        token = AccessToken.objects.create(
            user=user,
            token="t-{}".format(uuid.uuid4().hex),
            expires=timezone.now() + datetime.timedelta(hours=1),
            scope="read write kompass-api",
        )
        return {"HTTP_AUTHORIZATION": "Bearer " + token.token}

    def patch(self, path, payload, user):
        return self.client.patch(
            path, data=payload, content_type="application/json", **self.headers(user)
        )

    def set_user(self, target, value, user=None, **extra):
        return self.patch(
            "/api/logindata/users/{}".format(target.pk),
            {"two_factor_requirement": value, **extra},
            user or self.manager,
        )

    def set_group(self, group, value, user=None):
        return self.patch(
            "/api/logindata/permission-groups/{}".format(group.pk),
            {"name": group.name, "two_factor_requirement": value},
            user or self.manager,
        )

    def assertRefused(self, response, message):
        self.assertEqual(response.status_code, 403, response.content)
        self.assertEqual(response.json()["detail"], str(message))

    def test_an_account_is_made_mandatory_and_exempted(self):
        r = self.set_user(self.subject, REQUIRED)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(
            {k: v for k, v in r.json().items() if k.startswith("two_factor_")},
            {
                "two_factor_enabled": False,
                "two_factor_requirement": REQUIRED,
                "two_factor_mandatory": True,
                "two_factor_source": "user",
                "two_factor_groups": [],
            },
        )
        r = self.set_user(self.subject, NOT_REQUIRED)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(two_factor.mandatory_for(self.subject))
        # Leaving it out changes nothing.
        r = self.patch(
            "/api/logindata/users/{}".format(self.subject.pk), {"username": "x"}, self.manager
        )
        self.assertEqual(r.json()["two_factor_requirement"], NOT_REQUIRED)

    def test_only_a_superuser_exempts_their_own_account(self):
        self.assertRefused(self.set_user(self.manager, NOT_REQUIRED), EXEMPT_OWN_ACCOUNT)
        self.assertEqual(self.set_user(self.manager, REQUIRED).status_code, 200)
        self.assertRefused(self.set_user(self.manager, INHERIT), EXEMPT_OWN_ACCOUNT)
        self.assertEqual(
            self.set_user(self.superuser, NOT_REQUIRED, self.superuser).status_code, 200
        )

    def test_a_superuser_is_left_to_superusers(self):
        self.assertRefused(self.set_user(self.superuser, REQUIRED), SUPERUSER_ACCOUNT)
        r = self.set_user(self.superuser, NOT_REQUIRED, User.objects.create_superuser("chefin"))
        self.assertEqual(r.status_code, 200, r.content)

    def test_an_account_with_member_rights_is_exempted_by_superusers_only(self):
        lead_a_group(self.subject)
        self.assertRefused(self.set_user(self.subject, NOT_REQUIRED), MEMBER_RIGHTS)
        self.assertEqual(self.set_user(self.subject, REQUIRED).status_code, 200)
        self.assertEqual(self.set_user(self.subject, NOT_REQUIRED, self.superuser).status_code, 200)

    @mandatory
    def test_new_groups_that_exempt_an_account_count_as_exempting(self):
        free = group_with("Gäste", NOT_REQUIRED)
        lead_a_group(self.subject)
        r = self.set_user(self.subject, None, group_ids=[free.pk])
        self.assertRefused(r, MEMBER_RIGHTS)
        self.assertFalse(self.subject.groups.exists())
        r = self.set_user(self.subject, None, self.superuser, group_ids=[free.pk])
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["two_factor_groups"], ["Gäste"])

    def test_leaving_a_requiring_group_counts_as_exempting(self):
        group_with("Kasse", REQUIRED, self.manager)
        r = self.patch(
            "/api/logindata/users/{}".format(self.manager.pk), {"group_ids": []}, self.manager
        )
        self.assertRefused(r, EXEMPT_OWN_ACCOUNT)

    def test_a_group_is_made_mandatory_and_exempted(self):
        group = group_with("Kasse", None, self.subject)
        r = self.set_group(group, REQUIRED)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["two_factor_requirement"], REQUIRED)
        self.assertTrue(two_factor.mandatory_for(self.subject))
        r = self.set_group(group, NOT_REQUIRED)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(two_factor.group_requirement(group), NOT_REQUIRED)

    def test_a_group_with_rights_the_caller_lacks_is_exempted_by_superusers_only(self):
        group = group_with("Kasse", REQUIRED)
        group.permissions.add(Permission.objects.get(codename="delete_user"))
        self.assertRefused(self.set_group(group, INHERIT), EXEMPT_GROUP)
        self.assertEqual(self.set_group(group, INHERIT, self.superuser).status_code, 200)

    def test_a_group_with_a_member_the_caller_may_not_exempt_is_left_alone(self):
        group = group_with("Kasse", None, self.superuser)
        self.assertRefused(self.set_group(group, NOT_REQUIRED), EXEMPT_GROUP)
        self.assertEqual(self.set_group(group, REQUIRED).status_code, 200)

    def test_a_new_group_takes_any_setting(self):
        r = self.client.post(
            "/api/logindata/permission-groups",
            data={"name": "Gäste", "two_factor_requirement": NOT_REQUIRED},
            content_type="application/json",
            **self.headers(self.manager),
        )
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["two_factor_requirement"], NOT_REQUIRED)


@local_login
class ClassicAdminTestCase(TestCase):
    """The same settings and rules on the classic admin's user and group pages."""

    def setUp(self):
        self.manager = User.objects.create_user("verwaltung", password=PASSWORD, is_staff=True)
        self.manager.user_permissions.add(
            *Permission.objects.filter(
                content_type__app_label="logindata",
                codename__in=(
                    "view_logindatum",
                    "change_logindatum",
                    "view_authgroup",
                    "add_authgroup",
                    "change_authgroup",
                ),
            )
        )
        self.subject = User.objects.create_user("subject", password=PASSWORD)
        # Made mandatory for a group of theirs, the session would end without one.
        add_totp(self.manager)
        self.client.force_login(self.manager, backend="django.contrib.auth.backends.ModelBackend")

    def user_form(self, user, **extra):
        return {
            "username": user.username,
            "is_active": "on",
            "date_joined_0": "2026-01-05",
            "date_joined_1": "08:00:00",
            "last_login_0": "",
            "last_login_1": "",
            **extra,
        }

    def change_user(self, user, **extra):
        return self.client.post(
            reverse("admin:logindata_logindatum_change", args=[user.pk]),
            self.user_form(user, **extra),
        )

    def test_an_account_is_made_mandatory(self):
        page = self.client.get(reverse("admin:logindata_logindatum_change", args=[self.subject.pk]))
        self.assertContains(page, 'name="two_factor_requirement"')
        r = self.change_user(self.subject, two_factor_requirement=REQUIRED)
        self.assertEqual(r.status_code, 302)
        self.assertEqual(two_factor.own_requirement(self.subject), REQUIRED)
        # Left empty, the setting stays.
        self.change_user(self.subject)
        self.assertEqual(two_factor.own_requirement(self.subject), REQUIRED)

    def test_exempting_ones_own_account_is_refused(self):
        r = self.change_user(self.manager, two_factor_requirement=NOT_REQUIRED)
        self.assertEqual(r.status_code, 200)
        self.assertIn(
            str(EXEMPT_OWN_ACCOUNT), r.context["adminform"].form.errors["two_factor_requirement"]
        )
        self.assertEqual(two_factor.own_requirement(self.manager), INHERIT)

    def test_a_new_account_has_nothing_to_lose(self):
        self.manager.user_permissions.add(Permission.objects.get(codename="add_logindatum"))
        r = self.client.post(
            reverse("admin:logindata_logindatum_add"),
            {
                "username": "neu",
                "password1": "noch-ein-langes-pw-7",
                "password2": "noch-ein-langes-pw-7",
            },
        )
        self.assertEqual(r.status_code, 302)
        self.assertEqual(two_factor.own_requirement(User.objects.get(username="neu")), INHERIT)

    def test_a_group_is_made_mandatory_and_its_exemption_checked(self):
        group = group_with("Kasse", None, self.manager)
        url = reverse("admin:logindata_authgroup_change", args=[group.pk])
        self.assertContains(self.client.get(url), 'name="two_factor_requirement"')
        r = self.client.post(url, {"name": "Kasse", "two_factor_requirement": REQUIRED})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(two_factor.group_requirement(group), REQUIRED)
        r = self.client.post(url, {"name": "Kasse", "two_factor_requirement": NOT_REQUIRED})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(two_factor.group_requirement(group), REQUIRED)
        r = self.client.post(
            reverse("admin:logindata_authgroup_add"),
            {"name": "Gäste", "two_factor_requirement": NOT_REQUIRED},
        )
        self.assertEqual(r.status_code, 302)
        self.assertEqual(
            two_factor.group_requirement(AuthGroup.objects.get(name="Gäste")), NOT_REQUIRED
        )


@local_login
@mandatory
class FactorAddedMailTestCase(TestCase):
    """Adding a factor is mailed; the first one of a mandatory account ends older PATs."""

    def setUp(self):
        self.user = User.objects.create_user("pflicht", password=PASSWORD, is_staff=True)
        add_member(self.user)

    def pat(self, name):
        token = AccessToken.objects.create(
            user=self.user,
            token="pat-{}".format(name),
            expires=timezone.now() + datetime.timedelta(days=30),
            scope="read",
        )
        PersonalAccessToken.objects.create(access_token=token, name=name)
        return token

    def test_the_forced_setup_mails_and_revokes_older_personal_tokens(self):
        old = self.pat("Skript")
        self.client.post("/accounts/login/", {"username": "pflicht", "password": PASSWORD})
        self.client.get("/accounts/login/two-factor/setup/")
        secret = two_factor.decrypt_secret(self.client.session[PENDING_KEY]["secret"])
        self.client.post(
            "/accounts/login/two-factor/setup/",
            {"method": "totp", "name": "Fremdes Handy", "code": next_code(secret)},
        )
        self.assertFalse(AccessToken.objects.filter(pk=old.pk).exists())
        self.assertEqual(len(mail.outbox), 1)
        body = mail.outbox[0].body
        self.assertIn("„Fremdes Handy“", body)
        self.assertIn(timezone.localtime().strftime("%d.%m.%Y"), body)
        self.assertIn("Warst du das nicht? Wende dich sofort an die Administration", body)
        self.assertIn("Zugangstoken", body)

    def test_newer_personal_tokens_and_other_accounts_stay(self):
        device = TOTPDevice.objects.create(user=self.user, name="App", encrypted_secret="x")
        newer = self.pat("Neu")
        other = AccessToken.objects.create(
            user=User.objects.create_user("andere"),
            token="fremd",
            expires=timezone.now() + datetime.timedelta(days=1),
        )
        PersonalAccessToken.objects.create(access_token=other, name="Fremd")
        PersonalAccessToken.objects.filter(access_token=newer).update(
            created=device.created + datetime.timedelta(seconds=1)
        )
        self.assertEqual(two_factor.factor_added(self.user, device, True), 0)
        self.assertEqual(AccessToken.objects.filter(pk__in=[newer.pk, other.pk]).count(), 2)
        self.assertNotIn("Zugangstoken", mail.outbox[0].body)

    def test_several_revoked_tokens_are_counted(self):
        self.pat("Eins")
        self.pat("Zwei")
        device = TOTPDevice.objects.create(user=self.user, name="App", encrypted_secret="x")
        PersonalAccessToken.objects.update(created=device.created - datetime.timedelta(seconds=1))
        self.assertEqual(two_factor.factor_added(self.user, device, True), 2)
        self.assertIn("2 zuvor erstellten persönlichen Zugangstokens", mail.outbox[0].body)

    @override_settings(TWO_FACTOR_REQUIRED=False)
    def test_adding_one_in_the_settings_mails_too(self):
        frontend = Application.objects.create(
            name="Kompass",
            client_id=settings.FRONTEND_OAUTH_CLIENT_ID,
            client_type=Application.CLIENT_PUBLIC,
            authorization_grant_type=Application.GRANT_AUTHORIZATION_CODE,
            client_secret="test-secret",
        )
        session = AccessToken.objects.create(
            user=self.user,
            application=frontend,
            token="sitzung",
            expires=timezone.now() + datetime.timedelta(hours=1),
            scope="read write kompass-api",
        )
        old = self.pat("Skript")
        TwoFactorElevation.objects.create(
            access_token=session, expires=timezone.now() + datetime.timedelta(minutes=10)
        )
        headers = {"HTTP_AUTHORIZATION": "Bearer sitzung"}
        setup = self.client.post("/api/logindata/two-factor/totp/setup", **headers).json()
        r = self.client.post(
            "/api/logindata/two-factor/totp",
            {"name": "Tablet", "code": next_code(setup["secret"]), "state": setup["state"]},
            content_type="application/json",
            **headers,
        )
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("„Tablet“", mail.outbox[0].body)
        # Not mandatory: personal tokens stay.
        self.assertTrue(AccessToken.objects.filter(pk=old.pk).exists())


@local_login
class GroupDeletionTestCase(TestCase):
    """Deleting a group that requires a factor exempts its members like "inherit" does."""

    def setUp(self):
        self.manager = User.objects.create_user("verwaltung", password=PASSWORD, is_staff=True)
        self.manager.user_permissions.add(
            *Permission.objects.filter(
                content_type__app_label="logindata",
                codename__in=("view_authgroup", "delete_authgroup"),
            ),
        )
        add_totp(self.manager)
        self.superuser = User.objects.create_superuser("chef", password=PASSWORD)
        add_totp(self.superuser)
        self.required = group_with("Kasse", REQUIRED, self.superuser)
        self.plain = group_with("Gäste", None, self.superuser)

    def api_delete(self, group, user):
        token = AccessToken.objects.create(
            user=user,
            token="t-{}".format(uuid.uuid4().hex),
            expires=timezone.now() + datetime.timedelta(hours=1),
            scope="read write kompass-api",
        )
        return self.client.delete(
            "/api/logindata/permission-groups/{}".format(group.pk),
            HTTP_AUTHORIZATION="Bearer " + token.token,
        )

    def test_the_api_refuses_unless_the_caller_may_exempt_the_group(self):
        r = self.api_delete(self.required, self.manager)
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.json()["detail"], str(EXEMPT_GROUP))
        self.assertTrue(AuthGroup.objects.filter(pk=self.required.pk).exists())
        self.assertEqual(self.api_delete(self.plain, self.manager).status_code, 204)
        self.assertEqual(self.api_delete(self.required, self.superuser).status_code, 204)

    def test_the_admin_refuses_single_and_bulk_deletes(self):
        self.client.force_login(self.manager, backend="django.contrib.auth.backends.ModelBackend")
        url = reverse("admin:logindata_authgroup_delete", args=[self.required.pk])
        self.assertEqual(self.client.post(url, {"post": "yes"}).status_code, 403)
        r = self.client.post(
            reverse("admin:logindata_authgroup_changelist"),
            {
                "action": "delete_selected",
                "_selected_action": [self.required.pk, self.plain.pk],
                "post": "yes",
            },
        )
        self.assertEqual(r.status_code, 403)
        self.assertEqual(
            AuthGroup.objects.filter(pk__in=[self.required.pk, self.plain.pk]).count(), 2
        )
        url = reverse("admin:logindata_authgroup_delete", args=[self.plain.pk])
        self.assertEqual(self.client.post(url, {"post": "yes"}).status_code, 302)


@local_login
@mandatory
class OldSessionTestCase(TestCase):
    """A session from before the duty is ended, and the next login sets a factor up."""

    def setUp(self):
        self.user = User.objects.create_user("pflicht", password=PASSWORD, is_staff=True)
        self.client.force_login(self.user, backend="django.contrib.auth.backends.ModelBackend")

    def assertSentToLogin(self, path):
        r = self.client.get(path)
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r["Location"].startswith(settings.LOGIN_URL), r["Location"])
        self.assertNotIn("_auth_user_id", self.client.session)
        # Signed out now: no loop, the login page itself is served.
        self.assertEqual(self.client.get(settings.LOGIN_URL).status_code, 200)

    def test_the_classic_admin(self):
        self.assertSentToLogin("/de/kompass/")

    def test_protected_media(self):
        self.assertSentToLogin("/de/media/memberlists/liste.pdf")

    def test_the_authorization_endpoint(self):
        self.assertSentToLogin("/de/o/authorize/?response_type=code&client_id=x")
        self.assertFalse(AccessToken.objects.exists())

    def test_the_sign_in_pages_and_static_files_are_left_alone(self):
        self.assertEqual(self.client.get(settings.LOGIN_URL).status_code, 200)
        self.client.get(settings.STATIC_URL + "logindata/webauthn-login.js")
        self.assertIn("_auth_user_id", self.client.session)

    def test_the_api_is_left_to_the_token_check(self):
        self.client.get("/api/members/me")
        self.assertIn("_auth_user_id", self.client.session)

    def test_a_session_with_a_factor_stays(self):
        add_totp(self.user)
        self.assertEqual(self.client.get("/de/kompass/").status_code, 200)

    @override_settings(OIDC_ENABLED=True)
    def test_nothing_happens_where_the_identity_provider_signs_in(self):
        self.client.get("/de/kompass/")
        self.assertIn("_auth_user_id", self.client.session)
