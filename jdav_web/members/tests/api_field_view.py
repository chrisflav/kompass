"""The admin's ``field_view_permissions``, enforced on the API's read schemas.

``MemberAdmin``, ``MemberUnconfirmedAdmin`` and ``FreizeitAdmin`` leave some
fields out of the change form unless the user holds a field permission
(:class:`contrib.admin.FieldPermissionsAdminMixin`). The API serialises the
same objects, so the same fields come back null for a caller without it — and
with their values for one who has it.
"""

import datetime
import uuid

from django.contrib.admin.sites import AdminSite
from django.contrib.admin.utils import flatten_fieldsets
from django.test import RequestFactory
from django.test import TestCase
from django.utils import timezone
from members.admin import FreizeitAdmin
from members.admin import MemberAdmin
from members.admin import MemberUnconfirmedAdmin
from members.api.schemas import ExcursionOut
from members.api.schemas import MemberOut
from members.models import Freizeit
from members.models import GEMEINSCHAFTS_TOUR
from members.models import Member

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


class FieldViewPermissionsTestCase(TestCase):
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

    # --- admin parity -----------------------------------------------------

    def admin_fields(self, model_admin, obj, *codenames):
        request = RequestFactory().get("/")
        request.user = grant(self.viewer_user, *codenames)
        # The change form renders the fieldsets, where the admin hides a row
        # with several fields as a whole.
        return set(flatten_fieldsets(model_admin.get_fieldsets(request, obj)))

    def test_gated_fields_match_the_admin(self):
        # The permissions the API gates on are exactly the admin's, so a field
        # permission added there without the API following fails here.
        for admin_cls in (MemberAdmin, MemberUnconfirmedAdmin):
            self.assertEqual(set(admin_cls.field_view_permissions.values()), set(MEMBER_FIELDS))
        self.assertEqual(
            set(FreizeitAdmin.field_view_permissions), set(EXCURSION_FIELDS), "approval fields"
        )
        self.assertEqual(
            set(FreizeitAdmin.field_view_permissions.values()),
            {"members.view_approval_excursion"},
        )

    def test_admin_hides_the_same_fields(self):
        site = AdminSite()
        member_admin = MemberAdmin(Member, site)
        hidden = self.admin_fields(member_admin, self.subject)
        shown = self.admin_fields(
            member_admin, self.subject, "may_set_auth_user", "may_change_organizationals"
        )
        self.assertEqual(
            shown - hidden,
            {
                "user",
                "good_conduct_certificate_presented_date",
                "good_conduct_certificate_valid",
                "has_key",
                "has_free_ticket_gym",
            },
        )
        excursion_admin = FreizeitAdmin(Freizeit, site)
        hidden = self.admin_fields(excursion_admin, self.excursion)
        shown = self.admin_fields(excursion_admin, self.excursion, "view_approval_excursion")
        self.assertEqual(shown - hidden, set(EXCURSION_FIELDS))
