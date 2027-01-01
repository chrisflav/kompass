"""``GET /members/me`` says what the caller holds: ``grants``."""

from contrib.testing import ApiTestMixin
from django.contrib.auth.models import User
from django.test import TestCase

from .. import capabilities
from .fixtures import AccessFixture
from .fixtures import assign
from .fixtures import make_role
from .fixtures import make_user


class MeGrantsTestCase(AccessFixture, ApiTestMixin, TestCase):
    def me(self, user):
        response = self.client.get("/api/members/me", **self.auth(user))
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def test_grants_list_each_capability_with_its_scopes(self):
        role = make_role(
            "kompass.use",
            "members.view@led_groups",
            ("members.view@groups", [self.group_b, self.group_a]),
            "statements.edit@own",
            "ledgers.manage",
        )
        assign(role, user=self.user)
        body = self.me(self.user)
        self.assertEqual(
            body["grants"],
            {
                "kompass.use": [{"scope": "all", "groups": []}],
                "ledgers.manage": [{"scope": "all", "groups": []}],
                # ``view`` implies ``list``
                "members.list": [
                    {"scope": "groups", "groups": sorted([self.group_a.pk, self.group_b.pk])},
                    {"scope": "led_groups", "groups": []},
                ],
                "members.view": [
                    {"scope": "groups", "groups": sorted([self.group_a.pk, self.group_b.pk])},
                    {"scope": "led_groups", "groups": []},
                ],
                "statements.edit": [{"scope": "own", "groups": []}],
            },
        )
        # Who leads what stays with the server: the scopes are answered there.
        self.assertNotIn("leads", body)
        # Kept until the client no longer reads them.
        self.assertIn("capabilities", body)
        self.assertIn("permissions", body)

    def test_grants_through_a_member_group_count(self):
        assign(make_role("kompass.use"), user=self.user)
        assign(make_role("events.manage"), group=self.group_c)
        self.assertIn("events.manage", self.me(self.user)["grants"])

    def test_an_account_without_a_member_holds_its_own_grants(self):
        user = make_user("admin")
        assign(make_role("kompass.use", "accounts.view"), user=user)
        body = self.me(user)
        self.assertEqual(set(body["grants"]), {"kompass.use", "accounts.view"})

    def test_a_superuser_holds_everything_but_kompass_use_at_all(self):
        user = User.objects.create_superuser("root", password="secret")
        assign(make_role("kompass.use"), user=user)
        grants = self.me(user)["grants"]
        self.assertEqual(set(grants), set(capabilities.REGISTRY))
        self.assertTrue(
            all(scopes == [{"scope": "all", "groups": []}] for scopes in grants.values())
        )
