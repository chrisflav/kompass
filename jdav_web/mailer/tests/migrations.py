import datetime
from importlib import import_module
from types import SimpleNamespace

from audit.testing import AdminLogTableMixin
from django.apps import apps
from django.contrib.auth.models import User
from django.contrib.contenttypes.models import ContentType
from django.db import connection
from django.test import TestCase
from django.utils import timezone
from mailer.models import Message

migration = import_module("mailer.migrations.0011_message_created_at")


class MessageCreatedAtMigrationTestCase(AdminLogTableMixin, TestCase):
    """The creation time of existing messages is recovered from the admin log.

    The back-fill is called directly: it reads and writes only the admin log
    (left behind by the admin, see ``AdminLogTableMixin``), content types and
    ``Message.created_at``, which are the same today as when it ran.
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
            cls.LogEntry.objects.create(
                user_id=user.pk,
                content_type_id=content_type.pk,
                object_id=str(pk),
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
        migration.backfill_created_at(apps, SimpleNamespace(connection=connection))
        created = dict(Message.objects.values_list("pk", "created_at"))

        self.assertEqual(created[self.logged.pk], self.two_years_ago)
        self.assertEqual(created[self.changed.pk], self.one_year_ago)
        # no entry: the next newer message's time is an upper bound
        self.assertEqual(created[self.unlogged.pk], self.one_year_ago)
        # no entry and nothing newer: the time of the migration
        self.assertGreaterEqual(created[self.newest.pk], self.now)


class MessageCreatedAtWithoutAdminLogTestCase(TestCase):
    """A database the admin never ran on has no log: every message takes the next one's time."""

    def test_created_at_backfilled(self):
        older = Message.objects.create(subject="older", content="Body")
        newer = Message.objects.create(subject="newer", content="Body")
        before = timezone.now()
        migration.backfill_created_at(apps, SimpleNamespace(connection=connection))
        older.refresh_from_db()
        newer.refresh_from_db()
        self.assertGreaterEqual(newer.created_at, before)
        self.assertEqual(older.created_at, newer.created_at)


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
