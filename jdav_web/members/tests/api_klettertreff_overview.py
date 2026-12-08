"""The Klettertreff overview (``KlettertreffAdmin.overview``) through the API."""

import datetime
import uuid

from django.conf import settings
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from members.models import DIVERSE
from members.models import Group
from members.models import Klettertreff
from members.models import KlettertreffAttendee
from members.models import Member
from oauth2_provider.models import get_access_token_model

from .api import Application
from .api import grant
from .api import make_member_user

AccessToken = get_access_token_model()

URL = "/api/members/klettertreff/overview"


class KlettertreffOverviewApiTestCase(TestCase):
    def setUp(self):
        self.application = Application.objects.create(
            name="overview-client",
            client_type=Application.CLIENT_CONFIDENTIAL,
            authorization_grant_type=Application.GRANT_PASSWORD,
            client_secret="test-secret",
        )
        viewer, _ = make_member_user("viewer")
        self.viewer = grant(viewer, "view_klettertreff")
        self.plain_user, self.plain_member = make_member_user("plain")
        self.group = Group.objects.create(name="Kletterkids")
        self.other_group = Group.objects.create(name="Boulderbande")
        youth_leaders = Group.objects.get(name=settings.YOUTH_LEADER_GROUP)

        self.lena = self._member("Lena", "Leiterin", youth_leaders)
        self.anna = self._member("Anna", "Ast", self.group)
        self.bert = self._member("Bert", "Berg", self.group)
        self.cora = self._member("Cora", "Crux", self.other_group)

        self.early = self._klettertreff(datetime.date(2026, 3, 1), "Halle")
        self.late = self._klettertreff(datetime.date(2026, 3, 8), "Fels")
        self.unselected = self._klettertreff(datetime.date(2026, 3, 15), "Wand")
        self.early.jugendleiter.add(self.lena)
        self.unselected.jugendleiter.add(self.lena)
        for member, klettertreff in (
            (self.anna, self.early),
            (self.anna, self.late),
            (self.bert, self.late),
            (self.cora, self.early),
            (self.bert, self.unselected),
        ):
            KlettertreffAttendee.objects.create(member=member, klettertreff=klettertreff)

    def _member(self, prename, lastname, group):
        member = Member.objects.create(
            prename=prename,
            lastname=lastname,
            birth_date=timezone.now().date(),
            email=settings.TEST_MAIL,
            gender=DIVERSE,
        )
        member.group.add(group)
        return member

    def _klettertreff(self, date, location):
        return Klettertreff.objects.create(date=date, location=location, group=self.group)

    def auth(self, user):
        token = AccessToken.objects.create(
            user=user,
            application=self.application,
            token="tok-{}-{}".format(user.username, uuid.uuid4().hex[:8]),
            expires=timezone.now() + datetime.timedelta(days=1),
            scope="read write kompass-api",
        )
        return {"HTTP_AUTHORIZATION": "Bearer {}".format(token.token)}

    def get(self, params, user=None):
        return self.client.get(URL, params, **self.auth(user or self.viewer))

    @staticmethod
    def marks(rows):
        return {row["member"]["name"]: row["klettertreff_ids"] for row in rows}

    def test_refused_without_view_permission(self):
        r = self.get({"ids": [self.early.pk]}, user=self.plain_user)
        self.assertEqual(r.status_code, 403)

    def test_ids_required(self):
        self.assertEqual(self.get({}).status_code, 422)

    def test_group_overview(self):
        r = self.get({"ids": [self.late.pk, self.early.pk], "group_id": self.group.pk})
        self.assertEqual(r.status_code, 200, r.content)
        body = r.json()
        # Columns oldest first, whatever order the ids came in.
        self.assertEqual(
            [(k["id"], k["location"]) for k in body["klettertreffs"]],
            [(self.early.pk, "Halle"), (self.late.pk, "Fels")],
        )
        self.assertEqual(self.marks(body["youth_leaders"]), {"Lena Leiterin": [self.early.pk]})
        # The group's members only; an unselected date doesn't count.
        self.assertEqual(
            self.marks(body["members"]),
            {"Anna Ast": [self.early.pk, self.late.pk], "Bert Berg": [self.late.pk]},
        )
        self.assertEqual(set(body["members"][0]["member"]), {"id", "name"})

    def test_without_group_every_member_is_listed(self):
        r = self.get({"ids": [self.early.pk]})
        self.assertEqual(r.status_code, 200, r.content)
        marks = self.marks(r.json()["members"])
        self.assertEqual(marks["Cora Crux"], [self.early.pk])
        self.assertEqual(marks["Bert Berg"], [])
        self.assertIn("Lena Leiterin", marks)
        self.assertIn("Plain Test", marks)

    def test_unknown_ids_skipped(self):
        r = self.get({"ids": [self.late.pk, 999999]})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual([k["id"] for k in r.json()["klettertreffs"]], [self.late.pk])

    def test_query_count_does_not_grow_with_people(self):
        def count():
            with CaptureQueriesContext(connection) as ctx:
                self.assertEqual(self.get({"ids": [self.early.pk, self.late.pk]}).status_code, 200)
            return len(ctx.captured_queries)

        before = count()
        for i in range(5):
            member = self._member(f"Neu{i}", "Mitglied", self.group)
            KlettertreffAttendee.objects.create(member=member, klettertreff=self.early)
            self.late.jugendleiter.add(member)
        self.assertEqual(count(), before)
