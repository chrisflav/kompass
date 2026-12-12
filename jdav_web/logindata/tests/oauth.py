from unittest.mock import Mock

from django.conf import settings
from django.contrib.auth.models import User
from django.test import override_settings
from django.test import TestCase
from logindata.oauth import CustomOAuth2Validator
from members.models import MALE
from members.models import Member
from oauth2_provider.models import AccessToken
from oauth2_provider.models import get_application_model

Application = get_application_model()


class CustomOAuth2ValidatorTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.validator = CustomOAuth2Validator()

        # Create user with member
        cls.user_with_member = User.objects.create_user(username="alice", password="test123")
        cls.member = Member.objects.create(
            prename="Alice",
            lastname="Smith",
            birth_date="1990-01-01",
            email=settings.TEST_MAIL,
            gender=MALE,
            user=cls.user_with_member,
        )

        # Create user without member
        cls.user_without_member = User.objects.create_user(username="bob", password="test123")

    def test_get_additional_claims_with_member(self):
        """Test get_additional_claims when user has a member"""
        request = Mock()
        request.user = self.user_with_member

        result = self.validator.get_additional_claims(request)

        self.assertEqual(result["email"], settings.TEST_MAIL)
        self.assertEqual(result["preferred_username"], "alice")

    def test_get_additional_claims_without_member(self):
        """Test get_additional_claims when user has no member"""
        # ensure branch coverage, not possible under standard scenarios
        request = Mock()
        request.user = Mock()
        request.user.member = None
        self.assertEqual(len(self.validator.get_additional_claims(request)), 1)

        request = Mock()
        request.user = self.user_without_member

        # The method will raise RelatedObjectDoesNotExist, which means the code
        # should use hasattr or try/except. For now, test that it raises.
        with self.assertRaises(User.member.RelatedObjectDoesNotExist):
            self.validator.get_additional_claims(request)


class PasswordGrantTestCase(TestCase):
    """The password grant is refused for every client, the password never checked."""

    PASSWORD = "ein-gutes-passwort-42"

    @classmethod
    def setUpTestData(cls):
        User.objects.create_user("einfach", password=cls.PASSWORD)
        Application.objects.create(
            name="Skript",
            client_id="skript",
            client_secret="skript-secret",
            client_type=Application.CLIENT_CONFIDENTIAL,
            authorization_grant_type=Application.GRANT_PASSWORD,
        )

    def token(self, password):
        return self.client.post(
            "/o/token/",
            {
                "grant_type": "password",
                "username": "einfach",
                "password": password,
                "client_id": "skript",
                "client_secret": "skript-secret",
            },
        )

    def assertRefused(self, response):
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(response.json()["error"], "unsupported_grant_type")
        self.assertFalse(AccessToken.objects.exists())

    def test_a_client_registered_for_it_gets_no_token(self):
        self.assertRefused(self.token(self.PASSWORD))

    def test_a_wrong_password_gets_the_same_answer(self):
        self.assertRefused(self.token("falsch"))

    @override_settings(OIDC_ENABLED=True)
    def test_nor_where_the_identity_provider_signs_in(self):
        self.assertRefused(self.token(self.PASSWORD))

    def test_the_client_credentials_grant_still_works(self):
        Application.objects.create(
            name="Dienst",
            client_id="dienst",
            client_secret="dienst-secret",
            client_type=Application.CLIENT_CONFIDENTIAL,
            authorization_grant_type=Application.GRANT_CLIENT_CREDENTIALS,
        )
        response = self.client.post(
            "/o/token/",
            {
                "grant_type": "client_credentials",
                "client_id": "dienst",
                "client_secret": "dienst-secret",
            },
        )
        self.assertEqual(response.status_code, 200, response.content)
