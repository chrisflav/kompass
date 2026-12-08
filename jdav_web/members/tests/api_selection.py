"""Tests for putting a member selection on a note list, excursion or message.

The API side of ``MemberAdmin.create_object_from`` (members/api/selection.py)
and the excursion create route's ``participant_ids``.
"""

import datetime
import uuid

from django.conf import settings
from django.contrib.auth.models import Permission
from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone
from mailer.models import Message
from members.models import DIVERSE
from members.models import Freizeit
from members.models import GEMEINSCHAFTS_TOUR
from members.models import Group
from members.models import Member
from members.models import MemberNoteList
from members.models import MUSKELKRAFT_ANREISE
from members.models import PermissionMember
from oauth2_provider.models import get_access_token_model

from .api import Application
from .api import make_member_user

AccessToken = get_access_token_model()

TARGETS = "/api/members/selection/targets"
ADD = "/api/members/selection/add"
EXCURSIONS = "/api/members/excursions"


def grant(user, *perms):
    """Grant ``app.codename`` permissions; returns a fresh user (clean perm cache)."""
    for perm in perms:
        app_label, codename = perm.split(".")
        user.user_permissions.add(
            Permission.objects.get(content_type__app_label=app_label, codename=codename)
        )
    return User.objects.get(pk=user.pk)


class SelectionApiTestCase(TestCase):
    def setUp(self):
        self.application = Application.objects.create(
            name="selection-client",
            client_type=Application.CLIENT_CONFIDENTIAL,
            authorization_grant_type=Application.GRANT_PASSWORD,
            client_secret="test-secret",
        )
        # A youth leader: lists the members of their group, changes the
        # excursions of their group and their own messages.
        self.leader_user, self.leader = make_member_user("leader")
        self.group = Group.objects.create(name="Gipfelstuermer", year_from=2010, year_to=2015)
        self.group.leiters.add(self.leader)
        PermissionMember.objects.create(member=self.leader).list_groups.add(self.group)
        self.anna = self._member("Anna", group=self.group)
        self.ben = self._member("Ben", group=self.group)
        # Not in the leader's group: outside their scope.
        self.zoe = self._member("Zoe")
        self.plain_user, self.plain = make_member_user("plain")

        self.own_excursion = self._excursion("Hochtour", datetime.date(2025, 6, 1))
        self.own_excursion.groups.add(self.group)
        self.foreign_excursion = self._excursion("Skitour", datetime.date(2025, 1, 1))
        self.note_list = MemberNoteList.objects.create(
            title="Ausruestung", date=datetime.date(2025, 3, 1)
        )
        self.draft = Message.objects.create(
            subject="Treffpunkt", content="x", created_by=self.leader
        )
        self.sent = Message.objects.create(
            subject="Alt", content="x", created_by=self.leader, sent=True
        )
        self.foreign_draft = Message.objects.create(
            subject="Fremd", content="x", created_by=self.plain
        )

    def _member(self, prename, group=None):
        member = Member.objects.create(
            prename=prename,
            lastname="Test",
            birth_date=timezone.now().date(),
            email=settings.TEST_MAIL,
            gender=DIVERSE,
        )
        if group is not None:
            member.group.add(group)
        return member

    def _excursion(self, name, date):
        return Freizeit.objects.create(
            name=name,
            difficulty=1,
            tour_type=GEMEINSCHAFTS_TOUR,
            tour_approach=MUSKELKRAFT_ANREISE,
            date=timezone.make_aware(datetime.datetime.combine(date, datetime.time(8))),
        )

    def auth(self, user):
        token = AccessToken.objects.create(
            user=user,
            application=self.application,
            token="tok-{}-{}".format(user.username, uuid.uuid4().hex[:8]),
            expires=timezone.now() + datetime.timedelta(days=1),
            scope="read write kompass-api",
        )
        return {"HTTP_AUTHORIZATION": "Bearer {}".format(token.token)}

    def targets(self, user):
        r = self.client.get(TARGETS, **self.auth(user))
        self.assertEqual(r.status_code, 200, r.content)
        return {t["kind"]: t["entries"] for t in r.json()}

    def add(self, user, kind, target, members):
        return self.client.post(
            ADD,
            {"kind": kind, "target_id": target.pk, "member_ids": [m.pk for m in members]},
            content_type="application/json",
            **self.auth(user),
        )

    def leader_with(self, *perms):
        return grant(self.leader_user, *perms)

    @staticmethod
    def on_list(obj):
        return set(obj.membersonlist.values_list("member_id", flat=True))

    # --- targets ----------------------------------------------------------

    def test_targets_without_any_create_permission_are_empty(self):
        self.assertEqual(self.targets(self.plain_user), {})

    def test_targets_list_the_entries_the_caller_may_change(self):
        user = self.leader_with(
            "members.add_global_freizeit", "members.add_membernotelist", "mailer.add_global_message"
        )
        targets = self.targets(user)
        # Only the excursion of the led group, not the foreign one.
        self.assertEqual(
            targets["excursion"],
            [{"id": self.own_excursion.pk, "display": "Hochtour - 01.06.2025"}],
        )
        # Note lists need the global change permission, which the leader lacks.
        self.assertEqual(targets["note_list"], [])
        # Only their own unsent message.
        self.assertEqual(targets["message"], [{"id": self.draft.pk, "display": "Treffpunkt"}])

    def test_targets_for_a_superuser_list_everything_in_admin_order(self):
        superuser = User.objects.create_superuser("root", "root@example.org", "secret")
        later = MemberNoteList.objects.create(title="Neu", date=datetime.date(2025, 9, 1))
        targets = self.targets(superuser)
        self.assertEqual([k for k in targets], ["note_list", "excursion", "message"])
        self.assertEqual([e["id"] for e in targets["note_list"]], [later.pk, self.note_list.pk])
        self.assertEqual(
            [e["display"] for e in targets["note_list"]],
            ["Neu - 01.09.2025", "Ausruestung - 01.03.2025"],
        )
        self.assertEqual(
            [e["id"] for e in targets["excursion"]],
            [self.own_excursion.pk, self.foreign_excursion.pk],
        )
        # Sent messages can no longer take recipients.
        self.assertEqual(
            [e["id"] for e in targets["message"]], [self.foreign_draft.pk, self.draft.pk]
        )

    # --- add: refused -----------------------------------------------------

    def test_add_without_the_kinds_create_permission_is_refused(self):
        user = self.leader_with("members.add_global_freizeit")
        r = self.add(user, "message", self.draft, [self.anna])
        self.assertEqual(r.status_code, 403, r.content)
        self.assertFalse(self.draft.to_members.exists())
        r = self.add(self.plain_user, "excursion", self.own_excursion, [self.anna])
        self.assertEqual(r.status_code, 403, r.content)
        self.assertEqual(self.on_list(self.own_excursion), set())

    def test_add_to_an_entry_the_caller_may_not_change_is_not_found(self):
        user = self.leader_with(
            "members.add_global_freizeit", "members.add_membernotelist", "mailer.add_global_message"
        )
        for kind, target in [
            ("excursion", self.foreign_excursion),
            ("note_list", self.note_list),
            ("message", self.foreign_draft),
            ("message", self.sent),
        ]:
            r = self.add(user, kind, target, [self.anna])
            self.assertEqual(r.status_code, 404, (kind, r.content))
        self.assertEqual(self.on_list(self.foreign_excursion), set())
        self.assertEqual(self.on_list(self.note_list), set())
        self.assertFalse(self.sent.to_members.exists())

    def test_add_members_outside_the_callers_scope_is_refused(self):
        user = self.leader_with("members.add_global_freizeit")
        r = self.add(user, "excursion", self.own_excursion, [self.anna, self.zoe])
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn(str(self.zoe.pk), r.json()["errors"]["member_ids"][0])
        self.assertEqual(self.on_list(self.own_excursion), set())

    def test_add_an_empty_selection_is_refused(self):
        user = self.leader_with("members.add_global_freizeit")
        r = self.add(user, "excursion", self.own_excursion, [])
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn("member_ids", r.json()["errors"])

    # --- add: behaviour ---------------------------------------------------

    def test_add_to_an_excursion(self):
        user = self.leader_with("members.add_global_freizeit")
        r = self.add(user, "excursion", self.own_excursion, [self.anna, self.ben])
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(
            r.json(), {"kind": "excursion", "target_id": self.own_excursion.pk, "count": 2}
        )
        self.assertEqual(self.on_list(self.own_excursion), {self.anna.pk, self.ben.pk})
        # Adding again keeps one entry per member.
        r = self.add(user, "excursion", self.own_excursion, [self.anna])
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.own_excursion.membersonlist.count(), 2)

    def test_add_to_a_note_list(self):
        user = self.leader_with("members.add_membernotelist", "members.change_membernotelist")
        r = self.add(user, "note_list", self.note_list, [self.anna, self.ben])
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["count"], 2)
        self.assertEqual(self.on_list(self.note_list), {self.anna.pk, self.ben.pk})

    def test_add_to_a_message(self):
        user = self.leader_with("mailer.add_global_message")
        r = self.add(user, "message", self.draft, [self.anna])
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(list(self.draft.to_members.all()), [self.anna])

    def test_global_member_listing_widens_the_scope(self):
        user = self.leader_with("members.add_global_freizeit", "members.list_global_member")
        r = self.add(user, "excursion", self.own_excursion, [self.zoe])
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.on_list(self.own_excursion), {self.zoe.pk})

    # --- excursion create with participants -------------------------------

    def create_excursion(self, user, participants):
        return self.client.post(
            EXCURSIONS,
            {
                "name": "Aus Auswahl",
                "difficulty": 1,
                "tour_type": GEMEINSCHAFTS_TOUR,
                "participant_ids": [m.pk for m in participants],
            },
            content_type="application/json",
            **self.auth(user),
        )

    def test_create_excursion_with_participants(self):
        user = self.leader_with("members.add_global_freizeit")
        r = self.create_excursion(user, [self.anna, self.ben])
        self.assertEqual(r.status_code, 201, r.content)
        excursion = Freizeit.objects.get(pk=r.json()["id"])
        self.assertEqual(self.on_list(excursion), {self.anna.pk, self.ben.pk})

    def test_create_excursion_without_participants_adds_none(self):
        user = self.leader_with("members.add_global_freizeit")
        r = self.create_excursion(user, [])
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(self.on_list(Freizeit.objects.get(pk=r.json()["id"])), set())

    def test_create_excursion_with_a_member_outside_the_scope_creates_nothing(self):
        user = self.leader_with("members.add_global_freizeit")
        before = Freizeit.objects.count()
        r = self.create_excursion(user, [self.anna, self.zoe])
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn(str(self.zoe.pk), r.json()["errors"]["participant_ids"][0])
        self.assertEqual(Freizeit.objects.count(), before)

    def test_create_excursion_with_participants_needs_the_create_permission(self):
        r = self.create_excursion(self.plain_user, [self.plain])
        self.assertEqual(r.status_code, 403, r.content)
