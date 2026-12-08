"""The admin forms' extra validation, repeated by the API.

``MemberAdminForm.clean_iban``, ``GroupAdminForm`` (name pattern, leaders),
``FreizeitAdminForm`` and ``KlettertreffAdminForm`` (leaders) and the youth
leader choices the SPA pickers are built from.
"""

import datetime
import uuid

from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone
from members.models import DIVERSE
from members.models import Freizeit
from members.models import GEMEINSCHAFTS_TOUR
from members.models import Group
from members.models import Klettertreff
from members.models import Member
from members.models import MemberUnconfirmedProxy
from members.models import MUSKELKRAFT_ANREISE
from oauth2_provider.models import get_access_token_model

from .api import Application
from .api import grant
from .api import make_member_user

AccessToken = get_access_token_model()

VALID_IBAN = "DE89370400440532013000"
INVALID_IBAN = "DE89370400440532013001"
OPTIONS = "/api/members/youth-leaders/options"


class ApiValidationTestCase(TestCase):
    def setUp(self):
        self.application = Application.objects.create(
            name="validation-client",
            client_type=Application.CLIENT_CONFIDENTIAL,
            authorization_grant_type=Application.GRANT_PASSWORD,
            client_secret="test-secret",
        )
        self.jl_group = Group.objects.get(name=settings.YOUTH_LEADER_GROUP)
        self.group = Group.objects.create(name="Gipfelstuermer")
        self.leader = self._member("Lena", youth_leader=True)
        self.other_leader = self._member("Otto", youth_leader=True)
        self.plain = self._member("Paul", youth_leader=False)
        self.plain_user, self.plain_member = make_member_user("plain")

    def _member(self, prename, youth_leader):
        member = Member.objects.create(
            prename=prename,
            lastname="Test",
            birth_date=timezone.now().date(),
            email=settings.TEST_MAIL,
            gender=DIVERSE,
        )
        if youth_leader:
            member.group.add(self.jl_group)
        return member

    def auth(self, user):
        token = AccessToken.objects.create(
            user=user,
            application=self.application,
            token="tok-{}-{}".format(user.username, uuid.uuid4().hex[:8]),
            expires=timezone.now() + datetime.timedelta(days=1),
            scope="read write kompass-api",
        )
        return {"HTTP_AUTHORIZATION": "Bearer {}".format(token.token)}

    def as_user(self, *codenames):
        user, _ = make_member_user("u{}".format(uuid.uuid4().hex[:8]))
        return self.auth(grant(user, *codenames))

    def send(self, method, url, payload, headers):
        return getattr(self.client, method)(
            url, payload, content_type="application/json", **headers
        )

    def assertFieldError(self, response, field):
        self.assertEqual(response.status_code, 422, response.content)
        self.assertIn(field, response.json()["errors"])

    # --- IBAN ---------------------------------------------------------------

    def test_member_invalid_iban_refused(self):
        headers = self.as_user("change_global_member")
        r = self.send("patch", f"/api/members/{self.plain.pk}", {"iban": INVALID_IBAN}, headers)
        self.assertFieldError(r, "iban")
        self.assertEqual(r.json()["errors"]["iban"], ["Die eingegebene IBAN ist ungültig."])
        self.plain.refresh_from_db()
        self.assertEqual(self.plain.iban, "")

    def test_member_valid_or_empty_iban_accepted(self):
        headers = self.as_user("change_global_member")
        for iban in (VALID_IBAN, ""):
            r = self.send("patch", f"/api/members/{self.plain.pk}", {"iban": iban}, headers)
            self.assertEqual(r.status_code, 200, r.content)
            self.plain.refresh_from_db()
            self.assertEqual(self.plain.iban, iban)

    def test_registration_iban_not_checked_like_the_admin(self):
        # ``MemberUnconfirmedAdmin`` has no IBAN check; neither has its endpoint.
        registration = self._member("Rita", youth_leader=False)
        Member.objects.filter(pk=registration.pk).update(confirmed=False)
        headers = self.as_user("may_manage_all_registrations", "change_global_member")
        r = self.send(
            "patch",
            f"/api/members/registrations/{registration.pk}",
            {"iban": INVALID_IBAN},
            headers,
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(MemberUnconfirmedProxy.objects.get(pk=registration.pk).iban, INVALID_IBAN)

    # --- group name and leaders -----------------------------------------------

    def test_group_name_pattern(self):
        headers = self.as_user("add_group", "change_group")
        r = self.send("post", "/api/members/groups", {"name": "J/2?"}, headers)
        self.assertFieldError(r, "name")
        self.assertFalse(Group.objects.filter(name="J/2?").exists())
        r = self.send("post", "/api/members/groups", {"name": "Jugend 2: Alpin*"}, headers)
        self.assertEqual(r.status_code, 201, r.content)
        r = self.send("patch", f"/api/members/groups/{self.group.pk}", {"name": "a/b"}, headers)
        self.assertFieldError(r, "name")
        self.group.refresh_from_db()
        self.assertEqual(self.group.name, "Gipfelstuermer")

    def test_group_leaders_must_be_youth_leaders(self):
        headers = self.as_user("add_group", "change_group")
        r = self.send(
            "post", "/api/members/groups", {"name": "Neu", "leiter_ids": [self.plain.pk]}, headers
        )
        self.assertFieldError(r, "leiters")
        self.assertFalse(Group.objects.filter(name="Neu").exists())
        r = self.send(
            "post", "/api/members/groups", {"name": "Neu", "leiter_ids": [self.leader.pk]}, headers
        )
        self.assertEqual(r.status_code, 201, r.content)
        url = f"/api/members/groups/{self.group.pk}"
        r = self.send("patch", url, {"leiter_ids": [self.plain.pk]}, headers)
        self.assertFieldError(r, "leiters")
        self.assertFalse(self.group.leiters.exists())

    def test_existing_leader_outside_the_youth_leader_group_kept(self):
        self.group.leiters.add(self.plain)
        headers = self.as_user("change_group")
        url = f"/api/members/groups/{self.group.pk}"
        r = self.send("patch", url, {"leiter_ids": [self.plain.pk, self.leader.pk]}, headers)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(set(self.group.leiters.all()), {self.plain, self.leader})

    def test_unconfirmed_youth_leader_refused(self):
        Member.objects.filter(pk=self.leader.pk).update(confirmed=False)
        headers = self.as_user("change_group")
        url = f"/api/members/groups/{self.group.pk}"
        r = self.send("patch", url, {"leiter_ids": [self.leader.pk]}, headers)
        self.assertFieldError(r, "leiters")

    # --- excursion leaders ----------------------------------------------------

    def _excursion_payload(self, leader_ids):
        return {
            "name": "Skitour",
            "difficulty": 2,
            "tour_type": GEMEINSCHAFTS_TOUR,
            "tour_approach": MUSKELKRAFT_ANREISE,
            "jugendleiter_ids": leader_ids,
        }

    def test_excursion_leaders_must_be_youth_leaders(self):
        headers = self.as_user("add_global_freizeit", "change_global_freizeit")
        url = "/api/members/excursions"
        r = self.send("post", url, self._excursion_payload([self.plain.pk]), headers)
        self.assertFieldError(r, "jugendleiter")
        self.assertFalse(Freizeit.objects.filter(name="Skitour").exists())
        r = self.send("post", url, self._excursion_payload([self.leader.pk]), headers)
        self.assertEqual(r.status_code, 201, r.content)
        excursion = Freizeit.objects.get(name="Skitour")
        r = self.send(
            "patch",
            f"{url}/{excursion.pk}",
            {"jugendleiter_ids": [self.leader.pk, self.plain.pk]},
            headers,
        )
        self.assertFieldError(r, "jugendleiter")
        self.assertEqual(list(excursion.jugendleiter.all()), [self.leader])
        r = self.send(
            "patch",
            f"{url}/{excursion.pk}",
            {"jugendleiter_ids": [self.leader.pk, self.other_leader.pk]},
            headers,
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(set(excursion.jugendleiter.all()), {self.leader, self.other_leader})

    # --- Klettertreff leaders -------------------------------------------------

    def test_klettertreff_leaders_must_be_youth_leaders(self):
        headers = self.as_user("add_klettertreff", "change_klettertreff")
        url = "/api/members/klettertreff"
        payload = {"location": "Halle", "group_id": self.group.pk}
        r = self.send("post", url, {**payload, "jugendleiter_ids": [self.plain.pk]}, headers)
        self.assertFieldError(r, "jugendleiter")
        self.assertFalse(Klettertreff.objects.exists())
        r = self.send("post", url, {**payload, "jugendleiter_ids": [self.leader.pk]}, headers)
        self.assertEqual(r.status_code, 201, r.content)
        kt = Klettertreff.objects.get()
        r = self.send("patch", f"{url}/{kt.pk}", {"jugendleiter_ids": [self.plain.pk]}, headers)
        self.assertFieldError(r, "jugendleiter")
        self.assertEqual(list(kt.jugendleiter.all()), [self.leader])
        r = self.send("patch", f"{url}/{kt.pk}", {"jugendleiter_ids": []}, headers)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(kt.jugendleiter.exists())

    # --- youth leader options -------------------------------------------------

    def test_options_list_youth_leaders_by_name(self):
        r = self.client.get(OPTIONS, **self.as_user("change_klettertreff"))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(
            r.json(),
            [
                {"id": self.leader.pk, "name": self.leader.name},
                {"id": self.other_leader.pk, "name": self.other_leader.name},
            ],
        )

    def test_options_allowed_for_each_leader_choice_permission(self):
        for codename in (
            "add_group",
            "change_group",
            "add_global_freizeit",
            "change_global_freizeit",
            "add_klettertreff",
        ):
            with self.subTest(codename):
                r = self.client.get(OPTIONS, **self.as_user(codename))
                self.assertEqual(r.status_code, 200, r.content)

    def test_options_allowed_for_leaders(self):
        self.group.leiters.add(self.plain_member)
        r = self.client.get(OPTIONS, **self.auth(self.plain_user))
        self.assertEqual(r.status_code, 200, r.content)
        self.group.leiters.clear()
        excursion = Freizeit.objects.create(
            name="Hochtour",
            difficulty=1,
            tour_type=GEMEINSCHAFTS_TOUR,
            tour_approach=MUSKELKRAFT_ANREISE,
            date=timezone.localtime(),
        )
        excursion.jugendleiter.add(self.plain_member)
        r = self.client.get(OPTIONS, **self.auth(self.plain_user))
        self.assertEqual(r.status_code, 200, r.content)

    def test_options_refused_otherwise(self):
        r = self.client.get(OPTIONS, **self.auth(self.plain_user))
        self.assertEqual(r.status_code, 403)
        account = User.objects.create_user("nomember", password="secret", is_staff=True)
        r = self.client.get(OPTIONS, **self.auth(grant(account, "view_group")))
        self.assertEqual(r.status_code, 403)
