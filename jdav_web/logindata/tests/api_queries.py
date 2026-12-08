"""Query-count tests for the logindata administration lists.

Each test reads a list for some rows, triples the rows and checks that the
number of queries stays the same.
"""

import datetime
import uuid

from django.contrib.auth.models import Permission
from django.contrib.auth.models import User
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from logindata.models import AuthGroup
from members.models import DIVERSE
from members.models import Member
from oauth2_provider.models import get_access_token_model
from oauth2_provider.models import get_application_model

from .api_admin import grant

Application = get_application_model()
AccessToken = get_access_token_model()


class LogindataQueryCountTestCase(TestCase):
    def setUp(self):
        self.application = Application.objects.create(
            name="logindata-client",
            client_type=Application.CLIENT_CONFIDENTIAL,
            authorization_grant_type=Application.GRANT_PASSWORD,
            client_secret="test-secret",
        )
        self.admin = grant(
            User.objects.create_user("qcadmin", password="secret", is_staff=True),
            "logindata.view_logindatum",
            "logindata.view_authgroup",
        )
        self.counter = 0
        self.perms = list(Permission.objects.all()[:3])

    def count(self, url):
        token = AccessToken.objects.create(
            user=self.admin,
            application=self.application,
            token="tok-{}".format(uuid.uuid4().hex[:12]),
            expires=timezone.now() + datetime.timedelta(days=1),
            scope="read write kompass-api",
        )
        with CaptureQueriesContext(connection) as ctx:
            r = self.client.get(url, HTTP_AUTHORIZATION="Bearer {}".format(token.token))
        self.assertEqual(r.status_code, 200, r.content)
        return len(ctx.captured_queries), r.json()

    def assertConstantQueries(self, url, make_rows, rows=3):
        make_rows(rows)
        self.count(url)
        few, _ = self.count(url)
        make_rows(2 * rows)
        many, body = self.count(url)
        self.assertEqual(few, many, "{}: {} queries, then {}".format(url, few, many))
        return body

    def make_user(self, confirmed=True):
        self.counter += 1
        user = User.objects.create_user("qc{}".format(self.counter), password="secret")
        Member.all_objects.create(
            prename="Q{}".format(self.counter),
            lastname="Test",
            email="qc{}@example.org".format(self.counter),
            gender=DIVERSE,
            confirmed=confirmed,
            user=user,
        )
        return user

    def make_group(self):
        self.counter += 1
        group = AuthGroup.objects.create(name="QC {}".format(self.counter))
        group.permissions.set(self.perms)
        return group

    def test_list_users(self):
        def make_rows(n):
            for i in range(n):
                self.make_user(confirmed=bool(i % 2)).groups.add(self.make_group())

        body = self.assertConstantQueries("/api/logindata/users", make_rows)
        named = [row for row in body if row["username"].startswith("qc") and row["groups"]]
        self.assertEqual(len(named), 9)
        # An unconfirmed member is still named.
        self.assertTrue(all(row["member_name"] for row in named))

    def test_list_permission_groups(self):
        def make_rows(n):
            for _ in range(n):
                group = self.make_group()
                for _ in range(2):
                    self.make_user().groups.add(group)

        body = self.assertConstantQueries("/api/logindata/permission-groups", make_rows)
        body = [row for row in body if row["name"].startswith("QC ")]
        self.assertEqual(len(body), 9)
        for row in body:
            self.assertEqual((row["permission_count"], row["user_count"]), (3, 2))

    def test_user_detail(self):
        user = self.make_user()

        def make_rows(n):
            for _ in range(n):
                group = self.make_group()
                user.groups.add(group)
                self.make_user().groups.add(group)

        body = self.assertConstantQueries("/api/logindata/users/{}".format(user.pk), make_rows)
        self.assertEqual(len(body["groups"]), 9)
        for group in body["groups"]:
            self.assertEqual((group["permission_count"], group["user_count"]), (3, 2))
