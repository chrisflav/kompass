"""The permission group every new account joins is guarded like the rights it hands out.

``initial_user_setup`` adds each account registered through the sign-up to the
group named ``SIGNUP_GROUP``. Renaming a group to that name gives its
permissions to everyone who registers from then on; renaming it away or
deleting it makes every registration fail. Each takes holding all the
permissions of the group concerned.
"""

from contrib.testing import ApiTestMixin
from contrib.testing import grant_rights
from django.contrib.auth.models import Permission
from django.contrib.auth.models import User
from django.test import TestCase
from logindata.models import AuthGroup
from logindata.models import SIGNUP_GROUP
from logindata.rights import SIGNUP_GROUP_DELETION
from logindata.rights import SIGNUP_GROUP_RENAME

#: A right the account manager below does not hold.
LEDGERS = [f"finance.{action}_ledger" for action in ("add", "change", "delete", "view")]


def permissions(codenames):
    return [
        Permission.objects.get(content_type__app_label=label, codename=codename)
        for label, codename in (c.split(".") for c in codenames)
    ]


class SignupGroupTestCase(ApiTestMixin, TestCase):
    def setUp(self):
        # Made by a migration, with the permissions of a fresh deployment.
        self.signup, _ = AuthGroup.objects.get_or_create(name=SIGNUP_GROUP)
        self.signup.permissions.add(*permissions(LEDGERS))
        self.other = AuthGroup.objects.create(name="Kasse")
        self.other.permissions.add(*permissions(LEDGERS))
        manager = User.objects.create_user("verwaltung", password="secret", is_staff=True)
        self.manager = grant_rights(manager, "logindata.change_authgroup")
        holder = User.objects.create_user("kassenwart", password="secret", is_staff=True)
        self.holder = grant_rights(holder, "logindata.change_authgroup", *LEDGERS)

    def rename(self, user, group, name):
        return self.client.patch(
            f"/api/logindata/permission-groups/{group.pk}",
            data={"name": name},
            content_type="application/json",
            **self.auth(user),
        )

    def delete(self, user, group):
        return self.client.delete(
            f"/api/logindata/permission-groups/{group.pk}", **self.auth(user)
        )

    def names(self):
        return set(AuthGroup.objects.values_list("name", flat=True))

    def message(self, template):
        return str(template) % {"name": SIGNUP_GROUP, "permissions": ", ".join(sorted(LEDGERS))}

    def free_the_name(self):
        self.signup.name = "Früher Standard"
        self.signup.save()

    def test_renaming_to_the_signup_group_needs_its_permissions(self):
        self.free_the_name()
        r = self.rename(self.manager, self.other, SIGNUP_GROUP)
        self.assertEqual(r.status_code, 403, r.content)
        self.assertEqual(r.json()["detail"], self.message(SIGNUP_GROUP_RENAME))
        self.other.refresh_from_db()
        self.assertEqual(self.other.name, "Kasse")

        r = self.rename(self.holder, self.other, SIGNUP_GROUP)
        self.assertEqual(r.status_code, 200, r.content)
        self.other.refresh_from_db()
        self.assertEqual(self.other.name, SIGNUP_GROUP)

    def test_renaming_the_signup_group_away_needs_its_permissions(self):
        r = self.rename(self.manager, self.signup, "Basis")
        self.assertEqual(r.status_code, 403, r.content)
        self.assertEqual(r.json()["detail"], self.message(SIGNUP_GROUP_RENAME))
        self.assertIn(SIGNUP_GROUP, self.names())

        r = self.rename(self.holder, self.signup, "Basis")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertNotIn(SIGNUP_GROUP, self.names())

    def test_other_renames_are_not_concerned(self):
        r = self.rename(self.manager, self.other, "Kasse alt")
        self.assertEqual(r.status_code, 200, r.content)
        # Keeping the name, as the editor sends it back with every change.
        r = self.rename(self.manager, self.signup, SIGNUP_GROUP)
        self.assertEqual(r.status_code, 200, r.content)

    def test_a_group_without_rights_the_caller_lacks_may_become_the_signup_group(self):
        self.free_the_name()
        self.other.permissions.clear()
        r = self.rename(self.manager, self.other, SIGNUP_GROUP)
        self.assertEqual(r.status_code, 200, r.content)

    def test_deleting_the_signup_group_needs_its_permissions(self):
        r = self.delete(self.manager, self.signup)
        self.assertEqual(r.status_code, 403, r.content)
        self.assertEqual(r.json()["detail"], self.message(SIGNUP_GROUP_DELETION))
        self.assertIn(SIGNUP_GROUP, self.names())

        r = self.delete(self.holder, self.signup)
        self.assertEqual(r.status_code, 204, r.content)
        self.assertNotIn(SIGNUP_GROUP, self.names())

    def test_deleting_another_group_is_not_concerned(self):
        r = self.delete(self.manager, self.other)
        self.assertEqual(r.status_code, 204, r.content)
