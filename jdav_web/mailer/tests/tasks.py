from datetime import timedelta
from importlib import import_module
from unittest import mock

from django.apps import apps
from django.contrib.auth.models import User
from django.core import mail
from django.test import override_settings
from django.test import TestCase
from django.utils import timezone
from django_celery_beat.models import PeriodicTask
from mailer.mailutils import NOT_SENT
from mailer.mailutils import PARTLY_SENT
from mailer.mailutils import SENT
from mailer.models import DeliveryAttempt
from mailer.models import Message
from mailer.tasks import fail_stale_messages
from mailer.tasks import prune_delivery_attempts
from mailer.tasks import send_message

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


class SendMessageTestCase(BasicMailerTestCase):
    """D-T3: a message is queued, then sent once by a task."""

    def setUp(self):
        self.message = Message.objects.create(subject="Hallo", content="Text")
        self.message.to_members.add(self.fritz, self.paul)

    def state(self):
        self.message.refresh_from_db()
        return self.message.send_state

    def test_enqueue_sends_after_commit(self):
        with self.captureOnCommitCallbacks() as callbacks:
            self.assertTrue(self.message.enqueue(self.fritz))
            self.assertEqual(self.message.send_state, Message.QUEUED)
            self.assertEqual(self.state(), Message.QUEUED)
        self.assertEqual(len(mail.outbox), 0)
        for callback in callbacks:
            callback()
        self.assertEqual(len(mail.outbox), 2)
        self.assertEqual(self.state(), Message.SENT)
        self.assertTrue(self.message.sent)

    def test_enqueue_refused_while_queued_or_sending(self):
        for state in Message.BUSY:
            Message.objects.filter(pk=self.message.pk).update(send_state=state)
            with self.captureOnCommitCallbacks() as callbacks:
                self.assertFalse(self.message.enqueue(self.fritz))
            self.assertEqual(callbacks, [])
            self.assertEqual(self.state(), state)

    def test_failed_and_sent_messages_can_be_queued_again(self):
        # A failed message is sent again; the admin may resend a sent one on purpose.
        for state in ("", Message.FAILED, Message.SENT):
            Message.objects.filter(pk=self.message.pk).update(send_state=state)
            with self.captureOnCommitCallbacks():
                self.assertTrue(self.message.enqueue(self.fritz))
            self.assertEqual(self.state(), Message.QUEUED)

    def test_task_sends_once(self):
        """A task delivered twice sends the message once."""
        Message.objects.filter(pk=self.message.pk).update(send_state=Message.QUEUED)
        self.assertEqual(send_message(self.message.pk, self.fritz.pk), SENT)
        self.assertIsNone(send_message(self.message.pk, self.fritz.pk))
        self.assertEqual(len(mail.outbox), 2)
        self.assertEqual(self.state(), Message.SENT)

    def test_task_claims_before_sending(self):
        """The message is ``sending`` while its mails go out, so nobody queues it again."""
        Message.objects.filter(pk=self.message.pk).update(send_state=Message.QUEUED)
        states = []

        def submit(message, sender):
            states.append((Message.objects.get(pk=message.pk).send_state, sender))
            return SENT

        with mock.patch.object(Message, "submit", autospec=True, side_effect=submit):
            send_message(self.message.pk, self.paul.pk)
        self.assertEqual(states, [(Message.SENDING, self.paul)])

    def test_task_sends_nothing_unless_queued(self):
        for state in ("", Message.SENDING, Message.SENT, Message.FAILED):
            Message.objects.filter(pk=self.message.pk).update(send_state=state)
            self.assertIsNone(send_message(self.message.pk, self.fritz.pk))
        self.message.delete()
        self.assertIsNone(send_message(self.message.pk, self.fritz.pk))
        self.assertEqual(len(mail.outbox), 0)

    def test_failure_is_recorded(self):
        Message.objects.filter(pk=self.message.pk).update(send_state=Message.QUEUED)
        with mock.patch("mailer.mailutils.mail.get_connection", side_effect=OSError):
            send_message(self.message.pk, self.fritz.pk)
        self.assertEqual(self.state(), Message.FAILED)
        self.assertFalse(self.message.sent)

    def test_busy_messages_cannot_be_changed(self):
        Message.objects.filter(pk=self.message.pk).update(send_state=Message.QUEUED)
        self.assertFalse(
            Message.filter_queryset_by_change_permissions(
                User.objects.create_superuser("root", "root@localhost", "pw")
            )
            .filter(pk=self.message.pk)
            .exists()
        )

    def test_failure_before_sending_is_recorded(self):
        """Whatever fails in the task after the claim leaves the message ``failed``."""
        Message.objects.filter(pk=self.message.pk).update(send_state=Message.QUEUED)
        with mock.patch.object(Message, "recipient_set", side_effect=RuntimeError):
            self.assertEqual(send_message(self.message.pk, self.fritz.pk), NOT_SENT)
        self.assertEqual(self.state(), Message.FAILED)
        self.assertEqual(len(mail.outbox), 0)

    def test_failure_after_sending_keeps_sent(self):
        Message.objects.filter(pk=self.message.pk).update(send_state=Message.QUEUED)
        with mock.patch("audit.event", side_effect=RuntimeError):
            self.assertEqual(send_message(self.message.pk, self.fritz.pk), NOT_SENT)
        self.assertEqual(self.state(), Message.SENT)

    def test_partly_sent_is_recorded(self):
        Message.objects.filter(pk=self.message.pk).update(send_state=Message.QUEUED)
        with mock.patch("mailer.models.send", return_value=PARTLY_SENT):
            self.assertEqual(send_message(self.message.pk, self.fritz.pk), PARTLY_SENT)
        self.assertEqual(self.state(), Message.PARTLY_SENT)
        self.assertTrue(self.message.sent)

    def test_deleted_while_sending_stays_deleted(self):
        Message.objects.filter(pk=self.message.pk).update(send_state=Message.QUEUED)

        def send(*args, **kwargs):
            Message.objects.filter(pk=self.message.pk).delete()
            return SENT

        with mock.patch("mailer.models.send", side_effect=send):
            send_message(self.message.pk, self.fritz.pk)
        self.assertFalse(Message.objects.filter(pk=self.message.pk).exists())

    def test_broker_down_fails_the_message(self):
        with mock.patch("mailer.tasks.send_message.delay", side_effect=OSError):
            with self.captureOnCommitCallbacks(execute=True):
                self.assertTrue(self.message.enqueue(self.fritz))
        self.assertEqual(self.state(), Message.FAILED)

    def test_a_stale_save_keeps_the_state(self):
        """An edit loaded before the message was queued does not put it back to a draft."""
        stale = Message.objects.get(pk=self.message.pk)
        with self.captureOnCommitCallbacks():
            self.assertTrue(self.message.enqueue(self.fritz))
        stale.subject = "Neu"
        stale.save()
        self.assertEqual(self.state(), Message.QUEUED)
        self.assertEqual(self.message.subject, "Neu")
        self.assertFalse(self.message.enqueue(self.fritz))

    def test_stale_messages_fail(self):
        old = timezone.now() - Message.STALE_AFTER - timedelta(minutes=1)
        stuck = {}
        for state in ("", Message.QUEUED, Message.SENDING, Message.SENT):
            message = Message.objects.create(subject=state or "draft", content="Text")
            Message.objects.filter(pk=message.pk).update(
                send_state=state, send_state_changed_at=old
            )
            stuck[state] = message.pk
        # queued just now: its task may still come
        Message.objects.filter(pk=self.message.pk).update(
            send_state=Message.QUEUED, send_state_changed_at=timezone.now()
        )
        self.assertEqual(fail_stale_messages(), 2)
        states = dict(Message.objects.values_list("pk", "send_state"))
        self.assertEqual(states[stuck[Message.QUEUED]], Message.FAILED)
        self.assertEqual(states[stuck[Message.SENDING]], Message.FAILED)
        self.assertEqual(states[stuck[""]], "")
        self.assertEqual(states[stuck[Message.SENT]], Message.SENT)
        self.assertEqual(self.state(), Message.QUEUED)
        self.assertEqual(fail_stale_messages(), 0)


class ScheduleFailStaleMigrationTestCase(TestCase):
    """The beat entry that fails messages stuck on their way out."""

    NAME = "mailer: fail stale messages"

    def test_forwards_and_back(self):
        migration = import_module("mailer.migrations.0019_schedule_fail_stale_messages")
        migration.remove_schedule(apps, None)
        self.assertFalse(PeriodicTask.objects.filter(name=self.NAME).exists())
        migration.create_schedule(apps, None)
        task = PeriodicTask.objects.get(name=self.NAME)
        self.assertEqual(task.task, "mailer.tasks.fail_stale_messages")
        migration.remove_schedule(apps, None)
        self.assertFalse(PeriodicTask.objects.filter(name=self.NAME).exists())
