from importlib import import_module
from unittest import mock

from audit import capture
from audit.models import AuditEntry
from audit.testing import AuditTestMixin
from django.apps import apps as django_apps
from django.contrib.auth.models import Group
from django.contrib.auth.models import Permission
from django.contrib.auth.models import User
from django.contrib.sessions.models import Session
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.test import TestCase
from django.utils import timezone
from mailer.models import Attachment
from mailer.models import Message


class WriteCaptureTestCase(AuditTestMixin, TestCase):
    def test_create_update_delete(self):
        with self.recorded() as entries:
            group = Group.objects.create(name="Kasse")
        (created,) = entries
        self.assertEqual((created.kind, created.action), (AuditEntry.WRITE, "create"))
        self.assertEqual((created.model, created.object_id), ("auth.group", str(group.pk)))
        # No values, not even of a create.
        self.assertEqual(created.data, {})

        with self.recorded() as entries:
            group.name = "Finanzen"
            group.save()
            # Saving without a change records nothing.
            group.save()
        (updated,) = entries
        self.assertEqual(updated.data, {"fields": ["name"]})

        with self.recorded() as entries:
            group.delete()
        (deleted,) = entries
        # Model and id only, not ``str(group)``.
        self.assertEqual((deleted.action, deleted.object_repr), ("delete", ""))
        self.assertEqual(deleted.data, {})

    def test_a_loaded_row_is_diffed_against_the_database_values(self):
        Group.objects.create(name="Alt")
        group = Group.objects.get(name="Alt")
        group.name = "Neu"
        with self.recorded() as entries:
            group.save(update_fields=["name"])
        self.assertEqual(entries[0].data, {"fields": ["name"]})

    def test_a_field_left_out_of_update_fields_is_still_noticed(self):
        user = User.objects.create_user("partial", password="x")
        user.first_name = "First"
        user.last_name = "Last"
        with self.recorded() as entries:
            user.save(update_fields=["first_name"])
            user.save(update_fields=["first_name"])
            user.save()
        self.assertEqual([e.data["fields"] for e in entries], [["first_name"], ["last_name"]])

    def test_refresh_from_db_resets_the_baseline(self):
        group = Group.objects.create(name="Vorher")
        Group.objects.filter(pk=group.pk).update(name="Nachher")
        group.refresh_from_db()
        with self.recorded() as entries:
            group.save()
        self.assertEqual(entries, [])
        group.name = "Lokal"
        group.refresh_from_db(fields=["name"])
        group.name = "Wieder"
        with self.recorded() as entries:
            group.save()
        self.assertEqual(entries[0].data, {"fields": ["name"]})

    def test_a_deferred_field_loaded_later_is_noticed(self):
        user = User.objects.create_user("lazy", password="x", first_name="A")
        loaded = User.objects.only("pk").get(pk=user.pk)
        self.assertEqual(loaded.first_name, "A")
        loaded.first_name = "B"
        with self.recorded() as entries:
            loaded.save(update_fields=["first_name"])
        self.assertEqual(entries[0].data, {"fields": ["first_name"]})

    def test_the_baseline_holds_field_values_only(self):
        group = Group.objects.get(pk=Group.objects.create(name="Speicher").pk)
        self.assertEqual(set(group._audit_initial), {"id", "name"})

    def test_deferred_fields_are_not_diffed(self):
        user = User.objects.create_user("deferred", password="x")
        loaded = User.objects.only("pk").get(pk=user.pk)
        loaded.first_name = "Set"
        with self.recorded() as entries:
            loaded.save(update_fields=["first_name"])
        self.assertEqual(entries, [])

    def test_a_password_change_is_a_field_name_and_an_event(self):
        user = User.objects.create_user("secretive", password="one")
        user = User.objects.get(pk=user.pk)
        with self.recorded() as entries:
            user.last_login = timezone.now()
            user.save()
            user.set_password("two")
            user.save()
        (entry, event) = entries
        self.assertEqual(entry.data, {"fields": ["password"]})
        self.assertEqual(entry.actor_label, "")
        self.assertEqual((event.action, event.object_id), ("auth.password_changed", str(user.pk)))

    def test_proxies_are_recorded_as_their_concrete_model(self):
        from finance.models import Statement
        from finance.models import StatementSubmitted
        from logindata.models import LoginDatum

        with self.recorded() as entries:
            datum = LoginDatum.objects.create(username="proxied")
            datum.first_name = "P"
            datum.save()
            statement = Statement.objects.create(short_description="S")
            StatementSubmitted(pk=statement.pk).delete()
            LoginDatum.objects.filter(pk=datum.pk).update(first_name="Q")
        entries = [e for e in entries if e.model in ("auth.user", "finance.statement")]
        self.assertEqual(
            [(e.action, e.model, e.data.get("proxy")) for e in entries],
            [
                ("create", "auth.user", "logindata.logindatum"),
                ("update", "auth.user", "logindata.logindatum"),
                ("create", "finance.statement", None),
                ("delete", "finance.statement", "finance.statementsubmitted"),
                ("update", "auth.user", "logindata.logindatum"),
            ],
        )
        self.assertEqual(entries[1].object_id, str(datum.pk))
        self.assertEqual(entries[4].object_id, str(datum.pk))

    def test_a_rolled_back_write_leaves_no_entry(self):
        with self.recorded() as entries:
            with self.assertRaises(RuntimeError), transaction.atomic():
                Group.objects.create(name="Weg")
                raise RuntimeError
        self.assertEqual(entries, [])

    def test_raw_saves_are_not_recorded(self):
        group = Group(name="Fixture")
        with self.recorded() as entries:
            capture.on_save(Group, group, created=True, raw=True, update_fields=None)
        self.assertEqual(entries, [])

    def test_files_are_not_stored(self):
        message = Message.objects.create(subject="s", content="c")
        with self.recorded() as entries:
            attachment = Attachment.objects.create(
                msg=message, f=SimpleUploadedFile("plan.pdf", b"%PDF")
            )
        self.assertEqual(entries[0].data, {})
        attachment.f.delete()

    def test_m2m_changes(self):
        group = Group.objects.create(name="Rechte")
        user = User.objects.create_user("member", password="x")
        permission = Permission.objects.first()
        with self.recorded() as entries:
            user.groups.add(group)
            user.groups.remove(group)
            user.groups.add(group)
            user.groups.clear()
            # Clearing nothing records nothing.
            user.groups.clear()
            group.permissions.add(permission)
            group.user_set.add(user)
            group.user_set.clear()
        self.assertEqual(
            [(e.kind, e.action, e.model, e.object_id) for e in entries],
            [(AuditEntry.EVENT, "auth.groups_changed", "auth.user", str(user.pk))] * 4
            + [(AuditEntry.EVENT, "auth.permissions_changed", "auth.group", str(group.pk))]
            # From the group's side, the event is still about the account.
            + [(AuditEntry.EVENT, "auth.groups_changed", "auth.user", str(user.pk))] * 2,
        )
        self.assertEqual(entries[0].data, {"field": "groups", "added": [group.pk]})
        self.assertEqual(entries[1].data, {"field": "groups", "removed": [group.pk]})
        self.assertEqual(entries[3].data, {"field": "groups", "removed": [group.pk]})
        self.assertEqual(entries[5].data, {"field": "groups", "added": [group.pk]})
        self.assertEqual(entries[6].data, {"field": "groups", "removed": [group.pk]})

    def test_plain_m2m_relations_are_writes(self):
        from mailer.models import EmailAddress

        message = Message.objects.create(subject="s", content="c")
        address = EmailAddress.objects.create(name="antwort")
        message.reply_to_email_address.add(address)
        with self.recorded() as entries:
            message.reply_to_email_address.clear()
            address.reply_to_email_addr.add(message)
        self.assertEqual(
            entries[0].data,
            {"relations": {"field": "reply_to_email_address", "removed": [address.pk]}},
        )
        self.assertEqual(entries[1].data["relations"]["added"], [message.pk])

    def test_a_clear_while_suspended_records_nothing(self):
        user = User.objects.create_user("quiet", password="x")
        user.groups.add(Group.objects.create(name="Still"))
        with self.recorded() as entries, capture.context.suspend():
            user.groups.clear()
        self.assertEqual(entries, [])

    def test_queryset_update(self):
        User.objects.bulk_create([User(username="u1"), User(username="u2")])
        with self.recorded() as entries, self.assertNumQueries(2):
            # The rows are selected first: one query per call, whatever their number.
            User.objects.filter(username__startswith="u").update(first_name="B")
        self.assertEqual(
            sorted((e.action, e.object_id) for e in entries),
            sorted(("update", str(pk)) for pk in User.objects.values_list("pk", flat=True)),
        )
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0].data, {"fields": ["first_name"]})
        with self.recorded() as entries:
            # Nothing updated, nothing recorded; nor for a model left out,
            # nor for a field that is ignored.
            Group.objects.filter(name="none").update(name="C")
            Session.objects.all().update(session_data="")
            User.objects.all().update(last_login=timezone.now())
        self.assertEqual(entries, [])

    def test_a_huge_queryset_update_is_one_entry(self):
        User.objects.create_user("h1")
        User.objects.create_user("h2")
        with self.recorded() as entries, mock.patch.object(capture, "MAX_UPDATE_IDS", 1):
            User.objects.filter(username__startswith="h").update(first_name="Z")
        (entry,) = entries
        self.assertEqual((entry.action, entry.object_id), ("bulk_update", ""))
        self.assertEqual(entry.data, {"fields": ["first_name"], "rows": 2})

    def test_set_null_cascades_are_recorded_per_object(self):
        from members.models import Member

        member = Member.objects.create(
            prename="Null", lastname="Kaskade", birth_date=timezone.now().date(), gender=0
        )
        message = Message.objects.create(subject="s", content="c", created_by=member)
        with self.recorded() as entries:
            member.delete()
        self.assertIn(
            ("update", "mailer.message", str(message.pk), ["created_by"]),
            [(e.action, e.model, e.object_id, e.data.get("fields")) for e in entries],
        )

    def test_bulk_create_and_update(self):
        with self.recorded() as entries:
            groups = Group.objects.bulk_create([Group(name="X"), Group(name="Y")])
            for group in groups:
                group.name += "!"
            Group.objects.bulk_update(groups, ["name"])
            Session.objects.bulk_create(
                [Session(session_key="k", session_data="", expire_date=timezone.now())]
            )
            Session.objects.bulk_update(Session.objects.all(), ["session_data"])
        self.assertEqual([e.action for e in entries], ["create", "create", "update", "update"])
        self.assertEqual(entries[2].data, {"fields": ["name"]})

    def test_excluded_models_are_not_recorded(self):
        with self.recorded() as entries:
            Session.objects.create(session_key="s", session_data="", expire_date=timezone.now())
        self.assertEqual(entries, [])
        self.assertFalse(capture.is_audited(Session))
        self.assertFalse(capture.is_audited(AuditEntry))
        self.assertTrue(capture.is_audited(User))

    def test_install_runs_once(self):
        with mock.patch.object(capture.signals.post_init, "connect") as connect:
            capture.install()
        connect.assert_not_called()

    def test_entries_cannot_be_changed_or_deleted(self):
        entry = AuditEntry.objects.create(kind=AuditEntry.EVENT, action="auth.login")
        self.assertIn("auth.login", str(entry))
        with self.assertRaises(ValueError):
            entry.save()
        with self.assertRaises(ValueError):
            entry.delete()


class FieldNamesOnlyMigrationTestCase(TestCase):
    def test_values_are_stripped(self):
        migration = import_module("audit.migrations.0003_field_names_only")
        make = AuditEntry.objects.create
        update = make(
            kind="write", action="update", model="auth.group", data={"changes": {"name": [1, 2]}}
        )
        create = make(kind="write", action="create", model="auth.group", data={"values": {"a": 1}})
        bulk = make(kind="write", action="bulk_update", data={"values": {"b": 1}, "rows": 2})
        relation = make(kind="write", action="update", data={"relations": {"field": "x"}})
        odd = make(kind="write", action="update", data=[1])
        email = make(kind="event", action="member.email_confirmed", data={"email": "a@b.de"})
        login = make(kind="event", action="auth.logout", data={"x": 1})
        proxied = make(kind="write", action="create", model="logindata.logindatum", data={})
        gone = make(kind="write", action="create", model="nothing.here", data={})
        broken = make(kind="write", action="create", model="broken", data={})
        with mock.patch.object(migration, "BATCH", 3):
            migration.strip_values(django_apps, None)
        data = dict(AuditEntry.objects.values_list("id", "data"))
        self.assertEqual(data[update.id], {"fields": ["name"]})
        self.assertEqual(data[create.id], {})
        self.assertEqual(data[bulk.id], {"fields": ["b"], "rows": 2})
        self.assertEqual(data[relation.id], {"relations": {"field": "x"}})
        self.assertEqual(data[odd.id], [1])
        self.assertEqual(data[email.id], {})
        self.assertEqual(data[login.id], {"x": 1})
        self.assertEqual(data[proxied.id], {"proxy": "logindata.logindatum"})
        self.assertEqual(AuditEntry.objects.get(id=proxied.id).model, "auth.user")
        self.assertEqual(AuditEntry.objects.get(id=gone.id).model, "nothing.here")
        self.assertEqual(AuditEntry.objects.get(id=broken.id).model, "broken")


class NoObjectReprMigrationTestCase(TestCase):
    def test_reprs_and_tried_user_names_are_blanked(self):
        migration = import_module("audit.migrations.0004_no_object_repr")
        user = User.objects.create_user("jemand", password="x")
        make = AuditEntry.objects.create
        deleted = make(
            kind="write", action="delete", model="members.member", object_repr="Eva Echo"
        )
        tried = make(kind="event", action="auth.login_failed", actor_label="eva@example.org")
        factor = make(
            kind="event",
            action="auth.login_failed",
            actor=user,
            actor_label="jemand",
            object_repr="jemand",
        )
        system = make(kind="event", action="auth.logout", actor_label="system")
        migration.blank(django_apps, None)
        rows = {e.id: (e.object_repr, e.actor_label) for e in AuditEntry.objects.all()}
        self.assertEqual(rows[deleted.id], ("", ""))
        self.assertEqual(rows[tried.id], ("", ""))
        # A failed second factor of a known account keeps its account.
        self.assertEqual(rows[factor.id], ("", "jemand"))
        self.assertEqual(rows[system.id], ("", "system"))
