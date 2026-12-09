"""The Klettertreff overview (``KlettertreffAdmin.overview``) through the API."""

import datetime

from contrib.testing import ApiTestMixin
from contrib.testing import hybridmethod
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

from .api import grant
from .api import make_member_user

AccessToken = get_access_token_model()

URL = "/api/members/klettertreff/overview"


class KlettertreffOverviewApiTestCase(ApiTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        viewer, _ = make_member_user("viewer")
        cls.viewer = grant(viewer, "view_klettertreff")
        cls.plain_user, cls.plain_member = make_member_user("plain")
        cls.group = Group.objects.create(name="Kletterkids")
        cls.other_group = Group.objects.create(name="Boulderbande")
        youth_leaders = Group.objects.get(name=settings.YOUTH_LEADER_GROUP)
        cls.lena = cls._member("Lena", "Leiterin", youth_leaders)
        cls.anna = cls._member("Anna", "Ast", cls.group)
        cls.bert = cls._member("Bert", "Berg", cls.group)
        cls.cora = cls._member("Cora", "Crux", cls.other_group)
        cls.early = cls._klettertreff(datetime.date(2026, 3, 1), "Halle")
        cls.late = cls._klettertreff(datetime.date(2026, 3, 8), "Fels")
        cls.unselected = cls._klettertreff(datetime.date(2026, 3, 15), "Wand")
        cls.early.jugendleiter.add(cls.lena)
        cls.unselected.jugendleiter.add(cls.lena)
        for member, klettertreff in (
            (cls.anna, cls.early),
            (cls.anna, cls.late),
            (cls.bert, cls.late),
            (cls.cora, cls.early),
            (cls.bert, cls.unselected),
        ):
            KlettertreffAttendee.objects.create(member=member, klettertreff=klettertreff)

    @hybridmethod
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

    @hybridmethod
    def _klettertreff(self, date, location):
        return Klettertreff.objects.create(date=date, location=location, group=self.group)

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
        # The first request of a test creates its token; not part of the count.
        self.auth(self.viewer)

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
