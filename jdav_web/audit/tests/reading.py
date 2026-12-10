import os
from unittest import mock

from audit import reads
from audit.models import AuditEntry
from contrib.testing import ApiTestMixin
from contrib.testing import make_member_user
from django.contrib.auth.models import Group
from django.contrib.auth.models import User
from django.db import connection
from django.db import InterfaceError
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
    def recorded(self, request, result, status=200, response=None, filters=frozenset()):
        response = response or HttpResponse(status=status)
        reads.record(request, reads._body(result), response, filters)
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
        entry = self.recorded(
            get("/api/ping", q="Olga", group="3"), queryset, filters={"q", "group"}
        )
        self.assertEqual(entry.action, "list")
        # The filters' names, not what was searched for.
        self.assertEqual(entry.data, {"ids": [g.pk for g in groups], "filters": ["group", "q"]})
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
        self.assertEqual((entry.action, entry.model, entry.data), ("list", "", {"count": 0}))

    def test_rows_naming_a_member_record_the_members(self):
        from members.models import NewMemberOnList

        member = make_member_user("teilnehmer")[1]
        row = NewMemberOnList(pk=99, member=member, object_id=1)
        entry = self.recorded(get("/api/members/7"), [row])
        self.assertEqual((entry.model, entry.object_id), ("members.member", "7"))
        self.assertEqual(entry.data, {"ids": [member.pk], "via": "members.newmemberonlist"})
        # Dicts and schemas: a member_id, or a member with an id.
        rows = [{"member_id": 3}, {"member": {"id": 4}}, mock.Mock(member_id=None, member=None)]
        rows[2].member = mock.Mock(id=5)
        entry = self.recorded(get("/api/ping"), rows)
        self.assertEqual((entry.model, entry.data), ("members.member", {"ids": [3, 4, 5]}))
        # Rows naming nobody known record their count.
        entry = self.recorded(get("/api/ping"), [{"name": "x"}, "y"])
        self.assertEqual((entry.model, entry.data), ("", {"count": 2}))

    def test_anything_else_is_a_read_of_the_object_in_the_path(self):
        entry = self.recorded(get("/api/members/7"), (200, {"name": "x"}))
        self.assertEqual(
            (entry.action, entry.model, entry.object_id), ("read", "members.member", "7")
        )
        entry = self.recorded(get("/api/ping"), Group.objects.all())
        self.assertEqual((entry.action, entry.model), ("read", ""))

    def test_downloads(self):
        response = HttpResponse()
        response["Content-Disposition"] = 'attachment; filename="Anmeldeformular_Olga.pdf"'
        entry = self.recorded(get("/api/members/7"), response, response=response)
        self.assertEqual((entry.kind, entry.action), (AuditEntry.EVENT, "export.downloaded"))
        # The route's name, not the file's (which holds a name).
        self.assertEqual(entry.object_id, "7")
        self.assertEqual(entry.data, {"document": resolve("/api/members/7").url_name})
        self.assertNotIn("Olga", str(entry.data))
        # Whatever the method: most documents are made by a POST, and shown inline.
        response["Content-Disposition"] = "inline; filename*=utf-8''Gr%C3%BC%C3%9Fe.pdf"
        post = RequestFactory().post("/api/members/7")
        post.resolver_match = resolve("/api/members/7")
        entry = self.recorded(post, response, response=response)
        self.assertEqual(entry.action, "export.downloaded")
        self.assertNotIn("Gr", str(entry.data))
        # Without a resolved route, nothing to name.
        self.assertEqual(reads.document(RequestFactory().get("/x")), "")
        # A response that is no file is not recorded.
        before = AuditEntry.objects.count()
        self.recorded(get("/api/ping"), HttpResponse())
        self.assertEqual(AuditEntry.objects.count(), before)

    def test_writes_and_failures_are_not_reads(self):
        request = RequestFactory().post("/api/ping")
        self.recorded(request, Group(name="x"))
        self.recorded(get("/api/ping"), Group(name="x"), status=404)
        self.assertFalse(AuditEntry.objects.exists())

    def test_no_query_values_are_stored(self):
        entry = self.recorded(get("/api/ping", key="geheim", q="x"), {"a": 1}, filters={"q", "key"})
        self.assertEqual(entry.data, {"filters": ["key", "q"]})

    def test_only_declared_filters_are_stored_capped(self):
        # A key the route does not declare is the client's: not kept.
        entry = self.recorded(get("/api/ping", **{"Olga Ötzi": "1", "q": "x"}), {}, filters={"q"})
        self.assertEqual(entry.data, {"filters": ["q"]})
        entry = self.recorded(get("/api/ping"), {}, filters={"q"})
        self.assertEqual(entry.data, {})
        many = {f"{i:02}" + "f" * 60: "1" for i in range(30)}
        entry = self.recorded(get("/api/ping", **many), {}, filters=set(many))
        self.assertEqual(len(entry.data["filters"]), reads.MAX_FILTERS)
        self.assertEqual(entry.data["filters"][0], ("00" + "f" * 60)[: reads.MAX_FILTER_LENGTH])


class DeniedTestCase(TestCase):
    def test_a_refusal_for_one_object_is_a_security_event(self):
        reads.denied(get("/api/members/7"), HttpResponse(status=403))
        # Not for a route about no object, nor for a 404.
        reads.denied(get("/api/ping"), HttpResponse(status=403))
        reads.denied(get("/api/members/8"), HttpResponse(status=404))
        entry = AuditEntry.objects.get()
        self.assertEqual(
            (entry.kind, entry.action, entry.model, entry.object_id),
            (AuditEntry.EVENT, "access.denied", "members.member", "7"),
        )


class RedactedPathTestCase(TestCase):
    def test_secret_path_parameters_are_redacted(self):
        from audit import context

        request = RequestFactory().get("/api/members/public/echo/abc123/")
        request.resolver_match = mock.Mock(kwargs={"key": "abc123", "member_id": 3})
        self.assertEqual(context.redacted_path(request), "/api/members/public/echo/***/")
        request.resolver_match = None
        self.assertEqual(context.redacted_path(request), "/api/members/public/echo/abc123/")
        # A protected file's path, which can hold a name.
        request = RequestFactory().get("/media/registration_forms/olga.pdf")
        request.resolver_match = mock.Mock(kwargs={"path": "registration_forms/olga.pdf"})
        self.assertEqual(context.redacted_path(request), "/media/***")
        scope = context.Scope()
        self.assertEqual(scope.path, "")

    def test_a_stored_path_has_no_key(self):
        import audit
        from audit import context

        request = RequestFactory().get("/api/members/7")
        request.resolver_match = resolve("/api/members/7")
        request.resolver_match.kwargs["echo_key"] = "7"
        # Not through a response's close(): that sends request_finished, which
        # closes the test's database connection on MySQL.
        with context.scope(request=request):
            audit.event("auth.logout", transactional=False)
        self.assertEqual(AuditEntry.objects.get().path, "GET /api/members/***")


class ReadBufferTestCase(TestCase):
    @override_settings(AUDIT_READ_BUFFER_SIZE=3, AUDIT_READ_BUFFER_SECONDS=60)
    def test_reads_are_written_in_batches(self):
        from audit import context

        buffer = context.ReadBuffer()
        with mock.patch.object(context.threading, "Thread") as thread:
            buffer.add([AuditEntry(kind=AuditEntry.READ, action="read")] * 1)
        # The first read of a process starts its timer.
        thread.assert_called_once_with(target=buffer.tick, name="audit-reads", daemon=True)
        thread.return_value.start.assert_called_once_with()
        buffer.flush_if_due()
        self.assertFalse(AuditEntry.objects.exists())
        buffer.add([AuditEntry(kind=AuditEntry.READ, action="read") for _ in range(2)])
        self.assertEqual(AuditEntry.objects.count(), 3)
        buffer.add([AuditEntry(kind=AuditEntry.READ, action="read")])
        with mock.patch.object(context.time, "monotonic", return_value=10**9):
            buffer.flush_if_due()
        self.assertEqual(AuditEntry.objects.count(), 4)
        buffer.flush()
        buffer.flush_if_due()

    @override_settings(AUDIT_READ_BUFFER_SIZE=3, AUDIT_READ_BUFFER_SECONDS=5)
    def test_the_timer_writes_what_a_quiet_worker_holds(self):
        from audit import context

        buffer = context.ReadBuffer()
        buffer.timer_pid = os.getpid()
        buffer.timer = mock.Mock()  # running
        buffer.add([AuditEntry(kind=AuditEntry.READ, action="read")])

        def later(seconds):
            self.assertEqual(seconds, 5)
            buffer.since -= seconds

        # One round of the timer; then the process "forks", which ends it.
        with (
            mock.patch.object(context.time, "sleep", side_effect=later),
            mock.patch.object(
                context.connections,
                "close_all",
                side_effect=lambda: setattr(buffer, "timer_pid", 0),
            ) as close_all,
        ):
            buffer.tick()
        close_all.assert_called_once_with()
        self.assertEqual(AuditEntry.objects.count(), 1)

    @override_settings(AUDIT_READ_BUFFER_SIZE=3, AUDIT_READ_BUFFER_SECONDS=5)
    def test_the_timer_survives_any_error(self):
        from audit import context

        buffer = context.ReadBuffer()
        buffer.timer_pid = os.getpid()
        rounds = iter([InterfaceError("gone"), RuntimeError("odd"), None])

        def flush_if_due():
            error = next(rounds)
            if error is None:
                # The third round; then the process "forks", which ends it.
                buffer.timer_pid = 0
            else:
                raise error

        with (
            mock.patch.object(context.time, "sleep"),
            mock.patch.object(buffer, "flush_if_due", side_effect=flush_if_due),
            mock.patch.object(context.connections, "close_all") as close_all,
            self.assertLogs("audit.context", "ERROR") as logs,
        ):
            buffer.tick()
        self.assertEqual(close_all.call_count, 3)
        self.assertEqual(len(logs.records), 2)

    @override_settings(AUDIT_READ_BUFFER_SIZE=3, AUDIT_READ_BUFFER_SECONDS=60)
    def test_a_dead_timer_is_restarted(self):
        from audit import context

        buffer = context.ReadBuffer()
        buffer.timer_pid = os.getpid()
        buffer.timer = mock.Mock(**{"is_alive.return_value": False})
        with mock.patch.object(context.threading, "Thread") as thread:
            buffer.add([AuditEntry(kind=AuditEntry.READ, action="read")])
        thread.return_value.start.assert_called_once_with()
        self.assertIs(buffer.timer, thread.return_value)

    @override_settings(AUDIT_READ_BUFFER_SIZE=100)
    def test_a_celery_task_writes_its_reads_when_it_ends(self):
        from audit import capture
        from audit import context

        with mock.patch.object(context.threading, "Thread"):
            context.reads.add([AuditEntry(kind=AuditEntry.READ, action="read")])
        # Its worker child ends with os._exit, without exit hooks.
        capture.on_task_end(task_id="none")
        self.assertEqual(AuditEntry.objects.count(), 1)

    @override_settings(AUDIT_READ_BUFFER_SIZE=100)
    def test_a_request_with_reads_writes_nothing_itself(self):
        from audit import context

        group = Group.objects.create(name="Gepuffert")
        with (
            CaptureQueriesContext(connection) as queries,
            context.scope(),
            mock.patch.object(context.threading, "Thread"),
        ):
            reads.record(get("/api/ping"), group, HttpResponse())
        self.assertEqual(queries.captured_queries, [])
        self.assertFalse(AuditEntry.objects.exists())
        context.reads.flush()
        self.assertEqual(AuditEntry.objects.get().object_id, str(group.pk))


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

    def test_a_list_keeps_the_filters_the_route_declares(self):
        headers = self.auth(self.user)
        member = self.members[0]
        url = f"/api/members/trainings?member={member.pk}&Olga=1"
        self.assertEqual(self.client.get(url, **headers).status_code, 200)
        self.assertEqual(AuditEntry.objects.get().data["filters"], ["member"])

    def count(self, url):
        headers = self.auth(self.user)
        self.client.get(url, **headers)
        with CaptureQueriesContext(connection) as queries:
            self.client.get(url, **headers)
        return len(queries.captured_queries)

    def test_a_read_costs_one_insert_whatever_the_rows(self):
        """The performance contract: one INSERT per request, nothing per row
        (and with the read buffer of a deployment, none per request)."""
        with mock.patch.object(reads, "record"):
            without = self.count("/api/members/")
        few = self.count("/api/members/")
        for i in range(6):
            make_member_user(f"mehr{i}")
        many = self.count("/api/members/")
        self.assertEqual(few, without + 1)
        self.assertEqual(many, few)

    @override_settings(AUDIT_READ_BUFFER_SIZE=100)
    def test_with_the_read_buffer_a_read_costs_no_insert(self):
        """A deployment's default: the GET itself sends no INSERT at all."""
        from audit import context

        with mock.patch.object(context.threading, "Thread"):
            with mock.patch.object(reads, "record"):
                without = self.count("/api/members/")
            with CaptureQueriesContext(connection) as queries:
                self.client.get("/api/members/", **self.auth(self.user))
            self.assertEqual(self.count("/api/members/"), without)
        self.assertFalse([q for q in queries.captured_queries if q["sql"].startswith("INSERT")])
        # They come with the buffer's next write.
        self.assertFalse(AuditEntry.objects.filter(action="list").exists())
        context.reads.flush()
        self.assertEqual(AuditEntry.objects.filter(action="list").count(), 3)


class PublicWebsiteTestCase(TestCase):
    def test_the_public_website_is_not_recorded(self):
        reads.record(get("/api/ping"), None, HttpResponse())
        request = RequestFactory().get("/api/startpage/public/sections/x")
        reads.record(request, None, HttpResponse())
        self.assertEqual(AuditEntry.objects.count(), 1)
