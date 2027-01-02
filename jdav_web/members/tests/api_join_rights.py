"""Joining a group hands out the rights of its access list.

``guards.check_rights_groups`` asks of who adds a member to such a group what
the access-list editor asks of who grants the rights (``members.api.acl``):
``roles.manage``, and every capability the list grants at a scope covering the
groups it names. Each path that adds a member to a group is checked here:
changing a member (oneself and another), changing a registration, creating a
member, and inviting or promoting a waiting-list entry. A role assigned to
the group in the role editor counts the same as its access list
(:class:`RoleAssignedGroupTestCase`).
"""

import datetime
from functools import partial

from access import capabilities
from access.models import RoleAssignment
from access.policy import grants_of
from access.tests.fixtures import assign
from access.tests.fixtures import make_role
from contrib.testing import ApiTestMixin
from contrib.testing import grant_rights
from contrib.testing import make_member_user
from django.conf import settings
from django.test import TestCase
from django.utils import timezone
from django.utils import translation
from members.models import DIVERSE
from members.models import Group
from members.models import InvitationToGroup
from members.models import Member
from members.models import MemberUnconfirmedProxy
from members.models import MemberWaitingList
from members.models import PermissionGroup

grant = partial(grant_rights, app_label="members")


def label(name):
    """The capability's label as the refusal names it (in German)."""
    with translation.override("de"):
        return str(capabilities.get(name).label)


#: What every caller here holds: editing members, their groups and the
#: access lists, and every right on registrations. Not ``members.delete``,
#: which the access list of ``holder`` grants on ``target``.
BASE = (
    "change_permissiongroup",
    "change_global_member",
    "add_global_member",
    "may_change_member_group",
    "may_manage_all_registrations",
    "change_global_memberwaitinglist",
    "delete_global_memberwaitinglist",
)


class JoinGroupRightsTestCase(ApiTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.target = Group.objects.create(name="Zielgruppe")
        cls.holder = Group.objects.create(name="Rechtegruppe")
        PermissionGroup.objects.create(group=cls.holder).delete_groups.add(cls.target)
        _user, cls.victim = make_member_user("victim")
        cls.victim.group.add(cls.target)
        caller, cls.caller_member = make_member_user("caller")
        cls.caller = grant(caller, *BASE)
        covered, cls.covered_member = make_member_user("covered")
        cls.covered = grant(covered, *BASE, "delete_global_member")
        _other, cls.other = make_member_user("other")

    def request(self, method, path, user, payload):
        return getattr(self.client, method)(
            path, data=payload, content_type="application/json", **self.auth(user)
        )

    def assertRefused(self, r, field):
        self.assertEqual(r.status_code, 422, r.content)
        message = r.json()["errors"][field][0]
        self.assertIn(label("members.delete"), message)
        self.assertIn(self.target.name, message)

    def registration(self):
        return Member.objects.create(
            prename="Neu",
            lastname="Reg",
            birth_date=timezone.now().date(),
            email=settings.TEST_MAIL,
            gender=DIVERSE,
            confirmed=False,
            confirmed_mail=True,
        )

    def waiter(self):
        return MemberWaitingList.objects.create(
            prename="Warte",
            lastname="Person",
            gender=DIVERSE,
            email=settings.TEST_MAIL,
            birth_date=timezone.now().date(),
        )

    def test_joining_oneself(self):
        path = "/api/members/{}".format(self.caller_member.pk)
        r = self.request("patch", path, self.caller, {"group_ids": [self.holder.pk]})
        self.assertRefused(r, "group_ids")
        self.assertFalse(self.caller_member.group.exists())
        self.assertFalse(grants_of(self.caller).can("members.delete", self.victim))
        path = "/api/members/{}".format(self.covered_member.pk)
        r = self.request("patch", path, self.covered, {"group_ids": [self.holder.pk]})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(list(self.covered_member.group.all()), [self.holder])

    def test_joining_oneself_with_only_the_own_record(self):
        """An account editing nothing but its own record cannot gain
        ``members.edit`` on others by joining a group that grants it."""
        PermissionGroup.objects.get(group=self.holder).change_groups.add(self.target)
        user, member = make_member_user("selfedit")
        user = grant(user, "change_permissiongroup", "may_change_member_group")
        path = "/api/members/{}".format(member.pk)
        r = self.request("patch", path, user, {"group_ids": [self.holder.pk]})
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn(label("members.edit"), r.json()["errors"]["group_ids"][0])
        self.assertFalse(member.group.exists())
        self.assertFalse(grants_of(user).can("members.edit", self.victim))

    def test_adding_another_member(self):
        path = "/api/members/{}".format(self.other.pk)
        r = self.request("patch", path, self.caller, {"group_ids": [self.holder.pk]})
        self.assertRefused(r, "group_ids")
        self.assertFalse(self.other.group.exists())
        r = self.request("patch", path, self.covered, {"group_ids": [self.holder.pk]})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(list(self.other.group.all()), [self.holder])

    def test_staying_in_and_leaving_a_group_needs_nothing_more(self):
        self.other.group.add(self.holder)
        path = "/api/members/{}".format(self.other.pk)
        r = self.request(
            "patch", path, self.caller, {"group_ids": [self.holder.pk, self.target.pk]}
        )
        self.assertEqual(r.status_code, 200, r.content)
        r = self.request("patch", path, self.caller, {"group_ids": []})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(self.other.group.exists())

    def test_changing_a_registration(self):
        registration = self.registration()
        path = "/api/members/registrations/{}".format(registration.pk)
        r = self.request("patch", path, self.caller, {"group_ids": [self.holder.pk]})
        self.assertRefused(r, "group_ids")
        self.assertFalse(registration.group.exists())
        r = self.request("patch", path, self.covered, {"group_ids": [self.holder.pk]})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(list(registration.group.all()), [self.holder])

    def test_creating_a_member(self):
        payload = {
            "prename": "Neue",
            "lastname": "Person",
            "gender": DIVERSE,
            "group_ids": [self.holder.pk],
        }
        r = self.request("post", "/api/members/", self.caller, payload)
        self.assertRefused(r, "group_ids")
        self.assertFalse(Member.objects.filter(prename="Neue").exists())
        r = self.request("post", "/api/members/", self.covered, payload)
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(list(Member.objects.get(pk=r.json()["id"]).group.all()), [self.holder])

    def test_inviting_a_waiter(self):
        waiter = self.waiter()
        path = "/api/members/waiters/{}/invite".format(waiter.pk)
        payload = {"group_id": self.holder.pk, "confirm_without_contact_email": True}
        r = self.request("post", path, self.caller, payload)
        self.assertRefused(r, "group_id")
        self.assertFalse(InvitationToGroup.objects.filter(waiter=waiter).exists())
        r = self.request("post", path, self.covered, payload)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(InvitationToGroup.objects.filter(waiter=waiter, group=self.holder).exists())

    def test_promoting_a_waiter(self):
        waiter = self.waiter()
        path = "/api/members/waiters/{}/promote".format(waiter.pk)
        r = self.request("post", path, self.caller, {"group_id": self.holder.pk})
        self.assertRefused(r, "group_id")
        self.assertTrue(MemberWaitingList.objects.filter(pk=waiter.pk).exists())
        r = self.request("post", path, self.covered, {"group_id": self.holder.pk})
        self.assertEqual(r.status_code, 201, r.content)
        registration = MemberUnconfirmedProxy.objects.get(pk=r.json()["id"])
        self.assertEqual(list(registration.group.all()), [self.holder])


class RoleAssignedGroupTestCase(ApiTestMixin, TestCase):
    """A role assigned to a member group in the role editor: whoever joins
    the group holds it, so adding a member takes covering its grants."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.group = Group.objects.create(name="Jugendleitung")
        cls.role = make_role("accounts.manage", name="Kontenverwaltung")
        cls.assignment = assign(cls.role, group=cls.group)
        _user, cls.puppet = make_member_user("puppet")
        # Edits members and their groups, but assigns no roles.
        cls.clerk = grant(make_member_user("clerk")[0], *BASE[1:])
        cls.manager = grant(make_member_user("manager")[0], *BASE)
        admin = make_member_user("admin")[0]
        assign(make_role("accounts.manage", name="Konten"), user=admin)
        cls.admin = grant(admin, *BASE)

    def patch(self, user):
        return self.client.patch(
            "/api/members/{}".format(self.puppet.pk),
            data={"group_ids": [self.group.pk]},
            content_type="application/json",
            **self.auth(user),
        )

    def test_who_assigns_no_roles_may_not_add_members(self):
        r = self.patch(self.clerk)
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn(str(self.group.pk), r.json()["errors"]["group_ids"][0])
        self.assertFalse(self.puppet.group.exists())
        self.assertFalse(grants_of(self.puppet.user).can("accounts.manage"))

    def test_who_assigns_roles_must_cover_the_role(self):
        r = self.patch(self.manager)
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn(label("accounts.manage"), r.json()["errors"]["group_ids"][0])
        self.assertFalse(self.puppet.group.exists())
        r = self.patch(self.admin)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(list(self.puppet.group.all()), [self.group])

    def test_a_role_assigned_from_a_later_day_counts_and_an_ended_one_does_not(self):
        day = datetime.timedelta(days=1)
        today = timezone.localdate()
        RoleAssignment.objects.filter(pk=self.assignment.pk).update(valid_from=today + day)
        self.assertEqual(self.patch(self.clerk).status_code, 422)
        RoleAssignment.objects.filter(pk=self.assignment.pk).update(
            valid_from=today - 2 * day, valid_to=today - day
        )
        r = self.patch(self.clerk)
        self.assertEqual(r.status_code, 200, r.content)

    def test_the_role_may_not_outlast_the_callers_own_cover(self):
        """Joining the group holds its roles for as long as the group does:
        a caller holding their rights until a day may add members only to
        groups holding the roles no longer."""
        day = datetime.timedelta(days=1)
        today = timezone.localdate()
        limited = make_member_user("befristet")[0]
        assign(
            make_role("accounts.manage", name="Konten befristet"),
            user=limited,
            valid_to=today + day,
        )
        limited = grant(limited, *BASE)
        until = (today + day).strftime("%d.%m.%Y")
        for end, shown in (
            (None, "ohne Ende"),
            (today + 2 * day, (today + 2 * day).strftime("%d.%m.%Y")),
        ):
            RoleAssignment.objects.filter(pk=self.assignment.pk).update(valid_to=end)
            with translation.override("de"):
                r = self.patch(limited)
            self.assertEqual(r.status_code, 422, r.content)
            message = r.json()["errors"]["group_ids"][0]
            for part in ("Jugendleitung", "Kontenverwaltung", shown, until):
                self.assertIn(part, message)
            self.assertFalse(self.puppet.group.exists())
        RoleAssignment.objects.filter(pk=self.assignment.pk).update(valid_to=today + day)
        r = self.patch(limited)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(list(self.puppet.group.all()), [self.group])

    def test_a_role_without_grants_needs_nothing_more(self):
        assign(make_role(name="Leer"), group=self.group)
        self.role.grants.all().delete()
        r = self.patch(self.clerk)
        self.assertEqual(r.status_code, 200, r.content)

    def test_creating_a_member_in_the_group(self):
        payload = {
            "prename": "Neue",
            "lastname": "Person",
            "gender": DIVERSE,
            "group_ids": [self.group.pk],
        }
        r = self.client.post(
            "/api/members/", data=payload, content_type="application/json", **self.auth(self.clerk)
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.assertFalse(Member.objects.filter(prename="Neue").exists())
