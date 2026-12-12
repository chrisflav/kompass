import datetime
import json
from importlib import import_module
from types import SimpleNamespace

from audit.models import AuditEntry
from audit.testing import AdminLogTableMixin
from audit.testing import AuditTestMixin
from contrib.testing import ApiTestMixin
from contrib.testing import grant_permissions
from contrib.testing import make_member_user
from django.apps import apps
from django.contrib.auth.models import User
from django.contrib.contenttypes.models import ContentType
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from django.utils import translation
from finance.models import Statement
from mailer.models import Message
from members.models import Member
from members.models import MemberUnconfirmedProxy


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
        self.assertEqual(
            [(i["kind"], i["ip"], i["client"], i["path"], i["request_id"]) for i in items],
            [("write", None, "", "", "")],
        )
        items = self.get(url, self.auditor).json()["items"]
        self.assertEqual([i["kind"] for i in items], ["read", "write"])

    def test_hidden_fields_are_left_out_of_the_history(self):
        """The names of fields the object's schema hides are hidden here too."""
        key = {"model": "members.member", "object_id": str(self.member.pk)}
        cases = {
            "good_conduct_certificate_presented_date": "members.may_change_organizationals",
            "has_key": "members.may_change_organizationals",
            "has_free_ticket_gym": "members.may_change_organizationals",
            "user": "members.may_set_auth_user",
        }
        url = f"/api/audit/history/members.member/{self.member.pk}"
        for field, perm in cases.items():
            with self.subTest(field=field):
                mixed = entry(data={"fields": ["email", field]}, **key)
                alone = entry(data={"fields": [field]}, **key)
                items = {i["id"]: i for i in self.get(url, self.editor).json()["items"]}
                self.assertEqual(items[mixed.pk]["data"]["fields"], ["email"])
                self.assertEqual(
                    items[mixed.pk]["field_labels"],
                    {"email": str(Member._meta.get_field("email").verbose_name)},
                )
                # A change of hidden fields only is not shown at all.
                self.assertNotIn(alone.pk, items)
                allowed = grant_permissions(make_member_user(f"darf-{field[:10]}")[0], perm)
                allowed = grant_permissions(allowed, "members.change_global_member")
                items = {i["id"]: i for i in self.get(url, allowed).json()["items"]}
                self.assertEqual(items[mixed.pk]["data"]["fields"], ["email", field])
                self.assertIn(alone.pk, items)
                # Auditors see every field.
                items = {i["id"]: i for i in self.get(url, self.auditor).json()["items"]}
                self.assertEqual(items[alone.pk]["data"]["fields"], [field])
        relation = entry(data={"relations": {"field": "user", "added": [1]}}, **key)
        items = {i["id"] for i in self.get(url, self.editor).json()["items"]}
        self.assertNotIn(relation.pk, items)

    def test_only_known_keys_reach_a_viewer_who_is_no_auditor(self):
        key = {"model": "members.member", "object_id": str(self.member.pk)}
        url = f"/api/audit/history/members.member/{self.member.pk}"
        made = entry(
            data={"fields": ["email"], "message": "has_key geändert", "has_key": True}, **key
        )
        (item,) = self.get(url, self.editor).json()["items"]
        self.assertEqual(item["data"], {"fields": ["email"]})
        (item,) = self.get(url, self.auditor).json()["items"]
        self.assertEqual(item["id"], made.pk)
        self.assertEqual(item["data"]["message"], "has_key geändert")

    def test_a_page_of_hidden_entries_does_not_stop_paging(self):
        key = {"model": "members.member", "object_id": str(self.member.pk)}
        url = f"/api/audit/history/members.member/{self.member.pk}"
        oldest = entry(data={"fields": ["email"]}, **key)
        hidden = [entry(data={"fields": ["has_key"]}, **key) for _ in range(2)]
        page = self.get(url, self.editor, limit=2).json()
        # Nothing to show, but the next page starts past what was looked at.
        self.assertEqual(page["items"], [])
        self.assertEqual((page["more"], page["next_before_id"]), (True, hidden[0].pk))
        page = self.get(url, self.editor, limit=2, before_id=page["next_before_id"]).json()
        self.assertEqual([i["id"] for i in page["items"]], [oldest.pk])
        self.assertEqual((page["more"], page["next_before_id"]), (False, None))

    def test_hidden_fields_of_excursions_and_transactions(self):
        from audit.api import _hide_fields
        from contrib.api.field_permissions import hidden_fields

        self.assertEqual(
            hidden_fields(self.editor, "members.freizeit"), {"approved", "approval_comments"}
        )
        self.assertEqual(hidden_fields(self.editor, "finance.transaction"), {"code", "iban"})
        self.assertEqual(hidden_fields(self.auditor, "auth.group"), set())
        approver = grant_permissions(
            User.objects.create_user("genehmiger", password="x"),
            "members.view_approval_excursion",
            "finance.process_statementsubmitted",
        )
        self.assertEqual(hidden_fields(approver, "members.freizeit"), set())
        self.assertEqual(hidden_fields(approver, "finance.transaction"), set())
        for model, field in [
            ("members.freizeit", "approved"),
            ("members.freizeit", "approval_comments"),
            ("finance.transaction", "code"),
            ("finance.transaction", "iban"),
        ]:
            with self.subTest(field=field):
                changed = AuditEntry(model=model, data={"fields": ["name", field]})
                self.assertTrue(_hide_fields(changed, hidden_fields(self.editor, model)))
                self.assertEqual(changed.data["fields"], ["name"])
                only = AuditEntry(model=model, data={"fields": [field]})
                self.assertFalse(_hide_fields(only, hidden_fields(self.editor, model)))
                self.assertTrue(_hide_fields(only, hidden_fields(approver, model)))
        event = AuditEntry(model="members.freizeit", data={"field": "approved"})
        # An m2m event naming a hidden field is left out like a change of it.
        self.assertFalse(_hide_fields(event, {"approved"}))
        self.assertTrue(_hide_fields(event, {"iban"}))
        odd = AuditEntry(model="members.freizeit", data=[1])
        self.assertTrue(_hide_fields(odd, {"approved"}))

    def test_field_labels(self):
        from audit.api import _labels

        with translation.override("de"):
            labels = _labels("members.member", ["nope", "has_key"])
        self.assertEqual(labels, {"has_key": "Hat Jugendraumschlüssel"})
        self.assertEqual(_labels("gone.model", ["x"]), {})
        self.assertEqual(_labels("", ["x"]), {})

    def test_paging(self):
        key = {"model": "members.member", "object_id": str(self.member.pk)}
        made = [entry(**key) for _ in range(5)]
        url = f"/api/audit/history/members.member/{self.member.pk}"
        page = self.get(url, self.auditor, limit=2).json()
        self.assertEqual([i["id"] for i in page["items"]], [made[4].pk, made[3].pk])
        self.assertEqual(page["next_before_id"], made[3].pk)
        page = self.get(url, self.auditor, limit=2, before_id=made[3].pk).json()
        self.assertEqual([i["id"] for i in page["items"]], [made[2].pk, made[1].pk])
        self.assertTrue(page["more"])
        # An offset is bounded: further back, page by before_id.
        page = self.get("/api/audit/entries", self.auditor, offset=1000)
        self.assertEqual(page.status_code, 200)
        for offset in (1001, 10**9, -1):
            response = self.get("/api/audit/entries", self.auditor, offset=offset)
            self.assertEqual(response.status_code, 422)

    def test_query_counts_do_not_grow_with_the_entries(self):
        key = {"model": "members.member", "object_id": str(self.member.pk)}
        url = f"/api/audit/history/members.member/{self.member.pk}"

        def count(path, user):
            self.get(path, user)
            with CaptureQueriesContext(connection) as queries:
                self.assertEqual(self.get(path, user).status_code, 200)
            return len(queries)

        entry(data={"fields": ["email"]}, **key)
        few = [
            count(url, self.editor),
            count(url, self.auditor),
            count("/api/audit/entries", self.auditor),
        ]
        for _ in range(8):
            entry(data={"fields": ["email", "has_key"]}, **key)
        many = [
            count(url, self.editor),
            count(url, self.auditor),
            count("/api/audit/entries", self.auditor),
        ]
        self.assertEqual(few, many)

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


def admin_message():
    """A ``change_message`` as the German admin logged it: field labels, and
    inline objects by their model's name and their own description."""
    from members.models import EmergencyContact

    with translation.override("de"):
        prename = str(Member._meta.get_field("prename").verbose_name).capitalize()
        contact = str(EmergencyContact._meta.verbose_name)
    return json.dumps(
        [
            {"changed": {"fields": [prename, "Email", "Ein Formularfeld"]}},
            {"added": {"name": contact, "object": "Hans Müller"}},
            {"deleted": {"name": contact, "object": "Erika Muster"}},
            {"changed": {"name": contact, "object": "Hans Müller", "fields": ["Phone number"]}},
            {"added": {"name": "Unbekanntes Ding", "object": "Hans"}},
            {"changed": "kaputt"},
            "kaputt",
        ]
    )


ADDITION, CHANGE = 1, 2


def log(LogEntry, user, content_type, object_id, action_flag, change_message=""):
    """An entry of the old admin's log, as the admin wrote it."""
    return LogEntry.objects.create(
        action_time=timezone.now(),
        user_id=user.pk,
        content_type_id=content_type.pk,
        object_id=object_id,
        action_flag=action_flag,
        change_message=change_message,
    )


class ImportAdminLogTestCase(AdminLogTableMixin, AuditTestMixin, TestCase):
    def test_messages_are_reduced(self):
        migration = import_module("audit.migrations.0002_import_admin_log")
        fields = migration.field_names("members.member")
        related = migration.related_models("members.member")
        # Not JSON, or not the admin's list: a text of its own, not kept.
        self.assertEqual(migration.reduced("Changed Hans Müller.", fields, related), {})
        self.assertEqual(migration.reduced('{"a": 1}', fields, related), {})
        self.assertEqual(migration.field_names("gone.old"), {})
        self.assertEqual(migration.related_models("gone.old"), {})

    def test_forwards_and_back(self):
        migration = import_module("audit.migrations.0002_import_admin_log")
        user = User.objects.create_user("altadmin", password="x")
        content_type = ContentType.objects.get_for_model(Member)
        log(self.LogEntry, user, content_type, "5", ADDITION)
        log(self.LogEntry, user, content_type, "5", CHANGE, admin_message())
        # A proxy's entry joins its concrete model's history; a model gone keeps its name.
        proxy = ContentType.objects.get_for_model(MemberUnconfirmedProxy, for_concrete_model=False)
        log(self.LogEntry, user, proxy, "5", CHANGE)
        gone = ContentType.objects.create(app_label="gone", model="old")
        log(self.LogEntry, user, gone, "1", CHANGE)
        migration.BATCH = 1
        migration.import_admin_log(apps, SimpleNamespace(connection=connection))
        # Once only: a second run finds the imported rows and imports nothing.
        migration.import_admin_log(apps, SimpleNamespace(connection=connection))
        imported = list(AuditEntry.objects.filter(client="admin").order_by("id"))
        self.assertEqual([e.action for e in imported], ["create", "update", "update", "update"])
        self.assertEqual(
            [e.model for e in imported],
            ["members.member", "members.member", "members.member", "gone.old"],
        )
        self.assertEqual((imported[0].model, imported[0].object_id), ("members.member", "5"))
        self.assertEqual((imported[1].actor_id, imported[1].actor_label), (user.pk, "altadmin"))
        # Field names and inline models only: no labels, names or descriptions.
        self.assertEqual(
            imported[1].data,
            {
                "fields": ["prename", "email"],
                "inlines": [
                    {"action": "added", "model": "members.emergencycontact"},
                    {"action": "deleted", "model": "members.emergencycontact"},
                    {"action": "changed", "model": "members.emergencycontact"},
                ],
            },
        )
        for imported_entry in imported:
            self.assertNotStored(
                imported_entry, "Hans", "Erika", "Müller", "Notfall", "Formularfeld"
            )
        migration.remove_imported(apps, None)
        self.assertFalse(AuditEntry.objects.filter(client="admin").exists())


class ImportWithoutAdminLogTestCase(TestCase):
    def test_without_the_admin_log_there_is_nothing_to_import(self):
        # A database the admin never ran on has no ``django_admin_log``.
        migration = import_module("audit.migrations.0002_import_admin_log")
        self.assertNotIn("django_admin_log", connection.introspection.table_names())
        migration.import_admin_log(apps, SimpleNamespace(connection=connection))
        self.assertFalse(AuditEntry.objects.exists())
