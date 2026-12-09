import datetime
from importlib import import_module

from audit.models import AuditEntry
from contrib.testing import ApiTestMixin
from contrib.testing import grant_permissions
from contrib.testing import make_member_user
from django.apps import apps
from django.contrib.admin.models import ADDITION
from django.contrib.admin.models import CHANGE
from django.contrib.admin.models import LogEntry
from django.contrib.auth.models import User
from django.contrib.contenttypes.models import ContentType
from django.test import TestCase
from django.utils import timezone
from finance.models import Statement
from mailer.models import Message
from members.models import Member


def entry(**fields):
    defaults = {"kind": AuditEntry.WRITE, "action": "update", "ip": "10.1.1.1", "client": "session"}
    return AuditEntry.objects.create(**{**defaults, **fields})


class AuditApiTestCase(ApiTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.auditor = grant_permissions(
            User.objects.create_user("pruefer", password="x", is_staff=True),
            "audit.view_auditentry",
        )
        cls.editor, cls.editor_member = make_member_user("editor")
        cls.editor = grant_permissions(cls.editor, "members.change_global_member")
        cls.nobody = User.objects.create_user("niemand", password="x", is_staff=True)
        cls.member = Member.objects.create(
            prename="Hans",
            lastname="Verlauf",
            birth_date=datetime.date(2000, 1, 1),
            email="h@example.org",
            gender=0,
        )

    def get(self, url, user, **params):
        return self.client.get(url, params, **self.auth(user))

    def test_only_auditors_read_the_log(self):
        first = entry(model="members.member", object_id="1", actor_id=self.editor.pk)
        entry(
            kind=AuditEntry.READ,
            action="list",
            timestamp=timezone.now() - datetime.timedelta(days=3),
        )
        entry(action="auth.login", kind=AuditEntry.EVENT, request_id="r1")
        self.assertEqual(self.get("/api/audit/entries", self.nobody).status_code, 403)
        r = self.get("/api/audit/entries", self.auditor, limit=1)
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["more"])
        self.assertEqual(len(r.json()["items"]), 1)
        filters = {
            "model": "members.member",
            "object_id": "1",
            "actor": self.editor.pk,
            "action": "update",
            "kind": "write",
            "since": (timezone.now() - datetime.timedelta(days=1)).isoformat(),
            "until": (timezone.now() + datetime.timedelta(days=1)).isoformat(),
        }
        items = self.get("/api/audit/entries", self.auditor, **filters).json()["items"]
        self.assertEqual([i["id"] for i in items], [first.pk])
        self.assertEqual(items[0]["ip"], "10.1.1.1")
        items = self.get("/api/audit/entries", self.auditor, request_id="r1").json()["items"]
        self.assertEqual([i["action"] for i in items], ["auth.login"])

    def test_the_history_of_an_object(self):
        key = {"model": "members.member", "object_id": str(self.member.pk)}
        entry(**key)
        entry(kind=AuditEntry.READ, action="read", **key)
        url = f"/api/audit/history/members.member/{self.member.pk}"
        self.assertEqual(self.get(url, self.nobody).status_code, 403)
        # An editor sees the changes, but not the reads, nor where they came from.
        items = self.get(url, self.editor).json()["items"]
        self.assertEqual([(i["kind"], i["ip"], i["client"]) for i in items], [("write", None, "")])
        items = self.get(url, self.auditor).json()["items"]
        self.assertEqual([i["kind"] for i in items], ["read", "write"])

    def test_history_of_unknown_objects(self):
        for url in [
            "/api/audit/history/auth.user/1",
            "/api/audit/history/members.member/x",
            "/api/audit/history/members.member/999999",
        ]:
            with self.subTest(url=url):
                self.assertEqual(self.get(url, self.auditor).status_code, 404)

    def test_history_guards_of_statements_and_messages(self):
        statement = Statement.objects.create(short_description="S", created_by=self.editor_member)
        message = Message.objects.create(subject="M", content="c", created_by=self.editor_member)
        owner = self.editor
        self.assertEqual(
            self.get(f"/api/audit/history/finance.statement/{statement.pk}", owner).status_code, 200
        )
        self.assertEqual(
            self.get(f"/api/audit/history/mailer.message/{message.pk}", self.nobody).status_code,
            403,
        )
        self.assertEqual(
            self.get(f"/api/audit/history/mailer.message/{message.pk}", self.auditor).status_code,
            200,
        )

    def test_actions(self):
        actions = {a["name"]: a for a in self.get("/api/audit/actions", self.nobody).json()}
        self.assertEqual(actions["list"]["kind"], "read")
        self.assertEqual(actions["create"]["kind"], "write")
        self.assertEqual(actions["member.echo_requested"]["kind"], "event")

    def test_capability(self):
        self.assertTrue(
            self.get("/api/members/me", self.auditor).json()["capabilities"]["view_audit"]
        )
        self.assertFalse(
            self.get("/api/members/me", self.nobody).json()["capabilities"]["view_audit"]
        )

    def test_no_route_changes_an_entry(self):
        target = entry()
        for method in ("post", "put", "patch", "delete"):
            r = getattr(self.client, method)(
                f"/api/audit/entries/{target.pk}", **self.auth(self.auditor)
            )
            self.assertIn(r.status_code, (404, 405))
        self.assertTrue(AuditEntry.objects.filter(pk=target.pk).exists())


class ImportAdminLogTestCase(TestCase):
    def test_forwards_and_back(self):
        migration = import_module("audit.migrations.0003_import_admin_log")
        user = User.objects.create_user("altadmin", password="x")
        content_type = ContentType.objects.get_for_model(Member)
        LogEntry.objects.create(
            user=user,
            content_type=content_type,
            object_id="5",
            object_repr="Hans",
            action_flag=ADDITION,
        )
        LogEntry.objects.create(
            user=user,
            content_type=content_type,
            object_id="5",
            object_repr="Hans",
            action_flag=CHANGE,
            change_message='[{"changed": {"fields": ["Name"]}}]',
        )
        migration.BATCH = 1
        migration.import_admin_log(apps, None)
        imported = list(AuditEntry.objects.filter(client="admin").order_by("id"))
        self.assertEqual([e.action for e in imported], ["create", "update"])
        self.assertEqual((imported[0].model, imported[0].object_id), ("members.member", "5"))
        self.assertEqual((imported[1].actor_id, imported[1].actor_label), (user.pk, "altadmin"))
        self.assertEqual(imported[1].data, {"message": '[{"changed": {"fields": ["Name"]}}]'})
        migration.remove_imported(apps, None)
        self.assertFalse(AuditEntry.objects.filter(client="admin").exists())

    def test_without_the_admin_there_is_nothing_to_import(self):
        migration = import_module("audit.migrations.0003_import_admin_log")

        class NoAdmin:
            def get_model(self, app_label, model_name):
                raise LookupError

        migration.import_admin_log(NoAdmin(), None)
        self.assertFalse(AuditEntry.objects.exists())
