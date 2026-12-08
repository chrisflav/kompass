"""The admin's ``field_view_permissions``, enforced on the API's read schemas.

``MemberAdmin``, ``MemberUnconfirmedAdmin`` and ``FreizeitAdmin`` leave some
fields out of the change form unless the user holds a field permission
(:class:`contrib.admin.FieldPermissionsAdminMixin`). The API serialises the
same objects, so the same fields come back null for a caller without it — and
with their values for one who has it.
"""

import datetime
import uuid

from django.contrib.auth.models import Permission
from django.test import TestCase
from django.utils import timezone
from members.api.schemas import ExcursionOut
from members.api.schemas import MemberOut
from members.models import Freizeit
from members.models import GEMEINSCHAFTS_TOUR

from .api import AccessToken
from .api import Application
from .api import grant
from .api import make_member_user

# Every value the admin hides from a MemberAdmin change form without the field
# permission, as the API names it.
MEMBER_FIELDS = {
    "members.may_set_auth_user": ("user_id", "user_display"),
    "members.may_change_organizationals": (
        "good_conduct_certificate_presented_date",
        "good_conduct_certificate_valid",
        "has_key",
        "has_free_ticket_gym",
    ),
}
EXCURSION_FIELDS = ("approved", "approval_comments")
GATES = [codename.split(".")[1] for codename in MEMBER_FIELDS] + ["view_approval_excursion"]


class FieldViewFixture:
    """A viewer, and a member and an excursion with every gated field set."""

    def setUp(self):
        self.application = Application.objects.create(
            name="field-view-client",
            client_type=Application.CLIENT_CONFIDENTIAL,
            authorization_grant_type=Application.GRANT_PASSWORD,
            client_secret="test-secret",
        )
        # The viewer may see every member and excursion; only the field
        # permissions vary between the tests.
        self.viewer_user, self.viewer = make_member_user("viewer")
        grant(self.viewer_user, "view_global_member", "view_global_freizeit")
        self.subject_user, self.subject = make_member_user("subject")
        self.subject.good_conduct_certificate_presented_date = timezone.now().date()
        self.subject.has_key = True
        self.subject.has_free_ticket_gym = True
        self.subject.save()
        self.excursion = Freizeit.objects.create(
            name="Zugspitze",
            tour_type=GEMEINSCHAFTS_TOUR,
            kilometers_traveled=10,
            difficulty=1,
            approved=True,
            approval_comments="Passt so.",
            approved_extra_youth_leader_count=1,
        )


class FieldViewPermissionsTestCase(FieldViewFixture, TestCase):
    def get(self, path, *codenames):
        user = grant(self.viewer_user, *codenames)
        token = AccessToken.objects.create(
            user=user,
            application=self.application,
            token="tok-{}".format(uuid.uuid4().hex),
            expires=timezone.now() + datetime.timedelta(days=1),
            scope="read write kompass-api",
        )
        r = self.client.get(path, HTTP_AUTHORIZATION="Bearer {}".format(token.token))
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def member(self, *codenames):
        return self.get("/api/members/{}".format(self.subject.pk), *codenames)

    def excursion_detail(self, *codenames):
        return self.get("/api/members/excursions/{}".format(self.excursion.pk), *codenames)

    # --- members ----------------------------------------------------------

    def test_member_hides_fields_without_permission(self):
        body = self.member()
        for fields in MEMBER_FIELDS.values():
            for field in fields:
                self.assertIsNone(body[field], field)
        # The rest of the record is still there.
        self.assertEqual(body["prename"], self.subject.prename)

    def test_member_login_account_with_permission(self):
        body = self.member("may_set_auth_user")
        self.assertEqual(body["user_id"], self.subject_user.pk)
        self.assertEqual(body["user_display"], "subject")
        # The other field permission is independent of this one.
        self.assertIsNone(body["has_key"])

    def test_member_organizationals_with_permission(self):
        body = self.member("may_change_organizationals")
        self.assertEqual(
            body["good_conduct_certificate_presented_date"],
            self.subject.good_conduct_certificate_presented_date.isoformat(),
        )
        self.assertTrue(body["good_conduct_certificate_valid"])
        self.assertTrue(body["has_key"])
        self.assertTrue(body["has_free_ticket_gym"])
        self.assertIsNone(body["user_id"])

    def test_registration_hides_fields_without_permission(self):
        self.subject.confirmed = False
        self.subject.save()
        path = "/api/members/registrations/{}".format(self.subject.pk)
        grant(self.viewer_user, "may_manage_all_registrations")
        body = self.get(path)
        self.assertIsNone(body["user_id"])
        self.assertIsNone(body["has_key"])
        body = self.get(path, "may_set_auth_user", "may_change_organizationals")
        self.assertEqual(body["user_id"], self.subject_user.pk)
        self.assertTrue(body["has_key"])

    def test_member_without_request_hides_fields(self):
        # Serialised outside a request, there is no user to hold the permission.
        self.subject.refresh_from_db()
        body = MemberOut.from_orm(self.subject).dict()
        self.assertIsNone(body["user_id"])
        self.assertIsNone(body["has_key"])

    # --- excursions -------------------------------------------------------

    def test_excursion_hides_approval_without_permission(self):
        body = self.excursion_detail()
        self.assertIsNone(body["approved"])
        self.assertIsNone(body["approval_comments"])
        # Not in the admin's field_view_permissions, so still shown.
        self.assertEqual(body["approved_extra_youth_leader_count"], 1)

    def test_excursion_shows_approval_with_permission(self):
        body = self.excursion_detail("view_approval_excursion")
        self.assertTrue(body["approved"])
        self.assertEqual(body["approval_comments"], "Passt so.")

    def test_excursion_without_request_hides_approval(self):
        body = ExcursionOut.from_orm(self.excursion).dict()
        self.assertIsNone(body["approved"])

    # --- exactly these fields --------------------------------------------

    def revealed(self, fetch, *codenames):
        """The fields that read differently once ``codenames`` are granted."""
        self.viewer_user.user_permissions.remove(*Permission.objects.filter(codename__in=GATES))
        hidden = fetch()
        shown = fetch(*codenames)
        self.assertEqual(set(hidden), set(shown))
        return {field for field in shown if shown[field] != hidden[field]}

    def test_each_field_permission_reveals_exactly_its_fields(self):
        # The admin's ``field_view_permissions``, without asking the admin: a
        # field gated on a permission that is not listed here, or listed here
        # and not gated, fails.
        for codename, fields in MEMBER_FIELDS.items():
            with self.subTest(codename=codename):
                revealed = self.revealed(self.member, codename.split(".")[1])
                self.assertEqual(revealed, set(fields))
        revealed = self.revealed(self.member, *(c.split(".")[1] for c in MEMBER_FIELDS))
        self.assertEqual(revealed, {f for fields in MEMBER_FIELDS.values() for f in fields})
        revealed = self.revealed(self.excursion_detail, "view_approval_excursion")
        self.assertEqual(revealed, set(EXCURSION_FIELDS))

    def test_a_registration_gates_the_same_fields(self):
        self.subject.confirmed = False
        self.subject.save()
        grant(self.viewer_user, "may_manage_all_registrations")
        path = "/api/members/registrations/{}".format(self.subject.pk)
        revealed = self.revealed(
            lambda *codenames: self.get(path, *codenames), *(c.split(".")[1] for c in MEMBER_FIELDS)
        )
        self.assertEqual(revealed, {f for fields in MEMBER_FIELDS.values() for f in fields})
