from importlib import import_module

from django.apps import apps
from django.test import TestCase
from django_celery_beat.models import PeriodicTask
from equipment.models import ProductType
from finance.tests.migrations import MigrationTestCase

migration = import_module("equipment.migrations.0002_schedule_notices")
interval = import_module("equipment.migrations.0007_inspection_interval_only_for_psa")


class ScheduleNoticesMigrationTestCase(TestCase):
    """Test the beat entry for the daily notices.

    The functions of the migration are called directly: they only touch
    django-celery-beat's models, which are the same today as when it ran.
    """

    def test_forwards_and_back(self):
        # Start without the entry, which the migration created for the test database.
        migration.remove_schedule(apps, None)
        self.assertFalse(PeriodicTask.objects.filter(name=migration.TASK_NAME).exists())
        migration.create_schedule(apps, None)
        task = PeriodicTask.objects.get(name=migration.TASK_NAME)
        self.assertEqual(task.task, "equipment.tasks.send_material_notices")
        migration.remove_schedule(apps, None)
        self.assertFalse(PeriodicTask.objects.filter(name=migration.TASK_NAME).exists())


class InspectionIntervalMigrationTestCase(TestCase):
    """Only personal protective equipment keeps an inspection interval (taxis #689)."""

    def test_clear_intervals(self):
        psa = ProductType.objects.create(name="Gurt", is_psa=True, inspection_interval_days=180)
        other = ProductType.objects.create(name="Schlinge", inspection_interval_days=365)
        interval.clear_intervals(apps, None)
        psa.refresh_from_db()
        other.refresh_from_db()
        self.assertEqual(psa.inspection_interval_days, 180)
        self.assertIsNone(other.inspection_interval_days)


class InspectionIntervalRoundTripMigrationTestCase(MigrationTestCase):
    """``0007`` applied and rolled back over a database with a type that is not PSA.

    Rolling back makes the interval required again, which fails on the empty
    interval ``0007`` left on such a type unless it is given one back first.
    """

    migrate_from = [("equipment", "0006_legacy_material_ids")]
    migrate_to = [("equipment", "0007_inspection_interval_only_for_psa")]

    @classmethod
    def setUpOldData(cls, apps):
        ProductType = apps.get_model("equipment", "ProductType")
        cls.psa = ProductType.objects.create(
            name="Gurt", is_psa=True, inspection_interval_days=180
        ).pk
        cls.other = ProductType.objects.create(name="Schlinge", inspection_interval_days=365).pk

    def test_forwards_and_back(self):
        ProductType = self.apps.get_model("equipment", "ProductType")
        self.assertEqual(ProductType.objects.get(pk=self.psa).inspection_interval_days, 180)
        self.assertIsNone(ProductType.objects.get(pk=self.other).inspection_interval_days)

        self.addCleanup(self.migrate_to_latest_again)
        ProductType = self.migrate(self.migrate_from).get_model("equipment", "ProductType")
        self.assertEqual(ProductType.objects.get(pk=self.psa).inspection_interval_days, 180)
        self.assertEqual(ProductType.objects.get(pk=self.other).inspection_interval_days, 365)
