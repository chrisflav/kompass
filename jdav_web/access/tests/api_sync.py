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
