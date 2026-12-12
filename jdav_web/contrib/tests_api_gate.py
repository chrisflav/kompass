"""Kompass access (``is_staff``) gates the authenticated API, as it gated the admin.

Every route that takes a bearer token refuses one whose account has no Kompass
access, whatever rights it holds; the routes without authentication stay open
to everyone. The routes are read from the API itself rather than listed by
hand, so a new one is covered the day it is added.
"""

import datetime
import re
import uuid

from contrib.api.auth import NO_ACCESS
from contrib.api.auth import NO_ACCESS_CODE
from contrib.api.auth import OAuth2Bearer
from contrib.api.auth import optional_bearer
from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone
from logindata.models import PersonalAccessToken
from members.models import DIVERSE
from members.models import Member
from oauth2_provider.models import get_access_token_model
from oauth2_provider.models import get_application_model

from jdav_web.api import api

AccessToken = get_access_token_model()
Application = get_application_model()

# Every route open without a token. Adding one is a decision about who may use
# it, so it has to be made here too.
PUBLIC = {
    "GET /api/ping",
    "GET /api/logindata/csrf",
    "GET /api/logindata/register",
    "POST /api/logindata/register",
    "POST /api/logindata/register/verify",
    "GET /api/ludwigsburgalpin/public/enums",
    "POST /api/ludwigsburgalpin/public/termine",
    "GET /api/mailer/public/unsubscribe",
    "POST /api/mailer/public/unsubscribe",
    "POST /api/mailer/public/unsubscribe/request",
    "GET /api/notify/public/opt-out",
    "POST /api/notify/public/opt-out",
    "GET /api/members/public/enums",
    "POST /api/members/public/register",
    "POST /api/members/public/register/verify",
    "POST /api/members/public/waiting-list",
    "GET /api/members/public/echo/{key}",
    "POST /api/members/public/echo/{key}",
    "POST /api/members/public/echo/{key}/prefill",
    "GET /api/members/public/invited-registration/{key}",
    "POST /api/members/public/invited-registration/{key}",
    "GET /api/members/public/registration-form/{key}",
    "GET /api/members/public/upload-registration-form/{key}",
    "POST /api/members/public/upload-registration-form/{key}",
    "POST /api/members/public/confirm-waiting/{key}",
    "GET /api/members/public/leave-waitinglist/{key}",
    "POST /api/members/public/leave-waitinglist/{key}",
    "GET /api/members/public/reject-invitation/{key}",
    "POST /api/members/public/reject-invitation/{key}",
    "GET /api/members/public/confirm-invitation/{key}",
    "POST /api/members/public/confirm-invitation/{key}",
    "POST /api/members/public/confirm-mail/{key}",
    "GET /api/members/public/dav-confirmation/{key}",
    "POST /api/members/public/dav-confirmation/{key}",
    "GET /api/members/public/excursion-registration/{key}",
    "POST /api/members/public/excursion-registration/{key}",
    "GET /api/startpage/public/site",
    "GET /api/startpage/public/content",
    "GET /api/startpage/public/navigation",
    "GET /api/startpage/public/index",
    "GET /api/startpage/public/aktuelles",
    "GET /api/startpage/public/berichte",
    "GET /api/startpage/public/faqs",
    "GET /api/startpage/public/groups",
    "GET /api/startpage/public/groups/{group_name}",
    "GET /api/startpage/public/timetable",
    "GET /api/startpage/public/sections",
    "GET /api/startpage/public/sections/{section_name}",
    "GET /api/startpage/public/sections/{section_name}/posts/{post_name}",
}

# Open to everyone, attributing the sender when a token comes along.
OPTIONAL_TOKEN = {"POST /api/feedback"}

# The only route a token without Kompass access may use.
WITHOUT_ACCESS = {"POST /api/logindata/logout"}


def operations():
    """``(method, path, operation)`` for every operation the API serves."""
    for bound in api._get_bound_routers():
        for path, view in bound.path_operations.items():
            parts = [p.strip("/") for p in (bound.prefix, path) if p.strip("/")]
            route = "/api/" + "/".join(parts) + ("/" if path.endswith("/") else "")
            for operation in view.operations:
                for method in operation.methods:
                    yield method, route, operation


def kind(operation):
    callbacks = operation.auth_callbacks
    if not callbacks:
        return "public"
    if callbacks == [optional_bearer]:
        return "optional"
    bearers = [c for c in callbacks if isinstance(c, OAuth2Bearer)]
    if any(b.allow_without_access for b in bearers):
        return "without_access"
    # A route that took no bearer token at all would have to be thought
    # through here, so none goes by unnoticed.
    assert bearers, operation
    return "gated"


def concrete(path):
    """The path with a value for each parameter; auth is decided before they are read."""
    return re.sub(r"\{[^}]+\}", "1", path)


class KompassAccessGateTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.application = Application.objects.create(
            name="test-client",
            client_type=Application.CLIENT_PUBLIC,
            authorization_grant_type=Application.GRANT_AUTHORIZATION_CODE,
        )
        # Every right there is, but no Kompass access: the admin let them in
        # no more than the API does now.
        cls.outsider = User.objects.create_user(
            "aussen", password="secret", is_superuser=True, is_staff=False
        )
        cls.staff = User.objects.create_superuser("innen", password="secret")
        # The material overviews are about one's own loans, so need a member.
        member = Member.objects.create(
            prename="Ina",
            lastname="Innen",
            birth_date=datetime.date(1990, 1, 1),
            email="ina@example.org",
            gender=DIVERSE,
        )
        member.user = cls.staff
        member.save()

    def token(self, user):
        return AccessToken.objects.create(
            user=user,
            application=self.application,
            token="tok-{}".format(uuid.uuid4().hex),
            expires=timezone.now() + datetime.timedelta(days=1),
            scope="read write kompass-api",
        )

    def headers(self, user):
        return {"HTTP_AUTHORIZATION": "Bearer {}".format(self.token(user).token)}

    def call(self, method, path, **headers):
        return self.client.generic(
            method, concrete(path), "{}", content_type="application/json", **headers
        )

    def assertNoAccess(self, response):
        self.assertEqual(response.status_code, 403, response.content)
        self.assertEqual(
            response.json(),
            {"detail": str(NO_ACCESS), "displayable": True, "code": NO_ACCESS_CODE},
        )

    def by_kind(self, wanted):
        return {
            "{} {}".format(method, path)
            for method, path, operation in operations()
            if kind(operation) == wanted
        }

    def test_the_open_routes_are_exactly_these(self):
        self.assertEqual(self.by_kind("public"), PUBLIC)
        self.assertEqual(self.by_kind("optional"), OPTIONAL_TOKEN)
        self.assertEqual(self.by_kind("without_access"), WITHOUT_ACCESS)

    def gated(self):
        gated = [(m, p) for m, p, operation in operations() if kind(operation) == "gated"]
        # Every router: members, finance, mailer, material, activities,
        # logindata, the CMS, Ludwigsburg Alpin, feedback.
        self.assertGreater(len(gated), 250)
        return gated

    def test_every_authenticated_route_refuses_an_account_without_kompass_access(self):
        headers = self.headers(self.outsider)
        for method, path in self.gated():
            with self.subTest(route="{} {}".format(method, path)):
                self.assertNoAccess(self.call(method, path, **headers))

    def test_staff_gets_through(self):
        headers = self.headers(self.staff)
        for path in (
            "/api/members/me",
            "/api/members/",
            "/api/members/excursions",
            "/api/finance/statements",
            "/api/finance/ledgers/",
            "/api/mailer/messages",
            "/api/material/mine",
            "/api/material/parts",
            "/api/ludwigsburgalpin/termine",
            "/api/startpage/posts",
            "/api/logindata/users",
            "/api/feedback",
        ):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path, **headers).status_code, 200)

    def test_staff_without_rights_still_reads_who_they_are(self):
        user = User.objects.create_user("schlicht", password="secret", is_staff=True)
        r = self.client.get("/api/members/me", **self.headers(user))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["is_staff"])

    def test_losing_kompass_access_ends_the_token_at_once(self):
        user = User.objects.create_user("bald-weg", password="secret", is_staff=True)
        headers = self.headers(user)
        self.assertEqual(self.client.get("/api/members/me", **headers).status_code, 200)
        user.is_staff = False
        user.save()
        self.assertNoAccess(self.client.get("/api/members/me", **headers))

    def test_a_personal_token_is_refused_too(self):
        access = self.token(self.outsider)
        PersonalAccessToken.objects.create(access_token=access, name="Skript")
        r = self.client.get("/api/members/me", HTTP_AUTHORIZATION="Bearer {}".format(access.token))
        self.assertNoAccess(r)

    def test_an_account_without_kompass_access_signs_out(self):
        access = self.token(self.outsider)
        r = self.client.post(
            "/api/logindata/logout", HTTP_AUTHORIZATION="Bearer {}".format(access.token)
        )
        self.assertEqual(r.status_code, 204, r.content)
        self.assertFalse(AccessToken.objects.filter(pk=access.pk).exists())

    def test_feedback_is_still_open_with_such_a_token(self):
        r = self.client.post(
            "/api/feedback",
            {"message": "Hallo"},
            content_type="application/json",
            **self.headers(self.outsider),
        )
        self.assertNotIn(r.status_code, (401, 403), r.content)

    def test_the_open_routes_answer_without_a_token(self):
        for route in sorted(PUBLIC):
            method, path = route.split(" ")
            with self.subTest(route=route):
                r = self.call(method, path)
                # A made-up key is not found or not valid, but never unauthorized.
                self.assertNotIn(r.status_code, (401, 403), r.content)
        self.assertEqual(self.client.get("/api/ping").json(), {"status": "ok"})
        self.assertEqual(self.client.get("/api/members/public/enums").status_code, 200)
        self.assertEqual(self.client.get("/api/startpage/public/site").status_code, 200)

    def test_an_anonymous_request_is_unauthorized_not_forbidden(self):
        # Every route that takes a token, in every router: the one check that
        # replaces a test of its own per router.
        for method, path in self.gated():
            with self.subTest(route="{} {}".format(method, path)):
                self.assertEqual(self.call(method, path).status_code, 401)

    def test_an_unknown_token_is_unauthorized(self):
        for method, path in self.gated():
            with self.subTest(route="{} {}".format(method, path)):
                r = self.call(method, path, HTTP_AUTHORIZATION="Bearer nope")
                self.assertEqual(r.status_code, 401)
