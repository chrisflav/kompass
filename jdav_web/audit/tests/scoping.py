from io import StringIO
from types import SimpleNamespace
from unittest import mock

import audit
from audit import capture
from audit import context
from audit.middleware import AuditMiddleware
from audit.models import AuditEntry
from audit.testing import AuditTestMixin
from contrib.testing import ApiTestMixin
from django.contrib.auth.models import AnonymousUser
from django.contrib.auth.models import User
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import connection
from django.db import DatabaseError
from django.test import RequestFactory
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils.functional import SimpleLazyObject
from logindata.models import PersonalAccessToken
from members.models import Group as MemberGroup
from oauth2_provider.models import get_access_token_model


def inserts(queries):
    return [q for q in queries if q["sql"].startswith("INSERT") and "audit_auditentry" in q["sql"]]


class ScopeTestCase(AuditTestMixin, ApiTestMixin, TestCase):
    def test_a_scope_writes_its_entries_in_one_insert(self):
        with CaptureQueriesContext(connection) as queries:
            with context.scope(actor="command:test") as scope:
                with self.captureOnCommitCallbacks(execute=True):
                    # Member groups: a permission group would also be
                    # imported into a role (access.sync), two entries more.
                    MemberGroup.objects.create(name="Eins")
                    MemberGroup.objects.create(name="Zwei")
                    audit.event("auth.logout", transactional=False)
                self.assertEqual(len(scope.entries), 3)
        self.assertEqual(len(inserts(queries.captured_queries)), 1)
        entries = list(AuditEntry.objects.filter(request_id=scope.request_id))
        self.assertEqual(len(entries), 3)
        self.assertEqual({e.actor_label for e in entries}, {"command:test"})

    def test_a_long_scope_writes_as_it_goes(self):
        with mock.patch.object(context, "FLUSH_SIZE", 2):
            with context.scope() as scope:
                for _ in range(3):
                    audit.event("auth.logout", transactional=False)
                self.assertEqual(len(scope.entries), 1)
        self.assertEqual(AuditEntry.objects.filter(request_id=scope.request_id).count(), 3)

    def test_an_entry_after_its_scope_is_written_at_once(self):
        with context.scope() as scope:
            pass
        scope.add(AuditEntry(kind=AuditEntry.EVENT, action="auth.logout"))
        self.assertTrue(AuditEntry.objects.filter(request_id=scope.request_id).exists())

    def test_without_a_scope_an_entry_is_written_at_once(self):
        audit.event("auth.logout", actor="system", transactional=False)
        self.assertEqual(AuditEntry.objects.get().actor_label, "system")

    def test_a_failed_write_is_logged(self):
        with mock.patch.object(AuditEntry.objects, "bulk_create", side_effect=DatabaseError):
            with self.assertLogs("audit.context", "ERROR"):
                context.write([AuditEntry(kind=AuditEntry.EVENT, action="auth.logout")])

    def test_suspended(self):
        with context.suspend():
            self.assertTrue(context.suspended())
            audit.event("auth.logout", transactional=False)
        self.assertFalse(context.suspended())
        self.assertFalse(AuditEntry.objects.exists())

    def test_unknown_events_are_refused(self):
        with self.assertRaises(ValueError):
            audit.event("member.teleported")

    def test_request_details(self):
        user = User.objects.create_user("reader", password="x", is_staff=True)
        request = RequestFactory().get("/api/x", HTTP_USER_AGENT="Browser", REMOTE_ADDR="10.0.0.1")
        request.user = user
        with context.scope(request=request) as scope:
            audit.event("auth.logout", transactional=False)
        entry = AuditEntry.objects.get()
        self.assertEqual(entry.actor_id, user.pk)
        self.assertEqual(entry.actor_label, "reader")
        self.assertEqual(entry.client, "session")
        self.assertEqual(
            (entry.ip, entry.user_agent, entry.path), ("10.0.0.1", "Browser", "GET /api/x")
        )
        self.assertEqual(entry.request_id, scope.request_id)

    def test_actors_of_requests(self):
        request = RequestFactory().get("/")
        self.assertIsNone(context._resolved_user(request))
        request.user = SimpleLazyObject(lambda: AnonymousUser())
        # Not looked at yet: not loaded for the trail.
        self.assertIsNone(context._resolved_user(request))
        request.user._setup()
        self.assertIsNone(context._resolved_user(request))

    def test_clients(self):
        user = User.objects.create_user("client", password="x")
        request = RequestFactory().get("/")
        self.assertEqual(context.client_of(request, None), "")
        self.auth(user)
        request.access_token = get_access_token_model().objects.get(user=user)
        self.assertEqual(context.client_of(request, user), f"oauth:{self.application.client_id}")
        request.access_token.application = None
        self.assertEqual(context.client_of(request, user), "oauth")
        request.personal_token = PersonalAccessToken(pk=7)
        self.assertEqual(context.client_of(request, user), "token:7")

    def test_a_request_that_raises_still_writes_its_entries(self):
        def fail(request):
            audit.event("auth.logout", transactional=False)
            raise RuntimeError

        with self.assertRaises(RuntimeError):
            AuditMiddleware(fail)(RequestFactory().get("/"))
        self.assertTrue(AuditEntry.objects.exists())

    def test_a_request_answers_with_its_id(self):
        user = User.objects.create_user("caller", password="x", is_staff=True)
        response = self.client.get("/api/ping", **self.auth(user))
        self.assertEqual(len(response["X-Request-ID"]), 32)


class CommandScopeTestCase(TestCase):
    class Command(BaseCommand):
        def handle(self, *args, **options):
            audit.event("auth.logout", transactional=False)

    def run_named(self, name):
        command = self.Command(stdout=StringIO())
        with mock.patch.object(type(command), "__module__", f"x.management.commands.{name}"):
            call_command(command)

    def test_commands(self):
        self.run_named("import_members")
        self.assertEqual(AuditEntry.objects.get().actor_label, "command:import_members")
        self.run_named("run_lmtp")
        self.assertEqual(AuditEntry.objects.filter(actor_label="").count(), 1)
        self.run_named("migrate")
        self.assertEqual(AuditEntry.objects.count(), 2)


class TaskScopeTestCase(TestCase):
    def test_a_task_run_is_one_scope(self):
        task = mock.Mock(request=SimpleNamespace())
        task.name = "members.tasks.ask"
        capture.on_task_start(task_id="1", task=task)
        audit.event("auth.logout", transactional=False)
        self.assertFalse(AuditEntry.objects.exists())
        capture.on_task_end(task_id="1")
        capture.on_task_end(task_id="unknown")
        self.assertEqual(AuditEntry.objects.get().actor_label, "task:members.tasks.ask")

    def run_task(self, name, request=None):
        task = mock.Mock(request=request or SimpleNamespace())
        task.name = name
        capture.on_task_start(task_id=name, task=task)
        audit.event("auth.logout", transactional=False)
        capture.on_task_end(task_id=name)
        return AuditEntry.objects.latest("id")

    def test_a_task_queued_from_a_request_acts_for_its_user(self):
        user = User.objects.create_user("starter", password="x")
        request = RequestFactory().get("/")
        request.user = user
        headers = {}
        capture.on_task_publish(headers=headers)
        self.assertEqual(headers, {})
        with context.scope(request=request) as outer:
            capture.on_task_publish(headers=headers)
            capture.on_task_publish(headers=None)
        origin = {"actor_id": user.pk, "actor_label": "starter", "request_id": outer.request_id}
        self.assertEqual(headers, {capture.ORIGIN_HEADER: origin})
        entry = self.run_task("x.queued", SimpleNamespace(**headers))
        self.assertEqual(
            (entry.actor_id, entry.actor_label, entry.client, entry.request_id),
            (user.pk, "starter", "task:x.queued", outer.request_id),
        )

    def test_an_eager_task_takes_the_scope_it_runs_in(self):
        with context.scope(actor="command:import") as outer:
            task = mock.Mock(request=SimpleNamespace())
            task.name = "x.eager"
            capture.on_task_start(task_id="e", task=task)
            # A task started from the task passes the same origin on.
            self.assertEqual(capture.origin()["request_id"], outer.request_id)
            audit.event("auth.logout", transactional=False)
            capture.on_task_end(task_id="e")
        entry = AuditEntry.objects.get()
        self.assertEqual((entry.actor_id, entry.actor_label), (None, "command:import"))
        anonymous = RequestFactory().get("/")
        with context.scope(request=anonymous):
            self.assertIsNone(capture.origin())


class AuthSignalTestCase(AuditTestMixin, TestCase):
    def test_login_logout_and_failure(self):
        User.objects.create_user("signer", password="right")
        with self.recorded() as entries:
            self.assertTrue(self.client.login(username="signer", password="right"))
            self.client.logout()
            self.assertFalse(self.client.login(username="eva@example.org", password="wrong"))
            capture.on_logout(sender=None, request=None, user=None)
        self.assertEqual(
            [(e.action, e.actor_label) for e in entries],
            [("auth.login", "signer"), ("auth.logout", "signer"), ("auth.login_failed", "")],
        )
        # Not the name tried (an address, or a password in the wrong field).
        failed = entries[2]
        self.assertEqual((failed.actor_id, failed.data), (None, {}))
        self.assertNotStored(failed, "eva@example.org")

    def test_oauth_authorisation_and_tokens(self):
        user = User.objects.create_user("oauth", password="x")
        application = mock.Mock(client_id="spa")
        with self.recorded() as entries:
            capture.on_app_authorized(None, None, mock.Mock(user=user, application=application))
            capture.on_app_authorized(None, None, mock.Mock(user=user, application=None))
            capture.on_app_authorized(None, None, mock.Mock(user=None))
            grant = mock.Mock(user=user, application=application)
            capture.on_grant(None, grant, created=True)
            capture.on_grant(None, grant, created=False)
            capture.on_grant(None, grant, created=True, raw=True)
        self.assertEqual(
            [(e.action, e.object_id, e.actor_label, e.data) for e in entries],
            [
                ("auth.oauth_token_issued", str(user.pk), "oauth", {"client": "spa"}),
                ("auth.oauth_token_issued", str(user.pk), "oauth", {"client": ""}),
                ("auth.oauth_authorized", str(user.pk), "oauth", {"client": "spa"}),
            ],
        )
