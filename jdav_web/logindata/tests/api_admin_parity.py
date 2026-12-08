"""The logindata admin behaviour no API test asked for yet, asked of the REST API.

Removing the admin deletes its tests, so whatever they guarantee has to be
guaranteed through the API or the frontend's sign-in first. Each admin test,
and the test here that now asks the same:

``admin.RightsAdminTestCase``
  - ``test_a_stronger_account_can_still_be_looked_at``:
    ``StrongerAccountTestCase``

``two_factor_policy.ClassicAdminTestCase``
  - ``test_a_new_account_has_nothing_to_lose``:
    ``NewAccountTestCase.test_a_new_account_inherits_the_requirement``

``two_factor_policy.OldSessionTestCase`` asks ``/de/kompass/``, which goes with
the admin. Its tests stay; the frontend's way in is ``/o/authorize/`` with its
own client, and the API's is the token check
(``two_factor_policy.TokenTestCase``):
  - ``test_the_classic_admin``: ``OldSessionAtTheFrontendTestCase.test_the_sign_in_ends_the_session``
  - ``test_a_session_with_a_factor_stays``:
    ``OldSessionAtTheFrontendTestCase.test_a_session_with_a_factor_gets_its_code``
  - ``test_nothing_happens_where_the_identity_provider_signs_in``:
    ``OldSessionAtTheFrontendTestCase.test_nothing_happens_where_the_identity_provider_signs_in``
"""

import base64
import datetime
import hashlib
import uuid
from io import StringIO
from urllib.parse import parse_qs
from urllib.parse import urlencode
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth.models import Permission
from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import override_settings
from django.test import TestCase
from django.utils import timezone
from logindata import two_factor
from logindata.models import AuthGroup
from logindata.rights import SUPERUSER_ACCOUNT
from oauth2_provider.models import get_access_token_model
from oauth2_provider.models import get_application_model
from oauth2_provider.models import get_grant_model

from .two_factor import add_totp
from .two_factor import local_login
from .two_factor_policy import INHERIT
from .two_factor_policy import mandatory
from .two_factor_policy import PASSWORD

AccessToken = get_access_token_model()
Application = get_application_model()
Grant = get_grant_model()


def manager(username, *codenames):
    user = User.objects.create_user(username, password=PASSWORD, is_staff=True)
    user.user_permissions.add(
        *Permission.objects.filter(content_type__app_label="logindata", codename__in=codenames)
    )
    return User.objects.get(pk=user.pk)


class LogindataParityTestCase(TestCase):
    def setUp(self):
        self.application = Application.objects.create(
            name="logindata-parity",
            client_type=Application.CLIENT_CONFIDENTIAL,
            authorization_grant_type=Application.GRANT_PASSWORD,
            client_secret="test-secret",
        )

    def auth(self, user):
        token = AccessToken.objects.create(
            user=user,
            application=self.application,
            token="tok-{}-{}".format(user.username, uuid.uuid4().hex[:8]),
            expires=timezone.now() + datetime.timedelta(days=1),
            scope="read write kompass-api",
        )
        return {"HTTP_AUTHORIZATION": "Bearer {}".format(token.token)}

    def user_path(self, user):
        return "/api/logindata/users/{}".format(user.pk)


class StrongerAccountTestCase(LogindataParityTestCase):
    """An account holding rights the caller lacks can be looked at, not changed."""

    def setUp(self):
        super().setUp()
        self.viewer = manager("ansicht", "view_logindatum")
        self.editor = manager("verwaltung", "view_logindatum", "change_logindatum")
        self.superuser = User.objects.create_superuser("chef", password=PASSWORD)
        self.stronger = User.objects.create_user("stark", password=PASSWORD)
        group = AuthGroup.objects.create(name="Jugendleiter")
        group.permissions.add(Permission.objects.filter(content_type__app_label="members").first())
        self.stronger.groups.add(group)

    def test_a_view_only_manager_looks_at_a_superuser(self):
        r = self.client.get(self.user_path(self.superuser), **self.auth(self.viewer))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["username"], "chef")
        self.assertTrue(r.json()["is_superuser"])

    def test_a_view_only_manager_looks_at_a_stronger_account(self):
        r = self.client.get(self.user_path(self.stronger), **self.auth(self.viewer))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual([g["name"] for g in r.json()["groups"]], ["Jugendleiter"])

    def test_looking_is_all_a_manager_may_do(self):
        headers = self.auth(self.editor)
        self.assertEqual(
            self.client.get(self.user_path(self.superuser), **headers).status_code, 200
        )
        r = self.client.patch(
            self.user_path(self.superuser),
            data={"username": "x"},
            content_type="application/json",
            **headers,
        )
        self.assertEqual(r.status_code, 403, r.content)
        self.assertEqual(r.json()["detail"], str(SUPERUSER_ACCOUNT))
        self.superuser.refresh_from_db()
        self.assertEqual(self.superuser.username, "chef")


class NewAccountTestCase(LogindataParityTestCase):
    def test_a_new_account_inherits_the_requirement(self):
        creator = manager("verwaltung", "view_logindatum", "add_logindatum", "change_logindatum")
        r = self.client.post(
            "/api/logindata/users",
            data={"username": "neu", "password1": PASSWORD, "password2": PASSWORD},
            content_type="application/json",
            **self.auth(creator),
        )
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["two_factor_requirement"], INHERIT)
        self.assertEqual(two_factor.own_requirement(User.objects.get(username="neu")), INHERIT)


@local_login
@mandatory
class OldSessionAtTheFrontendTestCase(TestCase):
    """A session from before the duty, at the frontend's authorization request."""

    redirect_uri = "http://localhost:5173/callback"

    def setUp(self):
        self.user = User.objects.create_user("pflicht", password=PASSWORD, is_staff=True)
        call_command(
            "ensure_frontend_oauth_app",
            "--client-id",
            settings.FRONTEND_OAUTH_CLIENT_ID,
            "--redirect-uri",
            self.redirect_uri,
            stdout=StringIO(),
        )
        verifier = "v" * 64
        challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
            .rstrip(b"=")
            .decode()
        )
        self.authorize = "/de/o/authorize/?" + urlencode(
            {
                "response_type": "code",
                "client_id": settings.FRONTEND_OAUTH_CLIENT_ID,
                "redirect_uri": self.redirect_uri,
                "scope": "profile email",
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "state": "xyz",
            }
        )
        self.client.force_login(self.user, backend="django.contrib.auth.backends.ModelBackend")

    def test_the_sign_in_ends_the_session(self):
        r = self.client.get(self.authorize)
        self.assertEqual(r.status_code, 302)
        login = urlsplit(r["Location"])
        self.assertEqual(login.path, settings.LOGIN_URL)
        # The login leads back to the request, through the forced setup.
        self.assertEqual(parse_qs(login.query)["next"], [self.authorize])
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertFalse(Grant.objects.exists())
        self.assertFalse(AccessToken.objects.exists())
        # Signed out now: no loop, the login page itself is served.
        self.assertEqual(self.client.get(settings.LOGIN_URL).status_code, 200)

    def test_a_session_with_a_factor_gets_its_code(self):
        add_totp(self.user)
        r = self.client.get(self.authorize)
        self.assertEqual(r.status_code, 302)
        callback = urlsplit(r["Location"])
        self.assertEqual(
            "{}://{}{}".format(callback.scheme, callback.netloc, callback.path), self.redirect_uri
        )
        self.assertEqual(Grant.objects.get().code, parse_qs(callback.query)["code"][0])
        self.assertIn("_auth_user_id", self.client.session)

    @override_settings(OIDC_ENABLED=True)
    def test_nothing_happens_where_the_identity_provider_signs_in(self):
        self.client.get(self.authorize)
        self.assertIn("_auth_user_id", self.client.session)
