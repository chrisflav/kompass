import datetime
from importlib import import_module

from django.apps import apps
from django.contrib.admin.models import LogEntry
from django.contrib.auth.models import User
from django.contrib.contenttypes.models import ContentType
from django.test import TestCase
from django.utils import timezone
from mailer.models import Message

migration = import_module("mailer.migrations.0011_message_created_at")


class MessageCreatedAtMigrationTestCase(TestCase):
    """The creation time of existing messages is recovered from the admin log.

    The back-fill is called directly: it reads and writes only the admin log,
    content types and ``Message.created_at``, which are the same today as when
    it ran.
    """

    @classmethod
    def setUpTestData(cls):
        user = User.objects.create(username="logger")
        message_type = ContentType.objects.get_for_model(Message)
        user_type = ContentType.objects.get_for_model(User)
        cls.now = timezone.now()
        cls.two_years_ago = cls.now - datetime.timedelta(days=730)
        cls.one_year_ago = cls.now - datetime.timedelta(days=365)

        def log(content_type, pk, action_time):
            LogEntry.objects.create(
                user=user,
                content_type=content_type,
                object_id=str(pk),
                object_repr="entry",
                action_flag=1,
                action_time=action_time,
            )

        def message(subject, *logged_at):
            msg = Message.objects.create(subject=subject, content="Body")
            for action_time in logged_at:
                log(message_type, msg.pk, action_time)
            return msg

        # ids grow with creation time
        cls.logged = message("logged", cls.two_years_ago)
        cls.unlogged = message("unlogged")
        # created outside the admin and changed there twice later on
        cls.changed = message("changed", cls.now - datetime.timedelta(days=180), cls.one_year_ago)
        cls.newest = message("newest")
        # an entry about some other kind of object is ignored
        log(user_type, cls.newest.pk, cls.two_years_ago)

    def test_created_at_backfilled(self):
        migration.backfill_created_at(apps, None)
        created = dict(Message.objects.values_list("pk", "created_at"))

        self.assertEqual(created[self.logged.pk], self.two_years_ago)
        self.assertEqual(created[self.changed.pk], self.one_year_ago)
        # no entry: the next newer message's time is an upper bound
        self.assertEqual(created[self.unlogged.pk], self.one_year_ago)
        # no entry and nothing newer: the time of the migration
        self.assertGreaterEqual(created[self.newest.pk], self.now)


class MessageSendStateMigrationTestCase(TestCase):
    """A message sent before messages were sent by a task is marked ``sent``."""

    def test_sent_messages_marked(self):
        sent = Message.objects.create(subject="sent", content="Body", sent=True)
        draft = Message.objects.create(subject="draft", content="Body")
        import_module("mailer.migrations.0018_message_send_state").mark_sent(apps, None)
        sent.refresh_from_db()
        draft.refresh_from_db()
        self.assertEqual(sent.send_state, Message.SENT)
        self.assertEqual(draft.send_state, "")
