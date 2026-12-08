from datetime import timedelta
from importlib import import_module

from django.apps import apps
from django.test import override_settings
from django.test import TestCase
from django.utils import timezone
from django_celery_beat.models import PeriodicTask
from mailer.models import DeliveryAttempt
from mailer.tasks import prune_delivery_attempts

from .utils import BasicMailerTestCase


@override_settings(MAIL_DELIVERY_ATTEMPT_RETENTION_DAYS=90, MAIL_DUPLICATE_WINDOW_DAYS=7)
class PruneDeliveryAttemptsTestCase(BasicMailerTestCase):
    """#662: the delivery log does not grow for good."""

    def attempt(self, token, created_days_ago, sent_days_ago=None, bounced_days_ago=None):
        now = timezone.now()
        attempt = DeliveryAttempt.objects.create(
            token=token,
            message_id="<{}@x.example>".format(token),
            address="foobar@club.example",
            recipient="paul@foo.com",
        )
        DeliveryAttempt.objects.filter(pk=attempt.pk).update(
            created_at=now - timedelta(days=created_days_ago),
            sent_at=None if sent_days_ago is None else now - timedelta(days=sent_days_ago),
            bounced_at=None if bounced_days_ago is None else now - timedelta(days=bounced_days_ago),
        )
        return attempt

    def remaining(self):
        return set(DeliveryAttempt.objects.values_list("token", flat=True))

    def test_old_copies_are_deleted(self):
        self.attempt("old", 91, sent_days_ago=91)
        self.attempt("never-sent", 100)
        self.attempt("recent", 89, sent_days_ago=89)
        self.assertEqual(prune_delivery_attempts(), 2)
        self.assertEqual(self.remaining(), {"recent"})

    def test_a_copy_sent_or_refused_recently_is_kept(self):
        """A reused Message-ID sends an old row again; it then guards the new copy."""
        self.attempt("resent", 200, sent_days_ago=1)
        self.attempt("refused", 200, sent_days_ago=150, bounced_days_ago=2)
        self.assertEqual(prune_delivery_attempts(), 0)
        self.assertEqual(self.remaining(), {"resent", "refused"})

    @override_settings(MAIL_DELIVERY_ATTEMPT_RETENTION_DAYS=1, MAIL_DUPLICATE_WINDOW_DAYS=7)
    def test_never_shorter_than_the_duplicate_window(self):
        self.attempt("in-window", 6, sent_days_ago=6)
        self.attempt("past-window", 8, sent_days_ago=8)
        prune_delivery_attempts()
        self.assertEqual(self.remaining(), {"in-window"})


class SchedulePruneMigrationTestCase(TestCase):
    """The beat entry for pruning the delivery log."""

    NAME = "mailer: prune delivery attempts"

    def test_forwards_and_back(self):
        # The functions of the migration are called directly: they only touch
        # django-celery-beat's models, which are the same today as when it ran.
        migration = import_module("mailer.migrations.0014_schedule_prune_delivery_attempts")
        # Start without the entry, which the migration created for the test database.
        migration.remove_schedule(apps, None)
        self.assertFalse(PeriodicTask.objects.filter(name=self.NAME).exists())
        migration.create_schedule(apps, None)
        task = PeriodicTask.objects.get(name=self.NAME)
        self.assertEqual(task.task, "mailer.tasks.prune_delivery_attempts")
        migration.remove_schedule(apps, None)
        self.assertFalse(PeriodicTask.objects.filter(name=self.NAME).exists())
