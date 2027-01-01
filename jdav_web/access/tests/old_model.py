from contrib.testing import grant_permissions
from django.contrib.auth.models import User
from django.test import TestCase
from finance.models import Statement
from members.models import Group
from members.models import Member
from members.models import PermissionGroup
from members.models import PermissionMember

from .. import legacy
from .fixtures import AccessFixture
from .fixtures import make_user


class LegacyTestCase(AccessFixture, TestCase):
    def granted(self, *codenames, user=None):
        return grant_permissions(user or self.user, *codenames)

    def test_kompass_use_is_staff(self):
        self.assertTrue(legacy.check(self.user, "kompass.use"))
        superuser = make_user("root", is_superuser=True, is_staff=False)
        self.assertFalse(legacy.check(superuser, "kompass.use"))
        self.assertTrue(legacy.check(superuser, "members.view", self.member_b))
        self.user.is_active = False
        self.assertFalse(legacy.check(self.user, "kompass.use"))

    def test_without_object_every_merged_codename(self):
        user = self.granted("logindata.view_authgroup", "members.view_permissionmember")
        self.assertFalse(legacy.check(user, "roles.view"))
        user = self.granted("members.view_permissiongroup")
        self.assertTrue(legacy.check(user, "roles.view"))
        self.assertFalse(legacy.check(user, "roles.manage"))

    def test_finance_roles_and_categories_are_their_own_capabilities(self):
        # Only the finance role assignment codenames: finance_roles.manage,
        # not a partial roles.view/roles.manage.
        codenames = [f"finance.{a}_roleassignment" for a in ("view", "add", "change", "delete")]
        user = self.granted(*codenames)
        self.assertTrue(legacy.check(user, "finance_roles.manage"))
        self.assertFalse(legacy.check(user, "roles.view"))
        # Only the view codename of a category list: its view, not its manage.
        user = self.granted("members.view_trainingcategory", user=make_user("picker"))
        self.assertTrue(legacy.check(user, "training_categories.view"))
        self.assertFalse(legacy.check(user, "training_categories.manage"))
        self.assertFalse(legacy.check(user, "activity_categories.view"))

    def test_without_object_is_scope_all(self):
        # Leading an excursion is no global right.
        self.assertFalse(legacy.check(self.user, "excursions.edit"))
        self.assertTrue(legacy.check(self.user, "excursions.edit", self.excursion_group))
        self.assertFalse(legacy.check(self.user, "statements.move_excursion"))
        user = self.granted("members.change_global_freizeit")
        self.assertTrue(legacy.check(user, "excursions.edit"))

    def test_scope_less_capability_ignores_the_object(self):
        user = self.granted("finance.process_statementsubmitted")
        self.assertTrue(legacy.check(user, "statements.process", self.statement_other))
        self.assertFalse(legacy.check(user, "statements.manage_paid", self.statement_other))

    def test_member_rules(self):
        self.assertTrue(legacy.check(self.user, "members.view", self.leader))
        self.assertFalse(legacy.check(self.user, "members.view", self.member_a))
        acl = PermissionMember.objects.create(member=self.leader)
        acl.view_members.add(self.member_a)
        group_acl = PermissionGroup.objects.create(group=self.group_c)
        group_acl.change_groups.add(self.group_b)
        user = User.objects.get(pk=self.user.pk)
        self.assertTrue(legacy.check(user, "members.view", self.member_a))
        self.assertTrue(legacy.check(user, "registrations.manage", self.registration_b))
        self.assertFalse(legacy.check(user, "registrations.manage", self.registration_a))
        self.assertFalse(legacy.check(user, "members.manage_logins", self.member_a))
        user = self.granted("members.may_invite_as_user", "members.may_set_auth_user")
        self.assertTrue(legacy.check(user, "members.manage_logins", self.member_a))
        self.assertFalse(legacy.check(user, "members.manage_logins", self.member_b))

    def test_trainings_ask_the_member(self):
        self.assertTrue(legacy.check(self.user, "trainings.delete", self.training_own))
        self.assertFalse(legacy.check(self.user, "trainings.delete", self.training_other))

    def test_statement_edit_is_drafts_only(self):
        self.assertTrue(legacy.check(self.user, "statements.edit", self.statement_own))
        self.assertTrue(legacy.check(self.user, "statements.edit", self.statement_led))
        self.assertFalse(legacy.check(self.user, "statements.edit", self.statement_other))
        user = self.granted("finance.change_global_statement")
        self.assertTrue(legacy.check(user, "statements.edit", self.statement_other))
        self.statement_other.status = Statement.SUBMITTED
        self.assertFalse(legacy.check(user, "statements.edit", self.statement_other))
        self.assertTrue(legacy.check(user, "statements.edit_submitted"))

    def test_creating_statements(self):
        free = Statement(created_by=self.leader)
        led = Statement(created_by=self.leader, excursion=self.excursion_led)
        other = Statement(created_by=self.leader, excursion=self.excursion_other)
        self.assertFalse(legacy.check(self.user, "statements.create", free))
        user = self.granted("finance.add_global_statement")
        self.assertTrue(legacy.check(user, "statements.create"))
        self.assertTrue(legacy.check(user, "statements.create", free))
        self.assertTrue(legacy.check(user, "statements.create", led))
        self.assertFalse(legacy.check(user, "statements.create", other))

    def test_lists_scoped_by_hand(self):
        self.assertTrue(legacy.check(self.user, "groups.list", self.group_a))
        self.assertFalse(legacy.check(self.user, "groups.list", self.group_b))
        self.assertFalse(legacy.check(self.user, "groups.view", self.group_a))
        self.assertEqual(
            set(legacy.queryset(self.user, "registrations.list", Member._base_manager.all())),
            {self.registration_a, self.member_a, self.member_ab},
        )
        user = self.granted("members.view_group")
        self.assertTrue(legacy.check(user, "groups.list", self.group_b))
        nobody = make_user("niemand")
        self.assertFalse(legacy.queryset(nobody, "groups.list", Group.objects.all()).exists())

    def test_lists_through_scope_queryset(self):
        self.assertEqual(
            set(legacy.queryset(self.user, "statements.list", Statement.objects.all())),
            {self.statement_own},
        )
        self.assertTrue(legacy.check(self.user, "messages.list", self.message_own))
        self.assertFalse(legacy.check(self.user, "messages.list", self.message_other))
        user = self.granted("members.list_global_member")
        self.assertTrue(legacy.check(user, "members.list", self.member_b))

    def test_lists_of_an_account_without_a_member(self):
        user = make_user("ohne")
        statements = Statement.objects.all()
        self.assertFalse(legacy.queryset(user, "statements.list", statements).exists())
        user = grant_permissions(user, "finance.list_global_statement")
        listed = legacy.queryset(user, "statements.list", statements)
        self.assertEqual({s._viewable for s in listed}, {False})

    def test_queryset_of_object_rules(self):
        self.assertEqual(
            list(legacy.queryset(self.user, "members.view", Member.objects.all())), [self.leader]
        )

    def test_unknown_capability(self):
        with self.assertRaises(KeyError):
            legacy.check(self.user, "members.fly")
