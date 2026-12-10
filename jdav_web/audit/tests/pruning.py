import datetime
from importlib import import_module
from unittest import mock

from audit import tasks
from audit.models import AuditEntry
from django.apps import apps
from django.test import override_settings
from django.test import TestCase
from django.utils import timezone
from django_celery_beat.models import PeriodicTask


def entry(kind, days):
    return AuditEntry(
        kind=kind, action="x", timestamp=timezone.now() - datetime.timedelta(days=days)
    )


class PruneTestCase(TestCase):
    def setUp(self):
        AuditEntry.objects.bulk_create(
            [
                entry(AuditEntry.READ, 10),
                entry(AuditEntry.READ, 100),
                entry(AuditEntry.WRITE, 100),
                entry(AuditEntry.WRITE, 400),
                entry(AuditEntry.EVENT, 400),
            ]
        )

    def remaining(self):
        return sorted(
            (e.kind, (timezone.now() - e.timestamp).days) for e in AuditEntry.objects.all()
        )

    @override_settings(AUDIT_RETENTION_DAYS=365, AUDIT_READ_RETENTION_DAYS=90)
    def test_prune(self):
        with mock.patch.object(tasks, "BATCH", 1):
            self.assertEqual(tasks.prune_audit_log(), 3)
        self.assertEqual(self.remaining(), [("read", 10), ("write", 100)])

    @override_settings(AUDIT_RETENTION_DAYS=365, AUDIT_READ_RETENTION_DAYS=90)
    def test_imported_admin_history_is_kept(self):
        old = timezone.now() - datetime.timedelta(days=4000)
        imported = AuditEntry.objects.create(
            kind=AuditEntry.WRITE, action="update", client="admin", timestamp=old
        )
        AuditEntry.objects.create(
            kind=AuditEntry.WRITE, action="update", client="session", timestamp=old
        )
        self.assertEqual(tasks.prune_audit_log(), 4)
        self.assertEqual(AuditEntry.objects.filter(timestamp=old).get(), imported)

    @override_settings(AUDIT_RETENTION_DAYS=0, AUDIT_READ_RETENTION_DAYS=0)
    def test_zero_keeps_everything(self):
        self.assertEqual(tasks.prune_audit_log(), 0)
        self.assertEqual(AuditEntry.objects.count(), 5)


class SchedulePruneMigrationTestCase(TestCase):
    NAME = "audit: prune audit log"

    def test_forwards_and_back(self):
        migration = import_module("audit.migrations.0001_initial")
        migration.remove_schedule(apps, None)
        self.assertFalse(PeriodicTask.objects.filter(name=self.NAME).exists())
        migration.create_schedule(apps, None)
        self.assertEqual(
            PeriodicTask.objects.get(name=self.NAME).task, "audit.tasks.prune_audit_log"
        )
        migration.remove_schedule(apps, None)
        self.assertFalse(PeriodicTask.objects.filter(name=self.NAME).exists())
