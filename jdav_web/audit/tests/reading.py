from unittest import mock

from audit import reads
from audit.models import AuditEntry
from contrib.testing import ApiTestMixin
from contrib.testing import make_member_user
from django.contrib.auth.models import Group
from django.contrib.auth.models import User
from django.db import connection
from django.http import HttpResponse
from django.test import override_settings
from django.test import RequestFactory
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import resolve
from ninja.responses import Status


def get(path, **params):
    request = RequestFactory().get(path, params)
    request.resolver_match = resolve(path)
    return request


class RecordTestCase(TestCase):
    def recorded(self, request, result, status=200, response=None):
        reads.record(request, reads._body(result), response or HttpResponse(status=status))
        return AuditEntry.objects.order_by("-id").first()

    def test_one_object(self):
        group = Group.objects.create(name="Gelesen")
        entry = self.recorded(get("/api/ping"), group)
        self.assertEqual((entry.kind, entry.action), (AuditEntry.READ, "read"))
        self.assertEqual((entry.model, entry.object_id), ("auth.group", str(group.pk)))

    def test_a_list_records_the_ids_it_returned(self):
        groups = [Group.objects.create(name=n) for n in "ABC"]
        queryset = Group.objects.filter(name__in="ABC").order_by("pk")
        list(queryset)
        entry = self.recorded(get("/api/ping", q="x"), queryset)
        self.assertEqual(entry.action, "list")
        self.assertEqual(entry.data, {"ids": [g.pk for g in groups], "query": "q=x"})
        entry = self.recorded(get("/api/ping"), Status(200, list(queryset)))
        self.assertEqual(entry.data, {"ids": [g.pk for g in groups]})

    @override_settings(AUDIT_MAX_LIST_IDS=2)
    def test_a_long_list_records_its_count(self):
        for n in "ABC":
            Group.objects.create(name=n)
        entry = self.recorded(get("/api/ping"), list(Group.objects.filter(name__in="ABC")))
        self.assertEqual(entry.data, {"count": 3})

    def test_an_empty_list(self):
        queryset = Group.objects.none()
        list(queryset)
        entry = self.recorded(get("/api/ping"), queryset)
        self.assertEqual((entry.action, entry.model, entry.data), ("list", "", {"ids": []}))

    def test_anything_else_is_a_read_of_the_object_in_the_path(self):
        entry = self.recorded(get("/api/members/7"), (200, {"name": "x"}))
        self.assertEqual(
            (entry.action, entry.model, entry.object_id), ("read", "members.member", "7")
        )
        entry = self.recorded(get("/api/ping"), Group.objects.all())
        self.assertEqual((entry.action, entry.model), ("read", ""))

    def test_downloads(self):
        response = HttpResponse()
        response["Content-Disposition"] = 'attachment; filename="Liste.xlsx"'
        entry = self.recorded(get("/api/members/7"), response, response=response)
        self.assertEqual((entry.kind, entry.action), (AuditEntry.EVENT, "export.downloaded"))
        self.assertEqual((entry.object_id, entry.data), ("7", {"file": "Liste.xlsx"}))
        # A response that is no file is not recorded.
        before = AuditEntry.objects.count()
        self.recorded(get("/api/ping"), HttpResponse())
        self.assertEqual(AuditEntry.objects.count(), before)

    def test_writes_and_failures_are_not_reads(self):
        request = RequestFactory().post("/api/ping")
        self.recorded(request, Group(name="x"))
        self.recorded(get("/api/ping"), Group(name="x"), status=404)
        self.assertFalse(AuditEntry.objects.exists())


class ApiReadTestCase(ApiTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.user = User.objects.create_superuser("auditor", password="x")
        cls.members = [make_member_user(f"lese{i}")[1] for i in range(3)]

    def test_list_and_detail(self):
        headers = self.auth(self.user)
        self.assertEqual(self.client.get("/api/members/", **headers).status_code, 200)
        listed = AuditEntry.objects.get(action="list")
        self.assertEqual((listed.model, listed.actor_id), ("members.member", self.user.pk))
        self.assertEqual(sorted(listed.data["ids"]), sorted(m.pk for m in self.members))
        member = self.members[0]
        self.client.get(f"/api/members/{member.pk}", **headers)
        read = AuditEntry.objects.get(action="read")
        self.assertEqual(
            (read.model, read.object_id, read.path),
            ("members.member", str(member.pk), f"GET /api/members/{member.pk}"),
        )

    def count(self, url):
        headers = self.auth(self.user)
        self.client.get(url, **headers)
        with CaptureQueriesContext(connection) as queries:
            self.client.get(url, **headers)
        return len(queries.captured_queries)

    def test_a_read_costs_one_insert_whatever_the_rows(self):
        """The performance contract: one INSERT per request, nothing per row."""
        with mock.patch.object(reads, "record"):
            without = self.count("/api/members/")
        few = self.count("/api/members/")
        for i in range(6):
            make_member_user(f"mehr{i}")
        many = self.count("/api/members/")
        self.assertEqual(few, without + 1)
        self.assertEqual(many, few)


class PublicWebsiteTestCase(TestCase):
    def test_the_public_website_is_not_recorded(self):
        reads.record(get("/api/ping"), None, HttpResponse())
        request = RequestFactory().get("/api/startpage/public/sections/x")
        reads.record(request, None, HttpResponse())
        self.assertEqual(AuditEntry.objects.count(), 1)
