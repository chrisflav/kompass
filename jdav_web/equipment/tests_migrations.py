from importlib import import_module

from django.apps import apps
from django.test import TestCase
from django_celery_beat.models import PeriodicTask

migration = import_module("equipment.migrations.0002_schedule_notices")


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
