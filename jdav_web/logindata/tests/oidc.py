from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase
from logindata.oidc import MyOIDCAB
from mailer.models import EmailAddress

CLAIMS = {
    settings.OIDC_CLAIM_USERNAME: "testuser",
    "groups": [settings.OIDC_GROUP_STAFF, settings.OIDC_GROUP_SUPERUSER],
}
CLAIMS2 = {
    settings.OIDC_CLAIM_USERNAME: "foo",
}


class MyOIDCABTestCase(TestCase):
    """
    Test the OpenID Connect authentication backend.
    """

    def setUp(self):
        self.user = User.objects.create_user(username=CLAIMS[settings.OIDC_CLAIM_USERNAME])
        self.ab = MyOIDCAB()

    def test_filter_users_by_claims(self):
        self.assertQuerySetEqual(self.ab.filter_users_by_claims(CLAIMS), [self.user])

    def test_get_username(self):
        self.assertEqual(self.ab.get_username(CLAIMS), CLAIMS[settings.OIDC_CLAIM_USERNAME])
        # When the passed claims contain no username information, a hash is used as username.
        self.assertIsNotNone(self.ab.get_username({}))

    def test_create_user(self):
        self.ab.create_user(CLAIMS2)
        self.assertTrue(
            User.objects.filter(username=CLAIMS2[settings.OIDC_CLAIM_USERNAME]).exists()
        )

    def test_update_user(self):
        self.ab.update_user(self.user, CLAIMS)
        self.assertTrue(self.user.is_staff)
        self.assertTrue(self.user.is_superuser)

    def test_create_user_named_like_a_forwarding_address_is_logged(self):
        # the provider owns the username, so the login is not refused
        EmailAddress.objects.create(name="Foo")
        with self.assertLogs("logindata.oidc", level="WARNING") as cm:
            self.ab.create_user(CLAIMS2)
        self.assertIn("foo", cm.output[0])
        self.assertTrue(
            User.objects.filter(username=CLAIMS2[settings.OIDC_CLAIM_USERNAME]).exists()
        )
