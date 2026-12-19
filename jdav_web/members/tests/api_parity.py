"""End-to-end tests for the admin-parity expansion of the members REST API.

These cover the endpoints and fields added to reach full Django-admin parity:
the dedicated registrations list, the new PATCH surfaces (waiters, excursions,
note-lists, klettertreff and the expanded member/training/group updates), the
per-field permission gates, the ActivityCategory / TrainingCategory selector
CRUD and the member choice-enum endpoint. Each new surface is exercised for an
authorized 200, an unauthorized 403 and (where applicable) a 422 validation
failure, mirroring ``members/tests/api.py``.
"""

from functools import partial

from contrib.testing import ApiTestMixin
from contrib.testing import grant_permissions
from contrib.testing import make_member_user
from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone
from members.models import ActivityCategory
from members.models import DIVERSE
from members.models import Freizeit
from members.models import GEMEINSCHAFTS_TOUR
from members.models import Group
from members.models import InvitationToGroup
from members.models import Klettertreff
from members.models import Member
from members.models import MemberNoteList
from members.models import MemberTraining
from members.models import MemberWaitingList
from members.models import PermissionGroup
from members.models import TrainingCategory

grant = partial(grant_permissions, app_label="members")


class MembersApiParityTestCase(ApiTestMixin, TestCase):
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
            "change_global_member",
            "view_group",
        )
        cls.group = Group.objects.create(name="Alpenfuechse", year_from=2010, year_to=2015)

    def patch(self, path, user, **data):
        return self.client.patch(
            path, data=data, content_type="application/json", **self.auth(user)
        )

    # --- registrations list ----------------------------------------------

    def make_unconfirmed(self, prename, group=None):
        member = Member.objects.create(
            prename=prename,
            lastname="Reg",
            birth_date=timezone.now().date(),
            email=settings.TEST_MAIL,
            gender=DIVERSE,
            confirmed=False,
            confirmed_mail=True,
        )
        if group is not None:
            member.group.add(group)
        return member

    def test_registrations_all_with_manage_permission(self):
        manager = grant(self.admin_user, "may_manage_all_registrations")
        reg = self.make_unconfirmed("Regone")
        r = self.client.get("/api/members/registrations", **self.auth(manager))
        self.assertEqual(r.status_code, 200)
        self.assertIn(reg.pk, {m["id"] for m in r.json()})

    def test_registrations_scoped_to_led_groups(self):
        self.group.leiters.add(self.owner)
        in_group = self.make_unconfirmed("InGroup", group=self.group)
        elsewhere = self.make_unconfirmed("Elsewhere")
        r = self.client.get("/api/members/registrations", **self.auth(self.owner_user))
        self.assertEqual(r.status_code, 200)
        ids = {m["id"] for m in r.json()}
        self.assertIn(in_group.pk, ids)
        self.assertNotIn(elsewhere.pk, ids)

    # --- waiter PATCH -----------------------------------------------------

    def make_waiter(self, prename="Wait"):
        return MemberWaitingList.objects.create(
            prename=prename,
            lastname="Applicant",
            birth_date=timezone.now().date(),
            email=settings.TEST_MAIL,
            gender=DIVERSE,
        )

    def test_waiter_update_authorized(self):
        editor = grant(self.admin_user, "change_global_memberwaitinglist")
        waiter = self.make_waiter()
        r = self.patch("/api/members/waiters/{}".format(waiter.pk), editor, prename="Renamed")
        self.assertEqual(r.status_code, 200, r.content)
        waiter.refresh_from_db()
        self.assertEqual(waiter.prename, "Renamed")

    def test_waiter_update_forbidden(self):
        waiter = self.make_waiter()
        r = self.patch("/api/members/waiters/{}".format(waiter.pk), self.owner_user, prename="Nope")
        self.assertEqual(r.status_code, 403)

    def test_waiter_update_invalid_gender_422(self):
        editor = grant(self.admin_user, "change_global_memberwaitinglist")
        waiter = self.make_waiter()
        r = self.patch("/api/members/waiters/{}".format(waiter.pk), editor, gender=99)
        self.assertEqual(r.status_code, 422)

    # --- invitation note (taxis #684) -------------------------------------

    def invitation_path(self, invitation):
        return "/api/members/waiters/{}/invitations/{}".format(invitation.waiter_id, invitation.pk)

    def test_invitation_note_update_authorized(self):
        editor = grant(
            self.admin_user,
            "list_global_memberwaitinglist",
            "view_global_memberwaitinglist",
            "change_global_memberwaitinglist",
        )
        waiter = self.make_waiter()
        invitation = InvitationToGroup.objects.create(waiter=waiter, group=self.group)
        invitation.reject()
        note = "Dienstags keine Zeit, ab Herbst wieder fragen."
        r = self.patch(self.invitation_path(invitation), editor, note=note)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["note"], note)
        self.assertEqual(r.json()["status_code"], "rejected")
        self.assertTrue(r.json()["permissions"]["change"])
        invitation.refresh_from_db()
        self.assertEqual(invitation.note, note)
        self.assertTrue(invitation.rejected)

        # The detail lists it with the invitation, the list as the latest invitation's.
        detail = self.client.get("/api/members/waiters/{}".format(waiter.pk), **self.auth(editor))
        self.assertEqual(detail.json()["invitations"][0]["note"], note)
        rows = self.client.get("/api/members/waiters", **self.auth(editor)).json()
        self.assertEqual(
            {w["id"]: w["latest_group_invitation_note"] for w in rows}, {waiter.pk: note}
        )

    def test_invitation_note_update_forbidden_for_the_group_s_leader(self):
        """The leader of the invited group sees the entry and its note, but changing
        it is for whoever manages the waiting list, like the entry itself."""
        self.group.leiters.add(self.owner)
        waiter = self.make_waiter()
        invitation = InvitationToGroup.objects.create(
            waiter=waiter, group=self.group, note="Wochentag passt nicht"
        )
        detail = self.client.get(
            "/api/members/waiters/{}".format(waiter.pk), **self.auth(self.owner_user)
        )
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["invitations"][0]["note"], "Wochentag passt nicht")
        self.assertFalse(detail.json()["invitations"][0]["permissions"]["change"])
        r = self.patch(self.invitation_path(invitation), self.owner_user, note="Nope")
        self.assertEqual(r.status_code, 403)
        invitation.refresh_from_db()
        self.assertEqual(invitation.note, "Wochentag passt nicht")

    def test_invitation_note_needs_the_matching_waiter(self):
        editor = grant(self.admin_user, "change_global_memberwaitinglist")
        invitation = InvitationToGroup.objects.create(waiter=self.make_waiter(), group=self.group)
        other = self.make_waiter("Other")
        r = self.patch(
            "/api/members/waiters/{}/invitations/{}".format(other.pk, invitation.pk),
            editor,
            note="Falsch",
        )
        self.assertEqual(r.status_code, 404)

    def test_invitation_note_goes_with_the_waiter(self):
        waiter = self.make_waiter()
        InvitationToGroup.objects.create(waiter=waiter, group=self.group, note="Notiz")
        waiter.delete()
        self.assertFalse(InvitationToGroup.objects.filter(note="Notiz").exists())

    # --- excursion PATCH + approval gating --------------------------------

    def make_excursion(self, leader=None):
        excursion = Freizeit.objects.create(
            name="Zugspitze",
            tour_type=GEMEINSCHAFTS_TOUR,
            kilometers_traveled=10,
            difficulty=1,
        )
        if leader is not None:
            excursion.jugendleiter.add(leader)
        return excursion

    def test_excursion_update_base_field_authorized(self):
        excursion = self.make_excursion(leader=self.owner)
        r = self.patch(
            "/api/members/excursions/{}".format(excursion.pk),
            self.owner_user,
            name="Watzmann",
        )
        self.assertEqual(r.status_code, 200, r.content)
        excursion.refresh_from_db()
        self.assertEqual(excursion.name, "Watzmann")

    def test_excursion_update_forbidden_for_non_leader(self):
        excursion = self.make_excursion(leader=self.owner)
        r = self.patch(
            "/api/members/excursions/{}".format(excursion.pk),
            self.other_user,
            name="Nope",
        )
        self.assertEqual(r.status_code, 403)

    def test_excursion_approval_requires_permission(self):
        excursion = self.make_excursion(leader=self.owner)
        # Leader may change base fields but not the approval fields.
        r = self.patch(
            "/api/members/excursions/{}".format(excursion.pk),
            self.owner_user,
            approved=True,
        )
        self.assertEqual(r.status_code, 403)
        approver = grant(self.owner_user, "manage_approval_excursion", "view_approval_excursion")
        r = self.patch("/api/members/excursions/{}".format(excursion.pk), approver, approved=True)
        self.assertEqual(r.status_code, 200, r.content)
        excursion.refresh_from_db()
        self.assertTrue(excursion.approved)

    def test_excursion_approval_write_requires_view_permission(self):
        # The admin hid approved/approval_comments without view_approval_excursion,
        # so a manager who cannot view them must not change them either.
        excursion = self.make_excursion(leader=self.owner)
        manager = grant(self.owner_user, "manage_approval_excursion")
        url = "/api/members/excursions/{}".format(excursion.pk)
        for field, value in (("approved", True), ("approval_comments", "ok")):
            r = self.patch(url, manager, **{field: value})
            self.assertEqual(r.status_code, 403, field)
        excursion.refresh_from_db()
        self.assertIsNone(excursion.approved)
        self.assertEqual(excursion.approval_comments, "")

    def test_excursion_extra_youth_leaders_need_only_the_change_permission(self):
        # FreizeitAdmin's field permissions leave approved_extra_youth_leader_count
        # out: whoever may change the excursion may change it.
        excursion = self.make_excursion(leader=self.owner)
        url = "/api/members/excursions/{}".format(excursion.pk)
        r = self.patch(url, self.owner_user, approved_extra_youth_leader_count=2)
        self.assertEqual(r.status_code, 200, r.content)
        excursion.refresh_from_db()
        self.assertEqual(excursion.approved_extra_youth_leader_count, 2)
        r = self.patch(url, self.other_user, approved_extra_youth_leader_count=3)
        self.assertEqual(r.status_code, 403, r.content)
        excursion.refresh_from_db()
        self.assertEqual(excursion.approved_extra_youth_leader_count, 2)

    def test_excursion_approval_write_requires_manage_permission(self):
        excursion = self.make_excursion(leader=self.owner)
        viewer = grant(self.owner_user, "view_approval_excursion")
        url = "/api/members/excursions/{}".format(excursion.pk)
        for field, value in (("approved", True), ("approval_comments", "ok")):
            r = self.patch(url, viewer, **{field: value})
            self.assertEqual(r.status_code, 403, field)
        excursion.refresh_from_db()
        self.assertIsNone(excursion.approved)

    # --- note-list PATCH --------------------------------------------------

    def test_note_list_update_authorized(self):
        editor = grant(self.admin_user, "change_membernotelist")
        notelist = MemberNoteList.objects.create(title="Old", date=timezone.now().date())
        r = self.patch("/api/members/note-lists/{}".format(notelist.pk), editor, title="New")
        self.assertEqual(r.status_code, 200, r.content)
        notelist.refresh_from_db()
        self.assertEqual(notelist.title, "New")

    def test_note_list_update_forbidden(self):
        notelist = MemberNoteList.objects.create(title="Old", date=timezone.now().date())
        r = self.patch(
            "/api/members/note-lists/{}".format(notelist.pk), self.owner_user, title="New"
        )
        self.assertEqual(r.status_code, 403)

    # --- klettertreff PATCH -----------------------------------------------

    def make_klettertreff(self):
        return Klettertreff.objects.create(
            group=self.group, date=timezone.now().date(), location="Hall", topic="Bouldern"
        )

    def test_klettertreff_update_authorized(self):
        editor = grant(self.admin_user, "change_klettertreff")
        kt = self.make_klettertreff()
        r = self.patch("/api/members/klettertreff/{}".format(kt.pk), editor, topic="Toprope")
        self.assertEqual(r.status_code, 200, r.content)
        kt.refresh_from_db()
        self.assertEqual(kt.topic, "Toprope")

    def test_klettertreff_update_forbidden(self):
        kt = self.make_klettertreff()
        r = self.patch("/api/members/klettertreff/{}".format(kt.pk), self.owner_user, topic="Nope")
        self.assertEqual(r.status_code, 403)

    # --- member per-field permission gates --------------------------------

    def test_member_group_change_requires_permission(self):
        # The owner may change themselves (change_obj) but not the group field.
        r = self.patch(
            "/api/members/{}".format(self.owner.pk),
            self.owner_user,
            group_ids=[self.group.pk],
        )
        self.assertEqual(r.status_code, 403)
        allowed = grant(self.owner_user, "may_change_member_group")
        r = self.patch("/api/members/{}".format(self.owner.pk), allowed, group_ids=[self.group.pk])
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual({g.pk for g in self.owner.group.all()}, {self.group.pk})

    def test_joining_a_group_with_access_rights_needs_the_right_to_edit_access_lists(self):
        # A group's access list hands its rights to the group's members: who
        # joins it may change ``other``'s record.
        rights = Group.objects.create(name="Leiterrunde")
        PermissionGroup.objects.create(group=rights).change_members.add(self.other)
        plain = Group.objects.create(name="Ohne Rechte")
        PermissionGroup.objects.create(group=plain)
        editor = grant(self.admin_user, "may_change_member_group")
        path = "/api/members/{}".format(self.owner.pk)
        self.assertFalse(self.owner_user.has_perm("members.change_obj_member", self.other))
        for group_ids in ([rights.pk], [self.group.pk, rights.pk]):
            with self.subTest(group_ids=group_ids):
                r = self.patch(path, editor, group_ids=group_ids)
                self.assertEqual(r.status_code, 422, r.content)
                self.assertIn(str(rights.pk), r.json()["errors"]["group_ids"][0])
                self.assertFalse(self.owner.group.exists())
        # Groups whose access list is empty, or none at all, stay open.
        r = self.patch(path, editor, group_ids=[self.group.pk, plain.pk])
        self.assertEqual(r.status_code, 200, r.content)
        # Who may edit the access lists may also add members to such a group.
        editor = grant(self.admin_user, "change_permissiongroup")
        r = self.patch(path, editor, group_ids=[self.group.pk, plain.pk, rights.pk])
        self.assertEqual(r.status_code, 200, r.content)
        owner_user = User.objects.get(pk=self.owner_user.pk)
        self.assertTrue(owner_user.has_perm("members.change_obj_member", self.other))
        # Once a member, the group stays valid for whoever changes the other groups,
        # and leaving it needs nothing more.
        editor.user_permissions.remove(
            *editor.user_permissions.filter(codename="change_permissiongroup")
        )
        editor = User.objects.get(pk=editor.pk)
        r = self.patch(path, editor, group_ids=[rights.pk])
        self.assertEqual(r.status_code, 200, r.content)
        r = self.patch(path, editor, group_ids=[])
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(self.owner.group.exists())

    def test_creating_a_member_in_a_group_with_access_rights(self):
        rights = Group.objects.create(name="Leiterrunde")
        PermissionGroup.objects.create(group=rights).list_groups.add(self.group)
        creator = grant(self.admin_user, "add_global_member", "may_change_member_group")
        payload = {"prename": "Neue", "lastname": "Person", "gender": DIVERSE}
        r = self.client.post(
            "/api/members/",
            data={**payload, "group_ids": [rights.pk]},
            content_type="application/json",
            **self.auth(creator),
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn("group_ids", r.json()["errors"])
        self.assertFalse(Member.objects.filter(prename="Neue").exists())

    def test_member_organizational_change_requires_permission(self):
        r = self.patch("/api/members/{}".format(self.owner.pk), self.owner_user, has_key=True)
        self.assertEqual(r.status_code, 403)
        allowed = grant(self.owner_user, "may_change_organizationals")
        r = self.patch("/api/members/{}".format(self.owner.pk), allowed, has_key=True)
        self.assertEqual(r.status_code, 200, r.content)
        self.owner.refresh_from_db()
        self.assertTrue(self.owner.has_key)

    def test_member_expanded_scalar_update(self):
        r = self.patch(
            "/api/members/{}".format(self.owner.pk),
            self.owner_user,
            dav_badge_no="123/00/012345",
            climbing_badge="Toprope",
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.owner.refresh_from_db()
        self.assertEqual(self.owner.dav_badge_no, "123/00/012345")
        self.assertEqual(self.owner.climbing_badge, "Toprope")

    # --- training PATCH: category / activity ------------------------------

    def test_training_update_category_and_activity(self):
        cat_a = TrainingCategory.objects.create(name="Grundkurs", permission_needed=False)
        cat_b = TrainingCategory.objects.create(name="Aufbaukurs", permission_needed=False)
        activity = ActivityCategory.objects.create(
            name="Klettern", ljp_category="Klettern", description="x"
        )
        training = MemberTraining.objects.create(member=self.owner, title="Kurs", category=cat_a)
        r = self.patch(
            "/api/members/trainings/{}".format(training.pk),
            self.owner_user,
            category_id=cat_b.pk,
            activity_ids=[activity.pk],
        )
        self.assertEqual(r.status_code, 200, r.content)
        training.refresh_from_db()
        self.assertEqual(training.category_id, cat_b.pk)
        self.assertEqual({a.pk for a in training.activity.all()}, {activity.pk})

    # --- selector category CRUD -------------------------------------------

    def test_activity_categories_list_requires_permission(self):
        ActivityCategory.objects.create(name="Klettern", ljp_category="Klettern", description="x")
        r = self.client.get("/api/members/activity-categories", **self.auth(self.owner_user))
        self.assertEqual(r.status_code, 403)
        viewer = grant(self.owner_user, "view_activitycategory")
        r = self.client.get("/api/members/activity-categories", **self.auth(viewer))
        self.assertEqual(r.status_code, 200)
        self.assertTrue(any(c["name"] == "Klettern" for c in r.json()))

    def test_activity_category_create_and_validation(self):
        creator = grant(self.owner_user, "add_activitycategory")
        r = self.client.post(
            "/api/members/activity-categories",
            data={"name": "Ski", "ljp_category": "Winter", "description": "d"},
            content_type="application/json",
            **self.auth(creator),
        )
        self.assertEqual(r.status_code, 201, r.content)
        self.assertTrue(ActivityCategory.objects.filter(name="Ski").exists())

    def test_activity_category_create_invalid_choice_422(self):
        creator = grant(self.owner_user, "add_activitycategory")
        r = self.client.post(
            "/api/members/activity-categories",
            data={"name": "Bad", "ljp_category": "NotAChoice", "description": "d"},
            content_type="application/json",
            **self.auth(creator),
        )
        self.assertEqual(r.status_code, 422)

    def test_training_categories_list_requires_permission(self):
        TrainingCategory.objects.create(name="Grundkurs", permission_needed=False)
        r = self.client.get("/api/members/training-categories", **self.auth(self.owner_user))
        self.assertEqual(r.status_code, 403)
        viewer = grant(self.owner_user, "view_trainingcategory")
        r = self.client.get("/api/members/training-categories", **self.auth(viewer))
        self.assertEqual(r.status_code, 200)
        self.assertTrue(any(c["name"] == "Grundkurs" for c in r.json()))

    # --- enums ------------------------------------------------------------

    def test_member_enums_lists_gender_choices(self):
        r = self.client.get("/api/members/enums", **self.auth(self.owner_user))
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertIn("gender", body)
        self.assertEqual(
            {opt["value"] for opt in body["gender"]},
            {0, 1, 2},
        )
        # ``gender`` has no model default, so nothing in its list is marked.
        self.assertTrue(all(opt["default"] is False for opt in body["gender"]))

    def test_activity_enums_lists_all_fields(self):
        # Any authenticated user may read this static metadata, like ``/enums``.
        r = self.client.get("/api/members/activities/enums", **self.auth(self.owner_user))
        self.assertEqual(r.status_code, 200, r.content)
        body = r.json()
        self.assertEqual(
            set(body.keys()),
            {
                "weekday",
                "difficulty",
                "tour_type",
                "tour_approach",
                "ljp_category",
                "category",
                "goal",
                "not_bw_reason",
            },
        )
        self.assertIn({"value": 0, "label": "Montag", "default": False}, body["weekday"])
        self.assertIn(
            {"value": "Klettern", "label": "Klettern", "default": False}, body["ljp_category"]
        )

    def test_activity_enums_flag_the_model_defaults(self):
        r = self.client.get("/api/members/activities/enums", **self.auth(self.owner_user))
        body = r.json()
        # ``tour_approach`` defaults to Muskelkraft (0) on the model; ``weekday``
        # has no default at all, so nothing in its list is marked.
        self.assertEqual([c["value"] for c in body["tour_approach"] if c["default"]], [0])
        self.assertEqual([c["value"] for c in body["weekday"] if c["default"]], [])
        self.assertEqual([c["value"] for c in body["category"] if c["default"]], [2])
        self.assertEqual([c["value"] for c in body["goal"] if c["default"]], [1])

    # --- expanded brief / detail payloads ---------------------------------

    def test_member_brief_exposes_admin_columns(self):
        r = self.client.get("/api/members/", **self.auth(self.owner_user))
        self.assertEqual(r.status_code, 200)
        row = next(m for m in r.json() if m["id"] == self.owner.pk)
        for key in ("birth_date", "email", "phone_number", "echoed", "age", "activity_score"):
            self.assertIn(key, row)

    def test_member_detail_exposes_expanded_fields(self):
        r = self.client.get("/api/members/{}".format(self.owner.pk), **self.auth(self.owner_user))
        self.assertEqual(r.status_code, 200)
        body = r.json()
        for key in (
            "gender_display",
            "good_conduct_certificate_valid",
            "skills",
            "activities",
            "allergies",
        ):
            self.assertIn(key, body)
