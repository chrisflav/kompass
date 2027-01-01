"""A capability that merges several codenames is granted only where all are held."""

from unittest import mock

from contrib.testing import grant_permissions
from django.contrib.auth.models import Group as AuthGroup
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from members.models import Group
from members.models import PermissionGroup

from .. import importer
from ..mapping import merges
from ..models import Role
from ..policy import Grants
from .fixtures import make_user
from .ludwigsburg import permission

#: Merged capabilities, with a codename that alone used to grant the whole of
#: it, and every codename behind it.
CASES = {
    # Access lists over other members.
    "roles.manage": (
        "logindata.change_authgroup",
        [
            f"{app}.{action}_{model}"
            for app, model in (
                ("members", "permissionmember"),
                ("members", "permissiongroup"),
                ("logindata", "authgroup"),
            )
            for action in ("add", "change", "delete")
        ],
    ),
    # Setting passwords on and deleting other accounts.
    "accounts.manage": (
        "logindata.add_logindatum",
        [f"logindata.{action}_logindatum" for action in ("add", "change", "delete")],
    ),
    # Deleting ledgers.
    "ledgers.manage": (
        "finance.view_ledger",
        [f"finance.{action}_ledger" for action in ("add", "change", "delete", "view")],
    ),
    # Who holds the finance roles.
    "finance_roles.manage": (
        "finance.view_roleassignment",
        [f"finance.{action}_roleassignment" for action in ("add", "change", "delete", "view")],
    ),
}


class MergedCapabilityTestCase(TestCase):
    def test_the_cases_are_the_merges(self):
        for name, (_part, codenames) in CASES.items():
            self.assertEqual(merges()[name], sorted(codenames), name)

    def test_translate_needs_every_codename(self):
        for name, (part, codenames) in CASES.items():
            with self.subTest(name):
                granted = {grant.capability for grant in importer.translate({part})}
                self.assertNotIn(name, granted)
                for missing in codenames:
                    rest = set(codenames) - {missing}
                    granted = {grant.capability for grant in importer.translate(rest)}
                    self.assertNotIn(name, granted, missing)
                granted = {grant.capability for grant in importer.translate(codenames)}
                self.assertIn(name, granted)

    def test_every_merge_needs_every_codename(self):
        for name, codenames in merges().items():
            with self.subTest(name):
                granted = {g.capability for g in importer.translate(codenames[1:])}
                self.assertNotIn(name, granted)
                granted = {g.capability for g in importer.translate(codenames)}
                self.assertIn(name, granted)

    def test_the_import_reports_a_part_as_lost_and_refuses(self):
        for name, (part, codenames) in CASES.items():
            with self.subTest(name):
                group = AuthGroup.objects.create(name=f"Teil {name}")
                group.permissions.add(permission(part))
                user = make_user(f"teil-{name}")
                user.groups.add(group)
                comparison = importer.run(dry_run=True)
                self.assertEqual(comparison.lost(), {user.pk: [part]})
                self.assertEqual(comparison.gained(), {})
                with self.assertRaises(importer.ImportRefused):
                    importer.run()
                # Granting the rest resolves it.
                group.permissions.add(*(permission(code) for code in codenames))
                comparison = importer.run()
                self.assertEqual(comparison.lost(), {})
                self.assertTrue(Grants.for_user(user).can_all(name))
                group.delete()

    def test_the_sync_grants_a_part_nothing(self):
        for name, (part, codenames) in CASES.items():
            with self.subTest(name):
                user = grant_permissions(make_user(f"sync-{name}"), part)
                self.assertFalse(Grants.for_user(user).can_all(name))
                user = grant_permissions(user, *codenames)
                self.assertTrue(Grants.for_user(user).can_all(name))
                # Taking one away takes the capability away again.
                user.user_permissions.remove(permission(codenames[0]))
                self.assertFalse(Grants.for_user(user).can_all(name))

    def test_the_sync_through_a_permission_group(self):
        part, codenames = CASES["ledgers.manage"]
        group = AuthGroup.objects.create(name="Kasse")
        user = make_user("kasse")
        user.groups.add(group)
        group.permissions.add(permission(part))
        self.assertFalse(Grants.for_user(user).can_all("ledgers.manage"))
        group.permissions.add(*(permission(code) for code in codenames))
        self.assertTrue(Grants.for_user(user).can_all("ledgers.manage"))


class CombinedAcrossSourcesTestCase(TestCase):
    """An account holds what all its permission groups and its own permissions
    hold together, as Django adds them up: a merge split across them grants
    the capability, through a role for the account."""

    part, codenames = CASES["ledgers.manage"]

    def setUp(self):
        self.write = AuthGroup.objects.create(name="Kasse schreiben")
        self.write.permissions.add(*(permission(c) for c in self.codenames if c != self.part))
        self.read = AuthGroup.objects.create(name="Kasse lesen")
        self.read.permissions.add(permission(self.part))
        self.user = make_user("kasse")

    def can(self):
        return Grants.for_user(self.user).can_all("ledgers.manage")

    def combined_roles(self):
        return Role.objects.filter(origin=f"auth.user:{self.user.pk}:combined")

    def assert_imported_combined(self):
        comparison = importer.run(dry_run=True)
        self.assertEqual(comparison.lost(), {})
        self.assertEqual(comparison.gained(), {})
        self.assertEqual(
            {g.capability for g in comparison.combined[self.user.pk]}, {"ledgers.manage"}
        )
        text = comparison.text()
        self.assertIn("== Combined across permission groups", text)
        self.assertIn(f"account {self.user.pk}: ledgers.manage", text)
        self.assertFalse(comparison.refused)
        importer.run()
        self.assertTrue(self.can())
        role = self.combined_roles().get()
        self.assertEqual(list(role.assignments.values_list("user", flat=True)), [self.user.pk])
        # The permission groups' own roles hold only what is complete inside them.
        for group in self.user.groups.all():
            role = Role.objects.get(origin=f"auth.group:{group.pk}")
            self.assertFalse(role.grants.filter(capability="ledgers.manage").exists())

    def test_the_import_adds_up_two_permission_groups(self):
        self.user.groups.add(self.write, self.read)
        self.assert_imported_combined()

    def test_the_import_adds_up_a_permission_group_and_own_permissions(self):
        self.read.delete()
        self.user.groups.add(self.write)
        self.user.user_permissions.add(permission(self.part))
        self.assert_imported_combined()

    def test_incomplete_across_all_sources_is_lost(self):
        self.user.groups.add(self.write)
        comparison = importer.run(dry_run=True)
        self.assertEqual(
            comparison.lost(), {self.user.pk: sorted(set(self.codenames) - {self.part})}
        )
        self.assertEqual(comparison.combined, {})
        with self.assertRaises(importer.ImportRefused):
            importer.run()

    def test_the_import_removes_the_combined_role_when_the_set_breaks(self):
        self.user.groups.add(self.write, self.read)
        importer.run()
        self.assertTrue(self.combined_roles().exists())
        self.read.permissions.remove(permission(self.part))
        with self.assertRaises(importer.ImportRefused):
            importer.run()
        importer.run(strict=False)
        self.assertFalse(self.combined_roles().exists())
        self.assertFalse(self.can())

    def test_the_sync_follows_memberships(self):
        self.user.groups.add(self.write)
        self.assertFalse(self.can())
        self.user.groups.add(self.read)
        self.assertTrue(self.can())
        self.user.groups.remove(self.read)
        self.assertFalse(self.can())
        self.assertFalse(self.combined_roles().exists())

    def test_the_sync_follows_own_permissions(self):
        self.user.groups.add(self.write)
        self.user.user_permissions.add(permission(self.part))
        self.assertTrue(self.can())
        self.user.user_permissions.remove(permission(self.part))
        self.assertFalse(self.can())

    def test_the_sync_follows_the_permission_groups(self):
        self.user.groups.add(self.write, self.read)
        self.assertTrue(self.can())
        self.read.permissions.remove(permission(self.part))
        self.assertFalse(self.can())
        self.assertFalse(self.combined_roles().exists())
        self.read.permissions.add(permission(self.part))
        self.assertTrue(self.can())
        self.read.delete()
        self.assertFalse(self.can())

    def test_the_sync_follows_a_username_change(self):
        self.user.groups.add(self.write, self.read)
        self.assertIn("kasse", self.combined_roles().get().name)
        self.user.username = "kassenwart"
        self.user.save()
        self.assertIn("kassenwart", self.combined_roles().get().name)

    def test_saves_that_keep_the_username_do_not_sync(self):
        self.user.groups.add(self.write, self.read)
        with mock.patch.object(importer, "run") as run:
            self.user.last_login = timezone.now()
            self.user.save(update_fields=["last_login"])
            self.user.first_name = "Kasse"
            self.user.save()
        run.assert_not_called()

    def test_deleting_the_account_removes_its_combined_role(self):
        self.user.groups.add(self.write, self.read)
        self.assertTrue(self.combined_roles().exists())
        with mock.patch.object(importer, "run", wraps=importer.run) as run:
            self.user.delete()
        run.assert_called_once_with(strict=False)
        self.assertFalse(self.combined_roles().exists())


class GroupRenameSyncTestCase(TestCase):
    def test_the_access_list_role_follows_a_group_rename(self):
        group = Group.objects.create(name="Gemsen")
        row = PermissionGroup.objects.create(group=group)
        row.list_groups.add(group)
        role = Role.objects.get(origin=f"members.permissiongroup:{row.pk}")
        self.assertIn("Gemsen", role.name)
        group.name = "Steinboecke"
        group.save()
        role.refresh_from_db()
        self.assertIn("Steinboecke", role.name)


class ImportLockTestCase(TestCase):
    def test_a_writing_run_locks_the_base_role_first(self):
        with CaptureQueriesContext(connection) as queries:
            importer.run()
        statements = [q["sql"] for q in queries.captured_queries]
        # The first query on the roles, before the snapshot reads the old tables.
        locking = next(sql for sql in statements if "access_role" in sql)
        self.assertLess(
            statements.index(locking),
            statements.index(next(sql for sql in statements if "auth_group" in sql)),
        )
        if connection.features.has_select_for_update:
            self.assertIn("FOR UPDATE", locking)

    def test_a_dry_run_writes_and_locks_nothing(self):
        with CaptureQueriesContext(connection) as queries:
            importer.run(dry_run=True)
        statements = [q["sql"] for q in queries.captured_queries]
        self.assertFalse([sql for sql in statements if "FOR UPDATE" in sql])
        self.assertFalse([sql for sql in statements if not sql.lstrip().startswith("SELECT")])
