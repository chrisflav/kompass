"""Joining a group hands out the rights of its access list.

``guards.check_rights_groups`` asks of who adds a member to such a group what
the access-list editor asks of who grants the rights (``members.api.acl``):
``roles.manage``, and every capability the list grants at a scope covering the
groups it names. Each path that adds a member to a group is checked here:
changing a member (oneself and another), changing a registration, creating a
member, and inviting or promoting a waiting-list entry.
"""

from functools import partial

from access.policy import grants_of
from contrib.testing import ApiTestMixin
from contrib.testing import grant_rights
from contrib.testing import make_member_user
from django.conf import settings
from django.test import TestCase
from django.utils import timezone
from members.models import DIVERSE
from members.models import Group
from members.models import InvitationToGroup
from members.models import Member
from members.models import MemberUnconfirmedProxy
from members.models import MemberWaitingList
from members.models import PermissionGroup

grant = partial(grant_rights, app_label="members")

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
        self.assertIn("members.delete", message)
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
        self.assertIn("members.edit", r.json()["errors"]["group_ids"][0])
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
