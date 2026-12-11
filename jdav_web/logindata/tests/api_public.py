"""End-to-end tests for the public logindata (registration) API.

Mirrors ``logindata.tests.views`` but exercises the REST endpoints that set a
member's login credentials from an emailed invite link (new account + reset).
"""

from datetime import timedelta

from audit.testing import AuditTestMixin
from django.conf import settings
from django.contrib.auth.models import Group
from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone
from logindata.models import RegistrationPassword
from mailer.models import EmailAddress
from members.models import DIVERSE
from members.models import Member


class LogindataPublicApiTestCase(AuditTestMixin, TestCase):
    REGISTER = "/api/logindata/register"

    @classmethod
    def setUpTestData(cls):
        cls.issuer = User.objects.create_user(username="issuer", password="secret")
        cls.member = Member.objects.create(
            prename="Test",
            lastname="User",
            birth_date=timezone.now().date(),
            email="test@example.com",
            gender=DIVERSE,
            invite_as_user_key="invite_key_new",
            invite_as_user_key_expire=timezone.now() + timedelta(days=1),
            invite_as_user_key_issuer=cls.issuer,
        )
        cls.reset_member = Member.objects.create(
            prename="Reset",
            lastname="Person",
            birth_date=timezone.now().date(),
            email="reset@example.com",
            gender=DIVERSE,
        )
        cls.reset_user = User.objects.create_user(username="reset.person", password="oldpass123")
        cls.reset_member.user = cls.reset_user
        cls.reset_member.save()
        # Issued for the account now linked, as `request_password_reset` does.
        cls.reset_member.invite_as_user_key = "invite_key_reset"
        cls.reset_member.invite_as_user_key_expire = timezone.now() + timedelta(days=1)
        cls.reset_member.invite_as_user_key_user = cls.reset_user
        cls.reset_member.invite_as_user_key_issuer = cls.reset_user
        cls.reset_member.save()
        RegistrationPassword.objects.create(password="invite-secret")
        Group.objects.get_or_create(name="Standard")

    def _post(self, **data):
        return self.client.post(self.REGISTER, data=data, content_type="application/json")

    # --- verify -----------------------------------------------------------

    def test_verify_new_key(self):
        r = self.client.get(self.REGISTER, {"key": self.member.invite_as_user_key})
        self.assertEqual(r.status_code, 200, r.content)
        # Only the first name, as the view's first page showed: the key alone
        # is not the registration password.
        self.assertEqual(r.json(), {"name": self.member.prename, "is_reset_mode": False})

    def test_verify_registration_password(self):
        url = self.REGISTER + "/verify"
        key = self.member.invite_as_user_key
        r = self.client.post(
            url,
            data={"key": key, "registration_password": "wrong"},
            content_type="application/json",
        )
        self.assertEqual(r.status_code, 422)
        r = self.client.post(
            url,
            data={"key": key, "registration_password": "invite-secret"},
            content_type="application/json",
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(
            r.json(),
            {"is_reset_mode": False, "suggested_username": self.member.suggested_username()},
        )
        r = self.client.post(
            url,
            data={
                "key": self.reset_member.invite_as_user_key,
                "registration_password": "invite-secret",
            },
            content_type="application/json",
        )
        self.assertEqual(r.json(), {"is_reset_mode": True, "suggested_username": ""})
        r = self.client.post(
            url,
            data={"key": "nope", "registration_password": "invite-secret"},
            content_type="application/json",
        )
        self.assertEqual(r.status_code, 404)

    def test_verify_reset_key(self):
        r = self.client.get(self.REGISTER, {"key": self.reset_member.invite_as_user_key})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["is_reset_mode"])

    def test_verify_invalid_key(self):
        r = self.client.get(self.REGISTER, {"key": "nope"})
        self.assertEqual(r.status_code, 404)

    def test_verify_empty_key(self):
        r = self.client.get(self.REGISTER, {"key": ""})
        self.assertEqual(r.status_code, 404)

    # --- set password: new account ---------------------------------------

    def test_wrong_registration_password_rejected(self):
        r = self._post(
            key=self.member.invite_as_user_key,
            registration_password="wrong",
            new_password1="Str0ngPass!x",
            new_password2="Str0ngPass!x",
        )
        self.assertEqual(r.status_code, 422)
        self.assertFalse(User.objects.filter(username=self.member.suggested_username()).exists())

    def test_create_user_success(self):
        r = self._post(
            key=self.member.invite_as_user_key,
            registration_password="invite-secret",
            username="testuser",
            new_password1="Str0ngPass!x",
            new_password2="Str0ngPass!x",
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(r.json()["is_reset_mode"])
        user = User.objects.get(username="testuser")
        self.assertTrue(user.is_staff)
        self.member.refresh_from_db()
        self.assertEqual(self.member.user, user)
        self.assertEqual(self.member.invite_as_user_key, "")

    def test_create_user_defaults_username(self):
        r = self._post(
            key=self.member.invite_as_user_key,
            registration_password="invite-secret",
            new_password1="Str0ngPass!x",
            new_password2="Str0ngPass!x",
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(User.objects.filter(username=self.member.suggested_username()).exists())

    def test_create_user_rejects_a_forwarding_address(self):
        # the suggested username is taken by a forwarding address
        EmailAddress.objects.create(name=self.member.suggested_username())
        r = self._post(
            key=self.member.invite_as_user_key,
            registration_password="invite-secret",
            new_password1="Str0ngPass!x",
            new_password2="Str0ngPass!x",
        )
        self.assertEqual(r.status_code, 422, r.content)
        # this endpoint reports form errors without their field, so look for the address
        self.assertIn(
            "{}@{}".format(self.member.suggested_username(), settings.DOMAIN),
            r.json()["errors"]["__all__"][0],
        )
        self.assertFalse(User.objects.filter(username=self.member.suggested_username()).exists())

    def test_create_user_rejects_a_reserved_address(self):
        # postmaster@ would receive the mail of certificate authorities (L10)
        r = self._post(
            key=self.member.invite_as_user_key,
            registration_password="invite-secret",
            username="PostMaster",
            new_password1="Str0ngPass!x",
            new_password2="Str0ngPass!x",
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn("PostMaster@{}".format(settings.DOMAIN), r.json()["errors"]["__all__"][0])
        self.assertFalse(User.objects.filter(username__iexact="postmaster").exists())

    def test_create_user_password_mismatch_rejected(self):
        r = self._post(
            key=self.member.invite_as_user_key,
            registration_password="invite-secret",
            username="mismatch",
            new_password1="Str0ngPass!x",
            new_password2="Different!y9",
        )
        self.assertEqual(r.status_code, 422)
        self.assertFalse(User.objects.filter(username="mismatch").exists())

    def test_create_user_missing_standard_group_fails(self):
        Group.objects.filter(name="Standard").delete()
        r = self._post(
            key=self.member.invite_as_user_key,
            registration_password="invite-secret",
            username="nogroup",
            new_password1="Str0ngPass!x",
            new_password2="Str0ngPass!x",
        )
        self.assertEqual(r.status_code, 422)

    def test_invalid_key_on_set_password(self):
        r = self._post(
            key="nope",
            registration_password="invite-secret",
            new_password1="Str0ngPass!x",
            new_password2="Str0ngPass!x",
        )
        self.assertEqual(r.status_code, 404)

    def test_key_for_member_who_gained_rights_on_set_password(self):
        # The issuer may no longer invite the member, so neither may the key.
        self.member.leited_groups.create(name="Gemsen")
        r = self._post(
            key=self.member.invite_as_user_key,
            registration_password="invite-secret",
            new_password1="Str0ngPass!x",
            new_password2="Str0ngPass!x",
        )
        self.assertEqual(r.status_code, 404)
        self.assertFalse(User.objects.filter(member=self.member).exists())

    # --- set password: reset mode ----------------------------------------

    def test_reset_password_success(self):
        with self.recorded() as entries:
            r = self._post(
                key=self.reset_member.invite_as_user_key,
                registration_password="invite-secret",
                new_password1="Res3tPass!x",
                new_password2="Res3tPass!x",
            )
        entry = self.assertEvent(entries, "auth.password_reset_done", self.reset_user)
        self.assertEqual(entry.actor_id, self.reset_user.pk)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["is_reset_mode"])
        self.reset_user.refresh_from_db()
        self.assertTrue(self.reset_user.check_password("Res3tPass!x"))
        self.reset_member.refresh_from_db()
        self.assertEqual(self.reset_member.invite_as_user_key, "")

    def test_reset_password_mismatch_rejected(self):
        r = self._post(
            key=self.reset_member.invite_as_user_key,
            registration_password="invite-secret",
            new_password1="Res3tPass!x",
            new_password2="Other!Pass9",
        )
        self.assertEqual(r.status_code, 422)
        self.reset_user.refresh_from_db()
        self.assertTrue(self.reset_user.check_password("oldpass123"))


class RegistrationPasswordTestCase(TestCase):
    def test_str(self):
        self.assertEqual(str(RegistrationPassword(password="invite-secret")), "invite-secret")
