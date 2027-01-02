"""The imported roles follow changes made through the account and group API.

The API loads and saves accounts and permission groups as their proxies
(``LoginDatum``, ``logindata.AuthGroup``), and Django sends the model signals
with the proxy as sender: the sync must see those saves and deletions too.
"""

from contrib.testing import ApiTestMixin
from django.contrib.auth.models import Group as AuthGroup
from django.contrib.auth.models import User
from django.test import TestCase

from .. import importer
from ..models import BASE_ROLE
from ..models import Role
from .fixtures import make_role
from .fixtures import make_user
from .ludwigsburg import permission
from .merges import CASES


class AccountApiSyncTestCase(ApiTestMixin, TestCase):
    part, codenames = CASES["ledgers.manage"]

    def setUp(self):
        self.admin = User.objects.create_superuser("admin", password="secret")
        self.write = AuthGroup.objects.create(name="Kasse schreiben")
        self.write.permissions.add(*(permission(c) for c in self.codenames if c != self.part))
        self.read = AuthGroup.objects.create(name="Kasse lesen")
        self.read.permissions.add(permission(self.part))
        self.user = make_user("kasse")
        self.user.groups.add(self.write, self.read)

    def combined_roles(self):
        return Role.objects.filter(origin=f"auth.user:{self.user.pk}:combined")

    def group_role(self, group):
        return Role.objects.get(origin=f"auth.group:{group.pk}")

    def call(self, method, path, payload=None):
        kwargs = {"content_type": "application/json", "data": payload} if payload else {}
        return getattr(self.client, method)(path, **kwargs, **self.auth(self.admin))

    def test_renaming_an_account_renames_its_combined_role(self):
        self.assertIn("kasse", self.combined_roles().get().name)
        r = self.call("patch", f"/api/logindata/users/{self.user.pk}", {"username": "kassenwart"})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIn("kassenwart", self.combined_roles().get().name)

    def test_deleting_an_account_removes_its_combined_role(self):
        self.assertTrue(self.combined_roles().exists())
        r = self.call("delete", f"/api/logindata/users/{self.user.pk}")
        self.assertEqual(r.status_code, 204, r.content)
        self.assertFalse(self.combined_roles().exists())

    def test_renaming_a_permission_group_renames_its_role(self):
        r = self.call(
            "patch", f"/api/logindata/permission-groups/{self.read.pk}", {"name": "Kasse sehen"}
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.group_role(self.read).name, "Kasse sehen")

    def test_deleting_a_permission_group_removes_its_role(self):
        origin = f"auth.group:{self.read.pk}"
        self.assertTrue(Role.objects.filter(origin=origin).exists())
        r = self.call("delete", f"/api/logindata/permission-groups/{self.read.pk}")
        self.assertEqual(r.status_code, 204, r.content)
        self.assertFalse(Role.objects.filter(origin=origin).exists())
        self.assertFalse(self.combined_roles().exists())

    def test_a_taken_name_and_its_fallback_do_not_stop_the_import(self):
        """Roles made before the editor kept the fallback names could hold
        "X (Import)" as well as "X": the import then takes the next free one."""
        make_role(name="Vorstand")
        make_role(name="Vorstand (Import)")
        r = self.call("post", "/api/logindata/permission-groups", {"name": "Vorstand"})
        self.assertEqual(r.status_code, 201, r.content)
        group = AuthGroup.objects.get(name="Vorstand")
        self.assertEqual(self.group_role(group).name, "Vorstand (Import 2)")
        # A later run, and one after freeing the name, go through.
        importer.run(strict=False)
        Role.objects.filter(name="Vorstand", origin="").delete()
        importer.run(strict=False)
        self.assertEqual(self.group_role(group).name, "Vorstand")

    def test_the_fallback_name_of_one_imported_role_may_be_anothers_own(self):
        """A role made here holds the name of one permission group, and
        another permission group is named like the first one's fallback."""
        r = self.call(
            "patch",
            f"/api/logindata/permission-groups/{self.write.pk}",
            {"name": "Kasse lesen (Import)"},
        )
        self.assertEqual(r.status_code, 200, r.content)
        Role.objects.filter(pk=self.group_role(self.read).pk).update(name="~frei")
        make_role(name="Kasse lesen")
        importer.run(strict=False)
        self.assertEqual(self.group_role(self.write).name, "Kasse lesen (Import)")
        self.assertEqual(self.group_role(self.read).name, "Kasse lesen (Import 2)")

    def test_names_the_database_holds_equal_do_not_stop_the_import(self):
        """MariaDB compares names regardless of case, accents and trailing
        spaces: a role made here under such a name takes the name from the
        permission group's role as much as the same name does. Skipped where
        the database tells them apart (SQLite)."""
        for taken in ("vorstand", "Vörstand", "Vorstand "):
            with self.subTest(taken=taken):
                manual = make_role(name=taken)
                if not Role.objects.filter(name="Vorstand").exists():  # pragma: no cover
                    self.skipTest("this database tells these names apart")
                r = self.call("post", "/api/logindata/permission-groups", {"name": "Vorstand"})
                self.assertEqual(r.status_code, 201, r.content)
                group = AuthGroup.objects.get(name="Vorstand")
                self.assertEqual(self.group_role(group).name, "Vorstand (Import)")
                importer.run(strict=False)
                self.assertEqual(self.group_role(group).name, "Vorstand (Import)")
                manual.delete()
                importer.run(strict=False)
                self.assertEqual(self.group_role(group).name, "Vorstand")
                r = self.call("delete", f"/api/logindata/permission-groups/{group.pk}")
                self.assertEqual(r.status_code, 204, r.content)

    def test_a_role_holding_a_name_keeps_it_against_a_newcomer(self):
        base = Role.objects.get(origin=BASE_ROLE)
        r = self.call("post", "/api/logindata/permission-groups", {"name": base.name})
        self.assertEqual(r.status_code, 201, r.content)
        group = AuthGroup.objects.get(name=base.name)
        self.assertEqual(self.group_role(group).name, f"{base.name} (Import)")
        self.assertEqual(Role.objects.get(origin=BASE_ROLE).name, base.name)

    def test_a_role_holding_its_fallback_name_keeps_it_against_a_newcomer(self):
        """A role made here holds a permission group's name, so its role is
        "X (Import)"; a new permission group named "X (Import)" falls back
        itself rather than renaming that role."""
        make_role(name="Vorstand")
        r = self.call("post", "/api/logindata/permission-groups", {"name": "Vorstand"})
        self.assertEqual(r.status_code, 201, r.content)
        first = AuthGroup.objects.get(name="Vorstand")
        self.assertEqual(self.group_role(first).name, "Vorstand (Import)")
        r = self.call("post", "/api/logindata/permission-groups", {"name": "Vorstand (Import)"})
        self.assertEqual(r.status_code, 201, r.content)
        second = AuthGroup.objects.get(name="Vorstand (Import)")
        for _run in range(2):
            self.assertEqual(self.group_role(first).name, "Vorstand (Import)")
            self.assertEqual(self.group_role(second).name, "Vorstand (Import) (Import)")
            importer.run(strict=False)
        # Once its own name is free, it takes that back.
        Role.objects.filter(name="Vorstand", origin="").delete()
        importer.run(strict=False)
        self.assertEqual(self.group_role(first).name, "Vorstand")
        self.assertEqual(self.group_role(second).name, "Vorstand (Import)")

    def test_two_permission_groups_may_swap_names(self):
        """Neither role holds its name then: the first saved moves the other
        out of the way until its turn."""
        AuthGroup.objects.filter(pk=self.read.pk).update(name="~")
        AuthGroup.objects.filter(pk=self.write.pk).update(name="Kasse lesen")
        AuthGroup.objects.filter(pk=self.read.pk).update(name="Kasse schreiben")
        importer.run(strict=False)
        self.assertEqual(self.group_role(self.read).name, "Kasse schreiben")
        self.assertEqual(self.group_role(self.write).name, "Kasse lesen")

    def test_names_longer_than_a_role_name_are_cut_to_fit(self):
        """Permission group names and usernames take 150 characters, role
        names 100: a name too long is cut, and two cut to the same name are
        told apart as any two names that clash."""
        limit = Role._meta.get_field("name").max_length
        names = ("A" * 150, "A" * 149 + "B")
        for name in names:
            r = self.call("post", "/api/logindata/permission-groups", {"name": name})
            self.assertEqual(r.status_code, 201, r.content)
        first, second = (self.group_role(AuthGroup.objects.get(name=name)).name for name in names)
        self.assertEqual(first, "A" * (limit - 1) + "…")
        self.assertEqual(second, "A" * (limit - len(" (Import)") - 1) + "… (Import)")
        r = self.call("patch", f"/api/logindata/users/{self.user.pk}", {"username": "k" * 150})
        self.assertEqual(r.status_code, 200, r.content)
        combined = self.combined_roles().get().name
        self.assertEqual(len(combined), limit)
        self.assertTrue(combined.endswith("k…"), combined)
        importer.run(strict=False)
        self.assertEqual(self.combined_roles().get().name, combined)

    def test_names_of_the_import_the_database_holds_equal_are_told_apart(self):
        """A permission group named like the base role but for case: the
        database holds the two names equal, so the newcomer falls back and
        the base role keeps its name."""
        base = Role.objects.get(origin=BASE_ROLE)
        r = self.call("post", "/api/logindata/permission-groups", {"name": base.name.lower()})
        self.assertEqual(r.status_code, 201, r.content)
        group = AuthGroup.objects.get(name=base.name.lower())
        if not AuthGroup.objects.filter(pk=group.pk, name=base.name).exists():  # pragma: no cover
            self.skipTest("this database compares names by case")
        self.assertEqual(self.group_role(group).name, f"{base.name.lower()} (Import)")
        self.assertEqual(Role.objects.get(origin=BASE_ROLE).name, base.name)
        importer.run(strict=False)
        self.assertEqual(self.group_role(group).name, f"{base.name.lower()} (Import)")
        self.assertEqual(Role.objects.get(origin=BASE_ROLE).name, base.name)
