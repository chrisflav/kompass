from io import StringIO
from unittest import mock

from django.conf import settings
from django.contrib.auth.models import User
from django.core.exceptions import SuspiciousOperation
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings
from django.test import TestCase
from logindata.models import OIDCAccount
from logindata.oidc import MyOIDCAB
from mailer.models import EmailAddress
from mozilla_django_oidc.auth import OIDCAuthenticationBackend

CLAIMS = {
    "sub": "sub-testuser",
    "email": "testuser@example.org",
    settings.OIDC_CLAIM_USERNAME: "testuser",
    "groups": [settings.OIDC_GROUP_STAFF, settings.OIDC_GROUP_SUPERUSER],
}
CLAIMS2 = {
    "sub": "sub-foo",
    "email": "foo@example.org",
    settings.OIDC_CLAIM_USERNAME: "foo",
}


class MyOIDCABTestCase(TestCase):
    """
    Test the OpenID Connect authentication backend.
    """

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(username=CLAIMS[settings.OIDC_CLAIM_USERNAME])
        OIDCAccount.objects.create(user=cls.user, sub=CLAIMS["sub"])
        cls.ab = MyOIDCAB()

    def login(self, claims):
        """Run the backend's user lookup as a login with these user info claims would."""
        with mock.patch.object(OIDCAuthenticationBackend, "get_userinfo", return_value=claims):
            return self.ab.get_or_create_user("access", "id", {"sub": claims["sub"]})

    def test_filter_users_by_claims(self):
        self.assertQuerySetEqual(self.ab.filter_users_by_claims(CLAIMS), [self.user])

    def test_filter_users_by_claims_ignores_username(self):
        claims = {**CLAIMS2, settings.OIDC_CLAIM_USERNAME: "testuser"}
        self.assertQuerySetEqual(self.ab.filter_users_by_claims(claims), [])

    def test_get_username(self):
        self.assertEqual(self.ab.get_username(CLAIMS), CLAIMS[settings.OIDC_CLAIM_USERNAME])
        # When the passed claims contain no username information, a hash is used as username.
        self.assertIsNotNone(self.ab.get_username({}))

    def test_create_user(self):
        user = self.ab.create_user(CLAIMS2)
        self.assertEqual(user.username, CLAIMS2[settings.OIDC_CLAIM_USERNAME])
        self.assertEqual(user.oidc_account.sub, CLAIMS2["sub"])

    def test_login_creates_and_then_finds_user_by_sub(self):
        user = self.login(CLAIMS2)
        self.assertEqual(user.oidc_account.sub, CLAIMS2["sub"])
        # the provider renamed the account: still the same user
        renamed = {**CLAIMS2, settings.OIDC_CLAIM_USERNAME: "bar"}
        self.assertEqual(self.login(renamed), user)
        self.assertFalse(User.objects.filter(username="bar").exists())

    def test_login_with_username_of_unlinked_user_is_refused(self):
        admin = User.objects.create_superuser(username="admin")
        claims = {**CLAIMS2, settings.OIDC_CLAIM_USERNAME: "admin"}
        with self.assertRaises(SuspiciousOperation):
            self.login(claims)
        self.assertFalse(OIDCAccount.objects.filter(sub=CLAIMS2["sub"]).exists())
        admin.refresh_from_db()
        self.assertTrue(admin.is_superuser)

    def test_login_with_username_of_other_linked_user_is_refused(self):
        claims = {**CLAIMS2, settings.OIDC_CLAIM_USERNAME: "testuser"}
        with self.assertRaises(SuspiciousOperation):
            self.login(claims)
        with override_settings(OIDC_LINK_EXISTING_BY_USERNAME=True):
            with self.assertRaises(SuspiciousOperation):
                self.login(claims)
        self.assertEqual(self.user.oidc_account.sub, CLAIMS["sub"])

    @override_settings(OIDC_LINK_EXISTING_BY_USERNAME=True)
    def test_login_links_unlinked_user_by_username_where_configured(self):
        existing = User.objects.create_user(username="foo", is_staff=True)
        with self.assertLogs("logindata.oidc", level="WARNING"):
            user = self.login(CLAIMS2)
        self.assertEqual(user, existing)
        self.assertEqual(user.oidc_account.sub, CLAIMS2["sub"])
        # CLAIMS2 has no groups
        self.assertFalse(user.is_staff)
        self.assertEqual(self.login(CLAIMS2), existing)

    def test_update_user(self):
        self.ab.update_user(self.user, CLAIMS)
        self.assertTrue(self.user.is_staff)
        self.assertTrue(self.user.is_superuser)

    def test_update_user_removes_flags_for_groups_left(self):
        self.ab.update_user(self.user, CLAIMS)
        self.ab.update_user(self.user, {**CLAIMS, "groups": [settings.OIDC_GROUP_STAFF]})
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_staff)
        self.assertFalse(self.user.is_superuser)
        self.login({**CLAIMS, "groups": []})
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_staff)
        self.assertFalse(self.user.is_superuser)

    def test_userinfo_about_another_subject_is_refused(self):
        with mock.patch.object(OIDCAuthenticationBackend, "get_userinfo", return_value=CLAIMS):
            with self.assertRaises(SuspiciousOperation):
                self.ab.get_or_create_user("access", "id", {"sub": CLAIMS2["sub"]})

    def test_claims_without_sub_are_refused(self):
        self.assertTrue(self.ab.verify_claims(CLAIMS))
        claims = {key: value for key, value in CLAIMS.items() if key != "sub"}
        self.assertFalse(self.ab.verify_claims(claims))

    def test_create_user_named_like_a_forwarding_address_is_logged(self):
        # the provider owns the username, so the login is not refused
        EmailAddress.objects.create(name="Foo")
        with self.assertLogs("logindata.oidc", level="WARNING") as cm:
            self.ab.create_user(CLAIMS2)
        self.assertIn("foo", cm.output[0])
        self.assertTrue(
            User.objects.filter(username=CLAIMS2[settings.OIDC_CLAIM_USERNAME]).exists()
        )

    def test_str(self):
        self.assertEqual(str(self.user.oidc_account), CLAIMS["sub"])


class LinkOIDCAccountCommandTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(username="foo")

    def call(self, *args):
        out = StringIO()
        call_command("link_oidc_account", *args, stdout=out)
        return out.getvalue()

    def test_link_relink_and_unlink(self):
        self.assertIn("linked to sub-1", self.call("foo", "sub-1"))
        self.assertEqual(OIDCAccount.objects.get(user=self.user).sub, "sub-1")
        self.call("foo", "sub-2")
        self.assertEqual(OIDCAccount.objects.get(user=self.user).sub, "sub-2")
        self.assertIn("not linked", self.call("foo", "--unlink"))
        self.assertFalse(OIDCAccount.objects.exists())

    def test_subject_of_another_user_is_refused(self):
        other = User.objects.create_user(username="bar")
        OIDCAccount.objects.create(user=other, sub="sub-1")
        with self.assertRaisesMessage(CommandError, "another user"):
            self.call("foo", "sub-1")
        self.assertFalse(OIDCAccount.objects.filter(user=self.user).exists())

    def test_unknown_user(self):
        with self.assertRaisesMessage(CommandError, "No user"):
            self.call("bar", "sub-1")

    def test_missing_subject(self):
        with self.assertRaisesMessage(CommandError, "--unlink"):
            self.call("foo")
