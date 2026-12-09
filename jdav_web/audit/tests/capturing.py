import datetime
import decimal
import uuid
from unittest import mock

from audit import capture
from audit.models import AuditEntry
from audit.testing import AuditTestMixin
from audit.values import plain
from audit.values import REDACTED
from audit.values import stored
from django.contrib.auth.models import Group
from django.contrib.auth.models import Permission
from django.contrib.auth.models import User
from django.contrib.sessions.models import Session
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import models
from django.db import transaction
from django.test import TestCase
from django.utils import timezone
from mailer.models import Attachment
from mailer.models import Message


class ValuesTestCase(TestCase):
    def test_plain_values(self):
        self.assertIsNone(plain(None))
        self.assertEqual(plain(3), 3)
        self.assertEqual(plain("short"), "short")
        self.assertEqual(plain("x" * 600), "x" * 500 + "… (600 characters)")
        self.assertEqual(plain(b"abc"), "<3 bytes>")
        self.assertEqual(plain(datetime.date(2026, 1, 2)), "2026-01-02")
        self.assertEqual(plain(decimal.Decimal("1.50")), "1.50")
        self.assertEqual(plain(uuid.UUID(int=1)), "00000000-0000-0000-0000-000000000001")
        self.assertEqual(plain([1, 2]), [1, 2])
        self.assertEqual(plain({"a": "b" * 600}), "<609 characters>")
        self.assertEqual(plain(models.F("x")), "F(x)")

    def test_secrets_are_redacted(self):
        self.assertEqual(stored("password", "pbkdf2$..."), REDACTED)
        self.assertEqual(stored("echo_key", ""), "")
        self.assertEqual(stored("code_hash", "abc"), REDACTED)
        self.assertEqual(stored("iban", "DE00"), REDACTED)
        self.assertEqual(stored("name", "visible"), "visible")


class WriteCaptureTestCase(AuditTestMixin, TestCase):
    def test_create_update_delete(self):
        with self.recorded() as entries:
            group = Group.objects.create(name="Kasse")
        (created,) = entries
        self.assertEqual((created.kind, created.action), (AuditEntry.WRITE, "create"))
        self.assertEqual((created.model, created.object_id), ("auth.group", str(group.pk)))
        self.assertEqual(created.data, {"values": {"id": group.pk, "name": "Kasse"}})

        with self.recorded() as entries:
            group.name = "Finanzen"
            group.save()
            # Saving without a change records nothing.
            group.save()
        (updated,) = entries
        self.assertEqual(updated.data, {"changes": {"name": ["Kasse", "Finanzen"]}})

        with self.recorded() as entries:
            group.delete()
        (deleted,) = entries
        self.assertEqual((deleted.action, deleted.object_repr), ("delete", "Finanzen"))

    def test_a_loaded_row_is_diffed_against_the_database_values(self):
        Group.objects.create(name="Alt")
        group = Group.objects.get(name="Alt")
        group.name = "Neu"
        with self.recorded() as entries:
            group.save(update_fields=["name"])
        self.assertEqual(entries[0].data, {"changes": {"name": ["Alt", "Neu"]}})

    def test_deferred_fields_are_not_diffed(self):
        user = User.objects.create_user("deferred", password="x")
        loaded = User.objects.only("pk").get(pk=user.pk)
        loaded.first_name = "Set"
        with self.recorded() as entries:
            loaded.save(update_fields=["first_name"])
        self.assertEqual(entries, [])

    def test_passwords_are_redacted_and_last_login_ignored(self):
        user = User.objects.create_user("secretive", password="one")
        user = User.objects.get(pk=user.pk)
        with self.recorded() as entries:
            user.last_login = timezone.now()
            user.save()
            user.set_password("two")
            user.save()
        (entry,) = entries
        self.assertEqual(entry.data, {"changes": {"password": [REDACTED, REDACTED]}})
        self.assertEqual(entry.actor_label, "")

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

    def test_files_are_stored_by_name(self):
        message = Message.objects.create(subject="s", content="c")
        with self.recorded() as entries:
            attachment = Attachment.objects.create(
                msg=message, f=SimpleUploadedFile("plan.pdf", b"%PDF")
            )
        self.assertEqual(entries[0].data["values"]["f"], attachment.f.name)
        attachment.f.delete()

    def test_m2m_changes(self):
        group = Group.objects.create(name="Rechte")
        user = User.objects.create_user("member", password="x")
        permission = Permission.objects.first()
        with self.recorded() as entries:
            user.groups.add(group)
            user.groups.remove(group)
            user.groups.clear()
            group.permissions.add(permission)
            group.user_set.add(user)
        self.assertEqual(
            [(e.kind, e.action, e.model) for e in entries],
            [
                (AuditEntry.EVENT, "auth.groups_changed", "auth.user"),
                (AuditEntry.EVENT, "auth.groups_changed", "auth.user"),
                (AuditEntry.EVENT, "auth.groups_changed", "auth.user"),
                (AuditEntry.EVENT, "auth.permissions_changed", "auth.group"),
                (AuditEntry.WRITE, "update", "auth.group"),
            ],
        )
        self.assertEqual(entries[0].data, {"field": "groups", "added": [group.pk]})
        self.assertEqual(entries[1].data, {"field": "groups", "removed": [group.pk]})
        self.assertEqual(entries[2].data, {"field": "groups", "cleared": True})
        self.assertEqual(entries[4].data, {"relations": {"field": "user_set", "added": [user.pk]}})

    def test_plain_m2m_relations_are_writes(self):
        message = Message.objects.create(subject="s", content="c")
        group = Group.objects.create(name="Empfänger")
        with self.recorded() as entries:
            message.reply_to_email_address.clear()
        self.assertEqual(
            entries[0].data, {"relations": {"field": "reply_to_email_address", "cleared": True}}
        )
        self.assertTrue(group)

    def test_queryset_update(self):
        Group.objects.create(name="A")
        with self.recorded() as entries:
            Group.objects.filter(name="A").update(name="B")
            # Nothing updated, nothing recorded; nor for a model left out.
            Group.objects.filter(name="none").update(name="C")
            Session.objects.all().update(session_data="")
        (entry,) = entries
        self.assertEqual(entry.action, "bulk_update")
        self.assertEqual(entry.data, {"values": {"name": "B"}, "rows": 1})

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
        self.assertEqual(entries[2].data, {"changes": {"name": ["X", "X!"]}})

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


class DescribeTestCase(TestCase):
    def test_a_repr_needing_a_deleted_row_is_left_empty(self):
        class Gone:
            def __str__(self):
                raise Group.DoesNotExist

        self.assertEqual(capture.describe(Gone()), "")
