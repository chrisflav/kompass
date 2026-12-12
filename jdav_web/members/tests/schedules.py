from django.apps import apps
from django.core.exceptions import ImproperlyConfigured
from django.test import override_settings
from django.test import TestCase
from django_celery_beat.models import CrontabSchedule
from django_celery_beat.models import IntervalSchedule
from django_celery_beat.models import PeriodicTask
from django_celery_beat.models import PeriodicTasks
from members.schedules import ensure_beat_schedules
from members.schedules import parse_time

WAITING = "members.tasks.ask_for_waiting_confirmation"
NOTIFICATION = "members.tasks.send_notification_crisis_intervention_list"
CRISIS_LIST = "members.tasks.send_crisis_intervention_list"


def ensure(**kwargs):
    ensure_beat_schedules(sender=apps.get_app_config("members"), using="default", **kwargs)


class BeatSchedulesTestCase(TestCase):
    """``migrate`` keeps the beat entries the admin's periodic-task pages used to hold."""

    def entry(self, task):
        return PeriodicTask.objects.get(task=task)

    def time(self, task):
        crontab = self.entry(task).crontab
        return crontab.hour, crontab.minute

    def test_created_by_migrate(self):
        # The test database was migrated, which sent ``post_migrate``.
        self.assertEqual(self.time(WAITING), ("10", "0"))
        self.assertEqual(self.time(NOTIFICATION), ("10", "0"))
        self.assertEqual(self.time(CRISIS_LIST), ("0", "0"))
        self.assertTrue(self.entry(WAITING).enabled)
        self.assertEqual(str(self.entry(WAITING).crontab.timezone), "Europe/Berlin")

    @override_settings(
        WAITING_CONFIRMATION_TIME="7:30", CRISIS_INTERVENTION_NOTIFICATION_TIME="18:05"
    )
    def test_times_from_the_settings(self):
        before = PeriodicTasks.last_change()
        ensure()
        self.assertEqual(self.time(WAITING), ("7", "30"))
        self.assertEqual(self.time(NOTIFICATION), ("18", "5"))
        self.assertEqual(PeriodicTask.objects.filter(task=WAITING).count(), 1)
        # Beat is told about the change.
        self.assertNotEqual(PeriodicTasks.last_change(), before)

    def test_unchanged_entries_are_not_saved(self):
        PeriodicTasks.objects.all().delete()
        ensure()
        self.assertIsNone(PeriodicTasks.last_change())

    @override_settings(WAITING_CONFIRMATION_TIME="")
    def test_switched_off(self):
        ensure()
        self.assertFalse(self.entry(WAITING).enabled)
        PeriodicTask.objects.filter(task=WAITING).delete()
        ensure()
        self.assertFalse(PeriodicTask.objects.filter(task=WAITING).exists())

    def test_hand_made_entry_is_taken_over(self):
        PeriodicTask.objects.filter(task=WAITING).delete()
        interval = IntervalSchedule.objects.create(every=1, period=IntervalSchedule.DAYS)
        hand_made = PeriodicTask.objects.create(
            name="Wartelisten-Erinnerung", task=WAITING, interval=interval, enabled=False
        )
        ensure()
        entry = self.entry(WAITING)
        self.assertEqual(entry.pk, hand_made.pk)
        self.assertEqual(entry.name, "members: ask waiters to confirm")
        self.assertIsNone(entry.interval)
        self.assertEqual(entry.crontab.hour, "10")
        self.assertTrue(entry.enabled)

    def test_without_celery_beat_models(self):
        class NoModels:
            def get_model(self, app_label, model_name):
                raise LookupError(model_name)

        PeriodicTask.objects.all().delete()
        ensure(apps=NoModels())
        self.assertFalse(PeriodicTask.objects.exists())

    def test_reuses_the_crontab(self):
        count = CrontabSchedule.objects.count()
        PeriodicTask.objects.filter(task=WAITING).delete()
        ensure()
        self.assertEqual(CrontabSchedule.objects.count(), count)


class ParseTimeTestCase(TestCase):
    def test_times(self):
        self.assertEqual(parse_time("X", "00:00"), ("0", "0"))
        self.assertEqual(parse_time("X", "23:59"), ("23", "59"))
        self.assertIsNone(parse_time("X", ""))

    def test_invalid(self):
        for value in ["24:00", "10:60", "10", "ten", "1:2:3", 10]:
            with self.subTest(value=value), self.assertRaisesMessage(ImproperlyConfigured, "X"):
                parse_time("X", value)
