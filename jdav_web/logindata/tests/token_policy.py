"""Which OAuth2 tokens the API takes, how long refresh tokens last, and their end with a password.

A token another application obtained to learn who its user is must not act as
that user in Kompass; a refresh token must not be good forever, nor twice; and
a password set or reset ends every token obtained with the old one.
"""

import uuid
from datetime import timedelta
from importlib import import_module

from contrib.api.auth import is_api_token
from contrib.testing import hybridmethod
from django.apps import apps
from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import Group
from django.contrib.auth.models import Permission
from django.contrib.auth.models import User
from django.contrib.sessions.backends.db import SessionStore
from django.contrib.sessions.models import Session
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from django_celery_beat.models import PeriodicTask
from feedback.models import Feedback
from logindata import two_factor
from logindata.models import PersonalAccessToken
from logindata.models import RegistrationPassword
from logindata.tasks import clear_expired_sessions
from logindata.tasks import clear_expired_tokens
from members.models import DIVERSE
from members.models import Member
from oauth2_provider.models import get_access_token_model
from oauth2_provider.models import get_application_model
from oauth2_provider.models import get_refresh_token_model
from oauth2_provider.scopes import get_scopes_backend

AccessToken = get_access_token_model()
Application = get_application_model()
RefreshToken = get_refresh_token_model()

ME = "/api/members/me"
PASSWORD = "noch-ein-langes-pw-7"


class TokensMixin:
    """An account with Kompass access and the applications that hold tokens for it."""

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user("alice", password="secret", is_staff=True)
        cls.frontend = Application.objects.create(
            name="Kompass",
            client_id=settings.FRONTEND_OAUTH_CLIENT_ID,
            client_type=Application.CLIENT_PUBLIC,
            authorization_grant_type=Application.GRANT_AUTHORIZATION_CODE,
        )
        cls.wiki = Application.objects.create(
            name="Wiki",
            client_id="wiki",
            client_secret="wiki-secret",
            client_type=Application.CLIENT_CONFIDENTIAL,
            authorization_grant_type=Application.GRANT_AUTHORIZATION_CODE,
        )

    @hybridmethod
    def token(self, application, scope, user=None):
        return AccessToken.objects.create(
            user=user or self.user,
            application=application,
            token="t-{}".format(uuid.uuid4().hex),
            expires=timezone.now() + timedelta(hours=1),
            scope=scope,
        )

    def personal(self, user=None):
        access_token = self.token(None, "read write", user)
        PersonalAccessToken.objects.create(access_token=access_token, name="Skript")
        return access_token

    @hybridmethod
    def refresh(self, access_token, application=None):
        return RefreshToken.objects.create(
            user=access_token.user,
            application=application or access_token.application,
            access_token=access_token,
            token="r-{}".format(uuid.uuid4().hex),
            token_family=uuid.uuid4(),
        )

    def invite(self):
        RegistrationPassword.objects.create(password="invite-secret")
        Group.objects.get_or_create(name="Standard")
        member = Member.objects.create(
            prename="Alice",
            lastname="Leiter",
            birth_date=timezone.now().date(),
            email="alice@example.org",
            gender=DIVERSE,
            user=self.user,
        )
        member.invite_as_user_key = "reset-key"
        member.invite_as_user_key_expire = timezone.now() + timedelta(days=1)
        member.invite_as_user_key_user = self.user
        member.invite_as_user_key_issuer = self.user
        member.save()

    def reset(self):
        self.invite()
        return self.client.post(
            "/api/logindata/register",
            data={
                "key": "reset-key",
                "registration_password": "invite-secret",
                "new_password1": PASSWORD,
                "new_password2": PASSWORD,
            },
            content_type="application/json",
        )

    def get(self, access_token):
        return self.client.get(ME, HTTP_AUTHORIZATION="Bearer " + access_token.token)


class ApiTokenTestCase(TokensMixin, TestCase):
    def test_a_sign_in_elsewhere_is_no_api_access(self):
        token = self.token(self.wiki, "openid profile email")
        self.assertFalse(is_api_token(token))
        self.assertEqual(self.get(token).status_code, 401)

    def test_a_sign_in_elsewhere_is_anonymous_where_signing_in_is_optional(self):
        token = self.token(self.wiki, "openid profile")
        r = self.client.post(
            "/api/feedback",
            data={"message": "Hallo"},
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer " + token.token,
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIsNone(Feedback.objects.get().submitted_by)

    def test_the_api_scope_grants_access(self):
        token = self.token(self.wiki, "openid " + settings.KOMPASS_API_SCOPE)
        self.assertEqual(self.get(token).status_code, 200)

    def test_the_frontend_and_personal_tokens_need_no_scope(self):
        self.assertEqual(self.get(self.token(self.frontend, "profile email")).status_code, 200)
        self.assertEqual(self.get(self.personal()).status_code, 200)

    def test_a_token_without_application_is_no_api_access(self):
        self.assertEqual(self.get(self.token(None, "read write")).status_code, 401)

    def test_the_api_scope_is_never_granted_unasked(self):
        scopes = get_scopes_backend().get_default_scopes(application=self.wiki)
        self.assertNotIn(settings.KOMPASS_API_SCOPE, scopes)
        self.assertIn("openid", scopes)


class RefreshTokenTestCase(TokensMixin, TestCase):
    def exchange(self, refresh_token):
        return self.client.post(
            "/o/token/",
            {
                "grant_type": "refresh_token",
                "refresh_token": refresh_token.token,
                "client_id": "wiki",
                "client_secret": "wiki-secret",
            },
        )

    def test_a_recent_refresh_token_is_exchanged(self):
        refresh_token = self.refresh(self.token(self.wiki, "profile"))
        r = self.exchange(refresh_token)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertNotEqual(r.json()["refresh_token"], refresh_token.token)

    def test_an_expired_refresh_token_is_refused(self):
        refresh_token = self.refresh(self.token(self.wiki, "profile"))
        RefreshToken.objects.filter(pk=refresh_token.pk).update(
            created=timezone.now() - timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS, minutes=1)
        )
        r = self.exchange(refresh_token)
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["error"], "invalid_grant")

    def test_a_refresh_token_used_twice_ends_its_family(self):
        refresh_token = self.refresh(self.token(self.wiki, "profile"))
        r = self.exchange(refresh_token)
        self.assertEqual(r.status_code, 200, r.content)
        successor = RefreshToken.objects.get(token=r.json()["refresh_token"])
        self.assertEqual(self.exchange(refresh_token).status_code, 400)
        self.assertEqual(self.exchange(successor).status_code, 400)

    def test_a_deactivated_account_gets_no_new_token(self):
        refresh_token = self.refresh(self.token(self.wiki, "profile"))
        User.objects.filter(pk=self.user.pk).update(is_active=False)
        r = self.exchange(refresh_token)
        self.assertEqual(r.status_code, 400, r.content)
        self.assertEqual(r.json()["error"], "invalid_grant")

    def test_expired_tokens_are_cleared(self):
        old = self.refresh(self.token(self.wiki, "profile"))
        AccessToken.objects.filter(pk=old.access_token_id).update(
            expires=timezone.now() - timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS, hours=1)
        )
        fresh = self.refresh(self.token(self.wiki, "profile"))
        clear_expired_tokens()
        self.assertFalse(RefreshToken.objects.filter(pk=old.pk).exists())
        self.assertTrue(RefreshToken.objects.filter(pk=fresh.pk).exists())


class PasswordRevokesTokensTestCase(TokensMixin, TestCase):
    """Every way to set or reset a password ends the account's OAuth2 tokens."""

    def setUp(self):
        super().setUp()
        self.session = self.token(self.frontend, "profile email")
        self.wiki_token = self.token(self.wiki, "openid")
        self.refresh(self.wiki_token)
        # A refresh token whose access token was revoked (``/o/revoke_token/``)
        # has none any more, and would still be exchanged for a new one.
        self.orphan = self.refresh(self.token(self.frontend, "profile email"))
        AccessToken.objects.filter(pk=self.orphan.access_token_id).delete()
        self.script = self.personal()

    def assertRevoked(self, keep=(), personal=False):
        kept = {token.pk for token in keep}
        if not personal:
            kept.add(self.script.pk)
        self.assertEqual(
            set(AccessToken.objects.filter(user=self.user).values_list("pk", flat=True)), kept
        )
        self.assertEqual(
            set(RefreshToken.objects.filter(user=self.user).values_list("access_token", flat=True)),
            {
                token.pk
                for token in keep
                if RefreshToken.objects.filter(access_token=token).exists()
            },
        )
        self.assertFalse(RefreshToken.objects.filter(pk=self.orphan.pk).exists())

    def assertNothingRevoked(self):
        self.assertEqual(AccessToken.objects.filter(user=self.user).count(), 3)
        self.assertEqual(RefreshToken.objects.filter(user=self.user).count(), 2)

    def test_a_reset_through_the_api(self):
        r = self.reset()
        self.assertEqual(r.status_code, 200, r.content)
        self.assertRevoked(personal=True)

    def test_a_reset_to_the_same_password_revokes_too(self):
        self.user.set_password(PASSWORD)
        self.user.save()
        self.assertRevoked()
        self.session = self.token(self.frontend, "profile email")
        self.assertEqual(self.reset().status_code, 200)
        self.assertRevoked(personal=True)

    def test_a_reset_through_the_old_page(self):
        self.invite()
        r = self.client.post(
            reverse("logindata:register"),
            {
                "key": "reset-key",
                "password": "invite-secret",
                "save": "true",
                "new_password1": PASSWORD,
                "new_password2": PASSWORD,
            },
        )
        self.assertEqual(r.status_code, 200)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(PASSWORD))
        self.assertRevoked(personal=True)

    def admin_token(self, admin):
        admin.user_permissions.add(
            Permission.objects.get(
                content_type__app_label="logindata", codename="change_logindatum"
            )
        )
        return self.token(self.frontend, "profile email", user=admin)

    def set_password(self, by, user):
        return self.client.post(
            "/api/logindata/users/{}/set-password".format(user.pk),
            data={"new_password1": PASSWORD, "new_password2": PASSWORD},
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer " + by.token,
        )

    def test_an_administrator_sets_it(self):
        admin = User.objects.create_user("verwaltung", password="secret", is_staff=True)
        own = self.admin_token(admin)
        r = self.set_password(own, self.user)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertRevoked(personal=True)
        self.assertTrue(AccessToken.objects.filter(pk=own.pk).exists())

    def test_setting_ones_own_keeps_the_sign_in_it_is_done_from(self):
        own = self.admin_token(self.user)
        own_refresh = self.refresh(own)
        r = self.set_password(own, self.user)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertRevoked(keep=[own])
        self.assertTrue(RefreshToken.objects.filter(pk=own_refresh.pk).exists())

    def test_the_admin_password_page(self):
        superuser = User.objects.create_superuser("chef", password="secret")
        self.client.force_login(superuser, backend="django.contrib.auth.backends.ModelBackend")
        r = self.client.post(
            reverse("admin:auth_user_password_change", args=[self.user.pk]),
            {"password1": PASSWORD, "password2": PASSWORD},
        )
        self.assertEqual(r.status_code, 302)
        self.assertRevoked(personal=True)

    def test_the_admin_own_password_page(self):
        # Django's ``AdminSite.password_change``, with Django's own form.
        self.client.force_login(self.user, backend="django.contrib.auth.backends.ModelBackend")
        r = self.client.post(
            reverse("admin:password_change"),
            {"old_password": "secret", "new_password1": PASSWORD, "new_password2": PASSWORD},
        )
        self.assertEqual(r.status_code, 302, r.content)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(PASSWORD))
        self.assertRevoked()

    def test_any_save_of_a_new_password(self):
        user = User.objects.get(pk=self.user.pk)
        user.set_password(PASSWORD)
        user.save()
        self.assertRevoked()

    def test_a_new_hash_put_in_directly(self):
        User.objects.get(pk=self.user.pk).set_unusable_password()
        user = User.objects.get(pk=self.user.pk)
        user.password = make_password(PASSWORD)
        user.save()
        self.assertRevoked()

    def test_saving_anything_else_revokes_nothing(self):
        user = User.objects.get(pk=self.user.pk)
        user.first_name = "Alice"
        user.save()
        user.last_login = timezone.now()
        user.save(update_fields=["last_login"])
        self.assertNothingRevoked()

    def test_a_rehash_of_the_same_password_revokes_nothing(self):
        with self.settings(
            PASSWORD_HASHERS=[
                "django.contrib.auth.hashers.PBKDF2PasswordHasher",
                "django.contrib.auth.hashers.MD5PasswordHasher",
            ]
        ):
            User.objects.filter(pk=self.user.pk).update(
                password=make_password("secret", hasher="md5")
            )
            user = User.objects.get(pk=self.user.pk)
            self.assertTrue(user.check_password("secret"))
            user.refresh_from_db()
            self.assertTrue(user.password.startswith("pbkdf2_sha256$"))
        self.assertNothingRevoked()

    def test_only_the_password_saved_over_one_without_hash(self):
        User.objects.filter(pk=self.user.pk).update(password="")
        user = User.objects.get(pk=self.user.pk)
        user.password = make_password(PASSWORD)
        user.save(update_fields=["password"])
        self.assertRevoked()

    def test_only_the_password_saved_over_a_current_hash(self):
        user = User.objects.get(pk=self.user.pk)
        user.password = make_password(PASSWORD)
        user.save(update_fields=["password"])
        self.assertRevoked()

    def test_a_new_account_revokes_nothing(self):
        User.objects.create_user("bob", password=PASSWORD)
        self.assertNothingRevoked()


class RevokedAccessTokenTestCase(TokensMixin, TestCase):
    """A refresh token whose access token was revoked does not survive a new password."""

    def test_revoke_then_reset_then_refresh(self):
        # Signed in at the frontend, someone revokes their access token but
        # keeps its refresh token, which the public client needs no secret for.
        access_token = self.token(self.frontend, "profile email")
        refresh_token = self.refresh(access_token)
        r = self.client.post(
            "/o/revoke_token/",
            {"token": access_token.token, "client_id": settings.FRONTEND_OAUTH_CLIENT_ID},
        )
        self.assertEqual(r.status_code, 200, r.content)
        refresh_token.refresh_from_db()
        self.assertIsNone(refresh_token.access_token_id)
        # The owner resets the password.
        r = self.reset()
        self.assertEqual(r.status_code, 200, r.content)
        r = self.client.post(
            "/o/token/",
            {
                "grant_type": "refresh_token",
                "refresh_token": refresh_token.token,
                "client_id": settings.FRONTEND_OAUTH_CLIENT_ID,
            },
        )
        self.assertEqual(r.status_code, 400, r.content)
        self.assertEqual(r.json()["error"], "invalid_grant")
        self.assertFalse(AccessToken.objects.filter(user=self.user).exists())


class SecondFactorRevokesTokensTestCase(TokensMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.orphan = cls.refresh(cls.token(cls.frontend, "profile email"))
        AccessToken.objects.filter(pk=cls.orphan.access_token_id).delete()

    def test_revoke_other_tokens_ends_orphaned_refresh_tokens(self):
        keep = self.token(self.frontend, "profile email")
        kept = self.refresh(keep)
        two_factor.revoke_other_tokens(self.user, keep)
        self.assertFalse(RefreshToken.objects.filter(pk=self.orphan.pk).exists())
        self.assertTrue(RefreshToken.objects.filter(pk=kept.pk).exists())
        two_factor.revoke_other_tokens(self.user, None)
        self.assertFalse(RefreshToken.objects.filter(user=self.user).exists())
        self.assertFalse(AccessToken.objects.filter(user=self.user).exists())

    def reset_two_factor(self, by, user):
        by.user.user_permissions.add(
            Permission.objects.get(
                content_type__app_label="logindata", codename="change_logindatum"
            )
        )
        with self.assertLogs("logindata.api.admin_router", "WARNING"):
            return self.client.post(
                "/api/logindata/users/{}/reset-two-factor".format(user.pk),
                HTTP_AUTHORIZATION="Bearer " + by.token,
            )

    def test_an_administrators_reset_of_the_second_factor(self):
        admin = User.objects.create_user("verwaltung", password="secret", is_staff=True)
        own = self.token(self.frontend, "profile email", user=admin)
        wiki = self.token(self.wiki, "openid")
        self.refresh(wiki)
        script = self.personal()
        r = self.reset_two_factor(own, self.user)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(
            list(AccessToken.objects.filter(user=self.user).values_list("pk", flat=True)),
            [script.pk],
        )
        self.assertFalse(RefreshToken.objects.filter(user=self.user).exists())
        self.assertTrue(AccessToken.objects.filter(pk=own.pk).exists())

    def test_resetting_ones_own_keeps_the_sign_in(self):
        own = self.token(self.frontend, "profile email")
        other = self.token(self.wiki, "openid")
        r = self.reset_two_factor(own, self.user)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(AccessToken.objects.filter(pk=own.pk).exists())
        self.assertFalse(AccessToken.objects.filter(pk=other.pk).exists())


class ScheduleClearTokensMigrationTestCase(TestCase):
    """The beat entry for clearing expired tokens."""

    NAME = "logindata: clear expired tokens"

    def test_forwards_and_back(self):
        # The functions of the migration are called directly: they only touch
        # django-celery-beat's models, which are the same today as when it ran.
        migration = import_module("logindata.migrations.0007_schedule_cleartokens")
        # Start without the entry, which the migration created for the test database.
        migration.remove_schedule(apps, None)
        self.assertFalse(PeriodicTask.objects.filter(name=self.NAME).exists())
        migration.create_schedule(apps, None)
        task = PeriodicTask.objects.get(name=self.NAME)
        self.assertEqual(task.task, "logindata.tasks.clear_expired_tokens")
        migration.remove_schedule(apps, None)
        self.assertFalse(PeriodicTask.objects.filter(name=self.NAME).exists())


class ClearSessionsTestCase(TestCase):
    """Expired sessions are deleted every night, like expired tokens."""

    NAME = "logindata: clear expired sessions"

    def test_the_task_deletes_expired_sessions_only(self):
        expired = SessionStore()
        expired.set_expiry(-1)
        expired.create()
        current = SessionStore()
        current.create()
        clear_expired_sessions()
        self.assertFalse(Session.objects.filter(session_key=expired.session_key).exists())
        self.assertTrue(Session.objects.filter(session_key=current.session_key).exists())

    def test_the_migration_schedules_it(self):
        migration = import_module("logindata.migrations.0008_schedule_clearsessions")
        migration.remove_schedule(apps, None)
        self.assertFalse(PeriodicTask.objects.filter(name=self.NAME).exists())
        migration.create_schedule(apps, None)
        task = PeriodicTask.objects.get(name=self.NAME)
        self.assertEqual(task.task, "logindata.tasks.clear_expired_sessions")
        migration.remove_schedule(apps, None)
        self.assertFalse(PeriodicTask.objects.filter(name=self.NAME).exists())
