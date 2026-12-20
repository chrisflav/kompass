"""Anonymised personal access tokens: created read-only, refused everywhere but /api/anonymised/."""

import datetime
import uuid

from contrib.api.auth import ANONYMISED_APPLICATION_CODE
from contrib.api.auth import ANONYMISED_DISABLED_CODE
from contrib.api.auth import ANONYMISED_ONLY_CODE
from contrib.api.auth import ANONYMISED_READ_ONLY_CODE
from contrib.api.auth import user_for_token
from contrib.api.perms import Forbidden
from contrib.tests_api_gate import concrete
from contrib.tests_api_gate import kind
from contrib.tests_api_gate import operations
from django.conf import settings
from django.contrib.auth.models import Permission
from django.contrib.auth.models import User
from django.test import override_settings
from django.test import RequestFactory
from django.test import TestCase
from django.utils import timezone
from feedback.models import Feedback
from logindata.models import PersonalAccessToken
from members.models import DIVERSE
from members.models import Member
from oauth2_provider.models import get_access_token_model
from oauth2_provider.models import get_application_model

AccessToken = get_access_token_model()
Application = get_application_model()
TOKENS = "/api/logindata/tokens"
CATALOGUE = "/api/anonymised/catalogue"


def bearer(token):
    return {"HTTP_AUTHORIZATION": f"Bearer {token}"}


class AnonymisedTokenTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_superuser("owner", password="secret")
        member = Member.objects.create(
            prename="Olga",
            lastname="Owner",
            birth_date=datetime.date(1990, 1, 1),
            email="olga@example.org",
            gender=DIVERSE,
        )
        member.user = cls.owner
        member.save()
        cls.frontend = Application.objects.create(
            name="Kompass",
            client_id=settings.FRONTEND_OAUTH_CLIENT_ID,
            client_type=Application.CLIENT_PUBLIC,
            authorization_grant_type=Application.GRANT_AUTHORIZATION_CODE,
        )
        cls.third_party = Application.objects.create(
            name="Some app",
            client_type=Application.CLIENT_PUBLIC,
            authorization_grant_type=Application.GRANT_AUTHORIZATION_CODE,
        )

    def access_token(self, application=None, scope="read"):
        return AccessToken.objects.create(
            user=self.owner,
            application=application,
            token=f"tok-{uuid.uuid4().hex}",
            expires=timezone.now() + datetime.timedelta(days=1),
            scope=scope,
        )

    def personal(self, anonymised=True, read_only=True):
        token = self.access_token(scope="read" if read_only else "read write")
        PersonalAccessToken.objects.create(
            access_token=token, name="Agent", read_only=read_only, anonymised=anonymised
        )
        return token.token

    def session(self):
        return self.access_token(self.frontend, scope="profile email").token

    def call(self, method, path, token):
        return self.client.generic(
            method, concrete(path), "{}", content_type="application/json", **bearer(token)
        )

    def assertRefused(self, response, code):
        self.assertEqual(response.status_code, 403, response.content)
        self.assertEqual(response.json()["code"], code)


class AnonymisedRefusalTestCase(AnonymisedTokenTestCase):
    def routes(self):
        found = [
            (method, path)
            for method, path, operation in operations()
            if kind(operation) != "public" and not path.startswith("/api/anonymised/")
        ]
        self.assertGreater(len(found), 250)
        return found

    def test_every_authenticated_route_refuses_an_anonymised_token(self):
        token = self.personal()
        for method, path in self.routes():
            with self.subTest(route=f"{method} {path}"):
                code = ANONYMISED_ONLY_CODE if method == "GET" else ANONYMISED_READ_ONLY_CODE
                self.assertRefused(self.call(method, path, token), code)

    def test_the_feedback_form_and_signing_out_refuse_it(self):
        token = self.personal()
        r = self.client.post(
            "/api/feedback", {"message": "Hallo"}, content_type="application/json", **bearer(token)
        )
        self.assertRefused(r, ANONYMISED_READ_ONLY_CODE)
        self.assertFalse(Feedback.objects.exists())
        self.assertRefused(
            self.call("POST", "/api/logindata/logout", token), ANONYMISED_READ_ONLY_CODE
        )
        self.assertTrue(AccessToken.objects.filter(token=token).exists())

    def test_refused_without_a_request(self):
        token = self.personal()
        with self.assertRaises(Forbidden) as caught:
            user_for_token(token)
        self.assertEqual(caught.exception.code, ANONYMISED_ONLY_CODE)
        with self.assertRaises(Forbidden):
            user_for_token(token, require_access=True, allow_setup_pending=True)
        self.assertEqual(user_for_token(token, allow_anonymised=True), self.owner)

    def test_only_get_and_head_even_where_it_is_allowed(self):
        token = self.personal()
        factory = RequestFactory()
        for method in ("POST", "PUT", "PATCH", "DELETE", "OPTIONS"):
            with self.subTest(method=method):
                request = factory.generic(method, CATALOGUE)
                with self.assertRaises(Forbidden) as caught:
                    user_for_token(token, request, allow_anonymised=True)
                self.assertEqual(caught.exception.code, ANONYMISED_READ_ONLY_CODE)
        for method in ("GET", "HEAD"):
            request = factory.generic(method, CATALOGUE)
            self.assertEqual(user_for_token(token, request, allow_anonymised=True), self.owner)
            self.assertEqual(request.personal_token.name, "Agent")
        # /api/anonymised/ has only GET routes: Ninja refuses any other
        # method with 405, before it looks at the token. A response to HEAD
        # has no body.
        for method, body in (
            ("POST", b"Method not allowed"),
            ("HEAD", b""),
            ("OPTIONS", b"Method not allowed"),
        ):
            with self.subTest(method=method):
                r = self.call(method, CATALOGUE, token)
                self.assertEqual(r.status_code, 405)
                self.assertEqual(r.content, body)
                self.assertEqual(r.headers["Allow"], "GET")

    def test_an_ordinary_token_still_works_elsewhere(self):
        r = self.client.get("/api/members/me", **bearer(self.personal(anonymised=False)))
        self.assertEqual(r.status_code, 200, r.content)


@override_settings(API_ANONYMISED_ENABLED=True)
class AnonymisedBearerTestCase(AnonymisedTokenTestCase):
    def test_anonymised_ordinary_and_session_tokens_are_accepted(self):
        for token in (self.personal(), self.personal(anonymised=False), self.session()):
            with self.subTest(token=token):
                r = self.client.get(CATALOGUE, **bearer(token))
                self.assertEqual(r.status_code, 200, r.content)

    def test_a_third_party_application_is_refused_even_with_the_api_scope(self):
        token = self.access_token(self.third_party, scope="read write kompass-api").token
        # It reaches the ordinary API ...
        self.assertEqual(self.client.get("/api/members/me", **bearer(token)).status_code, 200)
        # ... but not the anonymised tables.
        self.assertRefused(self.client.get(CATALOGUE, **bearer(token)), ANONYMISED_APPLICATION_CODE)

    def test_a_token_without_application_and_personal_row_is_refused(self):
        token = self.access_token(scope="read kompass-api").token
        self.assertRefused(self.client.get(CATALOGUE, **bearer(token)), ANONYMISED_APPLICATION_CODE)

    @override_settings(API_ANONYMISED_ENABLED=False)
    def test_every_token_is_refused_while_switched_off(self):
        for token in (self.personal(), self.personal(anonymised=False), self.session()):
            with self.subTest(token=token):
                self.assertRefused(
                    self.client.get(CATALOGUE, **bearer(token)), ANONYMISED_DISABLED_CODE
                )
        for path in ("/api/anonymised/tables/klettertreff?year=2026", "/api/anonymised/feedback"):
            self.assertRefused(
                self.client.get(path, **bearer(self.personal())), ANONYMISED_DISABLED_CODE
            )

    def test_unknown_token(self):
        self.assertEqual(self.client.get(CATALOGUE, **bearer("nope")).status_code, 401)


class CreateAnonymisedTokenTestCase(AnonymisedTokenTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.creator = User.objects.create_user("creator", password="secret", is_staff=True)
        cls.creator.user_permissions.add(
            Permission.objects.get(codename="create_personalaccesstoken")
        )

    def create(self, user=None, **payload):
        token = AccessToken.objects.create(
            user=user or self.creator,
            application=self.frontend,
            token=f"session-{uuid.uuid4().hex}",
            expires=timezone.now() + datetime.timedelta(hours=1),
            scope="profile",
        )
        return self.client.post(
            TOKENS,
            {"name": "Agent", "days": 7, **payload},
            content_type="application/json",
            **bearer(token.token),
        )

    def options(self):
        return self.client.get(f"{TOKENS}/options", **bearer(self.session()))

    @override_settings(
        API_ANONYMISED_ENABLED=True, API_ANONYMISED_FEEDBACK_PROVIDERS=["Anthropic (Claude)"]
    )
    def test_created_always_read_only(self):
        r = self.create(anonymised=True, read_only=False)
        self.assertEqual(r.status_code, 201, r.content)
        self.assertTrue(r.json()["anonymised"])
        self.assertTrue(r.json()["read_only"])
        personal = PersonalAccessToken.objects.get()
        self.assertTrue(personal.anonymised)
        self.assertTrue(personal.read_only)
        self.assertEqual(personal.access_token.scope, "read")
        # The superuser's listing says which tokens are anonymised.
        listed = self.client.get(TOKENS, **bearer(self.session())).json()
        self.assertEqual([t["anonymised"] for t in listed], [True])
        self.assertEqual(
            self.options().json(),
            {"anonymised": True, "feedback_providers": ["Anthropic (Claude)"]},
        )

    def test_not_offered_while_switched_off(self):
        self.assertEqual(self.options().json(), {"anonymised": False, "feedback_providers": []})
        r = self.create(anonymised=True)
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn("anonymised", r.json()["errors"])
        self.assertFalse(PersonalAccessToken.objects.exists())

    def test_ordinary_tokens_are_not_anonymised(self):
        r = self.create(read_only=False)
        self.assertEqual(r.status_code, 201, r.content)
        self.assertFalse(r.json()["anonymised"])
        self.assertFalse(r.json()["read_only"])

    @override_settings(API_ANONYMISED_ENABLED=True)
    def test_needs_the_right_to_create_tokens(self):
        nobody = User.objects.create_user("nobody", password="secret", is_staff=True)
        self.assertEqual(self.create(nobody, anonymised=True).status_code, 403)
