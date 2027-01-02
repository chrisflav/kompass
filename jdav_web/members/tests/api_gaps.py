"""End-to-end tests for the parity-gap members REST API endpoints.

These cover the endpoints added to close admin/API parity gaps:

* the ``confirmed`` flag on the member listing,
* the training PATCH endpoint,
* the waiting-list group-invite action,
* the Klettertreff list/detail endpoints,
* the member note-list list/detail endpoints, and
* the group detail/edit endpoints.

They exercise the real OAuth2 bearer authentication path and the same
object/global permission gates the Django admin enforces, reusing the helpers
from :mod:`members.tests.api`.
"""

from contrib.testing import ApiTestMixin
from contrib.testing import make_member_user
from django.conf import settings
from django.test import TestCase
from django.utils import timezone
from mailer.models import EmailAddress
from members.models import DIVERSE
from members.models import Group
from members.models import InvitationToGroup
from members.models import Klettertreff
from members.models import KlettertreffAttendee
from members.models import Member
from members.models import MemberNoteList
from members.models import MemberTraining
from members.models import MemberWaitingList
from members.models import PermissionGroup
from members.models import TrainingCategory

from .api import grant


class ApiGapsTestCase(ApiTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.owner_user, cls.owner = make_member_user("gapowner")
        cls.other_user, cls.other = make_member_user("gapother")
        cls.admin_user, cls.admin = make_member_user("gapadmin")
        cls.group = Group.objects.create(name="Gipfelstuermer", year_from=2010, year_to=2015)

    # --- confirmed flag on the member listing -----------------------------

    def test_member_list_exposes_confirmed_flag(self):
        admin = grant(self.admin_user, "list_global_member", "view_global_member")
        r = self.client.get("/api/members/", **self.auth(admin))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json())
        for entry in r.json():
            self.assertIn("confirmed", entry)
            self.assertTrue(entry["confirmed"])

    # --- training update --------------------------------------------------

    def _make_training(self, member):
        category = TrainingCategory.objects.create(name="Grundkurs", permission_needed=False)
        return MemberTraining.objects.create(member=member, title="Kletterkurs", category=category)

    def test_update_training_self_allowed(self):
        training = self._make_training(self.owner)
        r = self.client.patch(
            "/api/members/trainings/{}".format(training.pk),
            data={"title": "Aufbaukurs", "comments": "gut", "member_id": self.owner.pk},
            content_type="application/json",
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        training.refresh_from_db()
        self.assertEqual(training.title, "Aufbaukurs")
        self.assertEqual(training.comments, "gut")
        self.assertEqual(training.member, self.owner)

    def test_update_training_success_status_needs_manage_success_trainings(self):
        # Admin parity: TrainingOnMemberInline makes participated/passed read-only
        # without members.manage_success_trainings, so the member cannot mark
        # their own training as passed.
        training = self._make_training(self.owner)
        for field in ("participated", "passed"):
            r = self.client.patch(
                "/api/members/trainings/{}".format(training.pk),
                data={"title": "Aufbaukurs", field: True},
                content_type="application/json",
                **self.auth(self.owner_user),
            )
            self.assertEqual(r.status_code, 403, r.content)
        training.refresh_from_db()
        self.assertEqual(training.title, "Kletterkurs")
        self.assertFalse(training.participated)
        self.assertFalse(training.passed)

    def test_update_training_success_status_with_manage_success_trainings(self):
        # Without a global training permission, only an owner can reach the
        # training at all (change_obj is is_oneself), so the owner is the one
        # user for whom manage_success_trainings alone decides the outcome.
        training = self._make_training(self.owner)
        manager = grant(self.owner_user, "manage_success_trainings")
        r = self.client.patch(
            "/api/members/trainings/{}".format(training.pk),
            data={"participated": True, "passed": True},
            content_type="application/json",
            **self.auth(manager),
        )
        self.assertEqual(r.status_code, 200, r.content)
        training.refresh_from_db()
        self.assertTrue(training.participated)
        self.assertTrue(training.passed)

    def test_manage_success_trainings_alone_does_not_reach_other_trainings(self):
        training = self._make_training(self.owner)
        manager = grant(self.admin_user, "manage_success_trainings")
        r = self.client.patch(
            "/api/members/trainings/{}".format(training.pk),
            data={"participated": True, "passed": True},
            content_type="application/json",
            **self.auth(manager),
        )
        self.assertEqual(r.status_code, 403, r.content)
        training.refresh_from_db()
        self.assertFalse(training.participated)
        self.assertFalse(training.passed)

    def _training_officer(self):
        # The global training permissions of the stock training group
        # (migrations 0010/0043/0045), which never held manage_success_trainings.
        return grant(
            self.admin_user,
            "add_global_membertraining",
            "change_global_membertraining",
            "list_global_membertraining",
            "view_global_membertraining",
        )

    def test_update_training_success_status_with_change_global_membertraining(self):
        # Admin parity: the standalone training admin has no field restrictions.
        training = self._make_training(self.owner)
        r = self.client.patch(
            "/api/members/trainings/{}".format(training.pk),
            data={"participated": True, "passed": True},
            content_type="application/json",
            **self.auth(self._training_officer()),
        )
        self.assertEqual(r.status_code, 200, r.content)
        training.refresh_from_db()
        self.assertTrue(training.participated)
        self.assertTrue(training.passed)

    def test_create_training_success_status_with_add_global_membertraining(self):
        category = TrainingCategory.objects.create(name="Grundkurs", permission_needed=False)
        payload = {
            "title": "Kletterschein",
            "member_id": self.owner.pk,
            "category_id": category.pk,
            "participated": True,
            "passed": True,
        }
        r = self.client.post(
            "/api/members/trainings",
            data=payload,
            content_type="application/json",
            **self.auth(self._training_officer()),
        )
        self.assertEqual(r.status_code, 201, r.content)
        training = MemberTraining.objects.get(title="Kletterschein")
        self.assertTrue(training.participated)
        self.assertTrue(training.passed)

    def test_create_training_needs_add_global_membertraining(self):
        # manage_success_trainings covers the success status, not creating.
        category = TrainingCategory.objects.create(name="Grundkurs", permission_needed=False)
        manager = grant(self.owner_user, "manage_success_trainings")
        r = self.client.post(
            "/api/members/trainings",
            data={
                "title": "Kletterschein",
                "member_id": self.owner.pk,
                "category_id": category.pk,
                "passed": True,
            },
            content_type="application/json",
            **self.auth(manager),
        )
        self.assertEqual(r.status_code, 403, r.content)
        self.assertFalse(MemberTraining.objects.filter(title="Kletterschein").exists())

    def test_update_training_reassign_to_other_member_forbidden(self):
        # The owner may change their own training, but not hand it to someone
        # they may not change trainings of — confirmed or not.
        unconfirmed = Member.all_objects.create(
            prename="Neu",
            lastname="Ling",
            birth_date=timezone.now().date(),
            email=settings.TEST_MAIL,
            gender=DIVERSE,
            confirmed=False,
        )
        training = self._make_training(self.owner)
        for target in (self.other, unconfirmed):
            r = self.client.patch(
                "/api/members/trainings/{}".format(training.pk),
                data={"member_id": target.pk},
                content_type="application/json",
                **self.auth(self.owner_user),
            )
            self.assertEqual(r.status_code, 403, r.content)
        training.refresh_from_db()
        self.assertEqual(training.member, self.owner)

    def test_update_training_reassign_with_change_permission(self):
        training = self._make_training(self.owner)
        admin = grant(self.admin_user, "change_global_membertraining")
        r = self.client.patch(
            "/api/members/trainings/{}".format(training.pk),
            data={"member_id": self.other.pk},
            content_type="application/json",
            **self.auth(admin),
        )
        self.assertEqual(r.status_code, 200, r.content)
        training.refresh_from_db()
        self.assertEqual(training.member, self.other)

    def test_update_training_reassign_to_unknown_member_is_invalid(self):
        training = self._make_training(self.owner)
        admin = grant(self.admin_user, "change_global_membertraining")
        r = self.client.patch(
            "/api/members/trainings/{}".format(training.pk),
            data={"member_id": 999999},
            content_type="application/json",
            **self.auth(admin),
        )
        self.assertEqual(r.status_code, 422, r.content)
        training.refresh_from_db()
        self.assertEqual(training.member, self.owner)

    def test_update_training_other_forbidden(self):
        training = self._make_training(self.owner)
        r = self.client.patch(
            "/api/members/trainings/{}".format(training.pk),
            data={"title": "Hijack"},
            content_type="application/json",
            **self.auth(self.other_user),
        )
        self.assertEqual(r.status_code, 403)
        training.refresh_from_db()
        self.assertEqual(training.title, "Kletterkurs")

    def test_training_names_its_member(self):
        """``view_global_membertraining`` shows the training, not the member's
        record: the admin's training list named the member and nothing more."""
        self.other.phone_number = "+49 123"
        self.other.save()
        training = self._make_training(self.other)
        viewer_user = grant(self.admin_user, "view_global_membertraining")
        self.assertFalse(viewer_user.has_perm("members.view_obj_member", self.other))
        r = self.client.get(
            "/api/members/trainings/{}".format(training.pk), **self.auth(viewer_user)
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["member"], {"id": self.other.pk, "name": self.other.name})

    # --- waiting-list group invite ----------------------------------------

    def _make_waiter(self, prename="Applicant"):
        return MemberWaitingList.objects.create(
            prename=prename,
            lastname="Wait",
            birth_date=timezone.now().date(),
            email=settings.TEST_MAIL,
            gender=DIVERSE,
        )

    def test_invite_waiter_forbidden_without_permission(self):
        waiter = self._make_waiter()
        r = self.client.post(
            "/api/members/waiters/{}/invite".format(waiter.pk),
            data={"group_id": self.group.pk},
            content_type="application/json",
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 403)
        self.assertFalse(InvitationToGroup.objects.filter(waiter=waiter).exists())

    def test_invite_waiter_success(self):
        from django.core import mail

        manager = grant(self.admin_user, "change_global_memberwaitinglist")
        self.group.contact_email = EmailAddress.objects.create(name="gipfel")
        self.group.save()
        waiter = self._make_waiter()
        r = self.client.post(
            "/api/members/waiters/{}/invite".format(waiter.pk),
            data={"group_id": self.group.pk},
            content_type="application/json",
            **self.auth(manager),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(InvitationToGroup.objects.filter(waiter=waiter, group=self.group).exists())
        self.assertTrue(len(mail.outbox) >= 1)

    def test_invite_waiter_without_contact_email_rejected(self):
        manager = grant(self.admin_user, "change_global_memberwaitinglist")
        waiter = self._make_waiter()
        r = self.client.post(
            "/api/members/waiters/{}/invite".format(waiter.pk),
            data={"group_id": self.group.pk},
            content_type="application/json",
            **self.auth(manager),
        )
        self.assertEqual(r.status_code, 422)
        # The refusal names the acknowledge flag, so the SPA can ask for it.
        warning = r.json()["errors"]["confirm_without_contact_email"][0]
        self.assertIn(self.group.name, warning)
        self.assertFalse(InvitationToGroup.objects.filter(waiter=waiter).exists())
        # The SPA warns with the very same text before sending.
        r = self.client.get("/api/members/groups", **self.auth(grant(manager, "view_group")))
        listed = {row["id"]: row for row in r.json()}
        self.assertEqual(listed[self.group.pk]["missing_contact_email_warning"], warning)

    def test_invite_waiter_without_contact_email_confirmed(self):
        """Acknowledging the missing contact email invites without CC (#264)."""
        from django.core import mail

        manager = grant(self.admin_user, "change_global_memberwaitinglist")
        waiter = self._make_waiter()
        r = self.client.post(
            "/api/members/waiters/{}/invite".format(waiter.pk),
            data={"group_id": self.group.pk, "confirm_without_contact_email": True},
            content_type="application/json",
            **self.auth(manager),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(InvitationToGroup.objects.filter(waiter=waiter, group=self.group).exists())
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].cc, [])
        self.assertNotIn("None", mail.outbox[0].body)

    def test_invite_waiter_confirm_flag_needs_permission(self):
        """The acknowledge flag does not bypass the permission check."""
        waiter = self._make_waiter()
        r = self.client.post(
            "/api/members/waiters/{}/invite".format(waiter.pk),
            data={"group_id": self.group.pk, "confirm_without_contact_email": True},
            content_type="application/json",
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 403)
        self.assertFalse(InvitationToGroup.objects.filter(waiter=waiter).exists())

    def test_invite_waiter_with_contact_email_ignores_flag(self):
        """With a contact email the flag changes nothing: the group is CC'd."""
        from django.core import mail

        manager = grant(self.admin_user, "change_global_memberwaitinglist")
        self.group.contact_email = EmailAddress.objects.create(name="gipfel")
        self.group.save()
        waiter = self._make_waiter()
        r = self.client.post(
            "/api/members/waiters/{}/invite".format(waiter.pk),
            data={"group_id": self.group.pk, "confirm_without_contact_email": True},
            content_type="application/json",
            **self.auth(manager),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(mail.outbox[-1].cc, [self.group.contact_email.email])

    def test_invite_waiter_to_a_group_with_access_rights(self):
        """The registration joins the group, so its rights need the right to grant them."""
        rights = Group.objects.create(name="Leiterrunde")
        PermissionGroup.objects.create(group=rights).list_groups.add(self.group)
        manager = grant(self.admin_user, "change_global_memberwaitinglist")
        waiter = self._make_waiter()
        path = "/api/members/waiters/{}/invite".format(waiter.pk)
        payload = {"group_id": rights.pk, "confirm_without_contact_email": True}
        r = self.client.post(
            path, data=payload, content_type="application/json", **self.auth(manager)
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn(str(rights.pk), r.json()["errors"]["group_id"][0])
        self.assertFalse(InvitationToGroup.objects.filter(waiter=waiter).exists())
        # Editing the access lists is not enough: the list grants ``members.list``.
        editor = grant(manager, "change_permissiongroup")
        r = self.client.post(
            path, data=payload, content_type="application/json", **self.auth(editor)
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn("Mitglieder auflisten", r.json()["errors"]["group_id"][0])
        editor = grant(editor, "list_global_member")
        r = self.client.post(
            path, data=payload, content_type="application/json", **self.auth(editor)
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(InvitationToGroup.objects.filter(waiter=waiter, group=rights).exists())

    # --- klettertreff -----------------------------------------------------

    def _make_klettertreff(self):
        kt = Klettertreff.objects.create(location="Kletterhalle", topic="Toprope", group=self.group)
        kt.jugendleiter.add(self.owner)
        KlettertreffAttendee.objects.create(member=self.other, klettertreff=kt)
        return kt

    def test_klettertreff_list_forbidden_without_permission(self):
        r = self.client.get("/api/members/klettertreff", **self.auth(self.owner_user))
        self.assertEqual(r.status_code, 403)

    def test_klettertreff_listed_with_permission(self):
        kt = self._make_klettertreff()
        viewer = grant(self.admin_user, "view_klettertreff")
        r = self.client.get("/api/members/klettertreff", **self.auth(viewer))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual({k["id"] for k in r.json()}, {kt.pk})

    def test_klettertreff_detail_with_permission(self):
        kt = self._make_klettertreff()
        viewer = grant(self.admin_user, "view_klettertreff")
        r = self.client.get("/api/members/klettertreff/{}".format(kt.pk), **self.auth(viewer))
        self.assertEqual(r.status_code, 200, r.content)
        body = r.json()
        self.assertEqual(body["location"], "Kletterhalle")
        self.assertEqual(body["group"]["id"], self.group.pk)
        # Leaders and attendees are named by id and name only: none of their
        # personal data (email, phone, birth date, comments, groups) is sent.
        self.assertEqual(body["jugendleiter"], [{"id": self.owner.pk, "name": self.owner.name}])
        attendee = KlettertreffAttendee.objects.get(klettertreff=kt)
        self.assertEqual(
            body["attendees"],
            [
                {
                    "id": attendee.pk,
                    "klettertreff_id": kt.pk,
                    "member": {"id": self.other.pk, "name": self.other.name},
                }
            ],
        )

    def test_klettertreff_detail_forbidden_without_permission(self):
        kt = self._make_klettertreff()
        r = self.client.get(
            "/api/members/klettertreff/{}".format(kt.pk), **self.auth(self.owner_user)
        )
        self.assertEqual(r.status_code, 403)

    # --- member note lists ------------------------------------------------

    def _make_note_list(self):
        note_list = MemberNoteList.objects.create(title="Ausfahrt", date=timezone.now().date())
        note_list.add_members(Member.objects.filter(pk=self.owner.pk))
        return note_list

    def test_note_lists_forbidden_without_permission(self):
        r = self.client.get("/api/members/note-lists", **self.auth(self.owner_user))
        self.assertEqual(r.status_code, 403)

    def test_note_lists_listed_with_permission(self):
        note_list = self._make_note_list()
        viewer = grant(self.admin_user, "view_membernotelist")
        r = self.client.get("/api/members/note-lists", **self.auth(viewer))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual({n["id"] for n in r.json()}, {note_list.pk})

    def test_note_list_detail_with_permission(self):
        note_list = self._make_note_list()
        viewer = grant(self.admin_user, "view_membernotelist")
        r = self.client.get("/api/members/note-lists/{}".format(note_list.pk), **self.auth(viewer))
        self.assertEqual(r.status_code, 200, r.content)
        body = r.json()
        self.assertEqual(body["title"], "Ausfahrt")
        self.assertEqual({m["id"] for m in body["members"]}, {self.owner.pk})

    def test_note_list_detail_forbidden_without_permission(self):
        note_list = self._make_note_list()
        r = self.client.get(
            "/api/members/note-lists/{}".format(note_list.pk), **self.auth(self.owner_user)
        )
        self.assertEqual(r.status_code, 403)

    # --- group detail + edit ----------------------------------------------

    def test_group_detail_forbidden_without_permission(self):
        r = self.client.get(
            "/api/members/groups/{}".format(self.group.pk), **self.auth(self.owner_user)
        )
        self.assertEqual(r.status_code, 403)

    def test_group_detail_with_permission(self):
        viewer = grant(self.admin_user, "view_group")
        r = self.client.get("/api/members/groups/{}".format(self.group.pk), **self.auth(viewer))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["name"], "Gipfelstuermer")

    def test_group_update_forbidden_without_permission(self):
        r = self.client.patch(
            "/api/members/groups/{}".format(self.group.pk),
            data={"description": "hijacked"},
            content_type="application/json",
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 403)
        self.group.refresh_from_db()
        self.assertNotEqual(self.group.description, "hijacked")

    def test_group_update_with_permission(self):
        editor = grant(self.admin_user, "view_group", "change_group")
        r = self.client.patch(
            "/api/members/groups/{}".format(self.group.pk),
            data={"description": "Bergsteiger", "year_from": 2000},
            content_type="application/json",
            **self.auth(editor),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.group.refresh_from_db()
        self.assertEqual(self.group.description, "Bergsteiger")
        self.assertEqual(self.group.year_from, 2000)

    def test_group_website_registration_flag_round_trips(self):
        # Without the Django admin the API is the only way to set the flag that
        # gates the registration link on the public group page.
        editor = grant(self.admin_user, "view_group", "change_group")
        r = self.client.patch(
            "/api/members/groups/{}".format(self.group.pk),
            data={"show_website_registration": True},
            content_type="application/json",
            **self.auth(editor),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.group.refresh_from_db()
        self.assertTrue(self.group.show_website_registration)

        r = self.client.get("/api/members/groups/{}".format(self.group.pk), **self.auth(editor))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["show_website_registration"])
