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

    def setUp(self):
        user = User.objects.create(username="logger")
        message_type = ContentType.objects.get_for_model(Message)
        user_type = ContentType.objects.get_for_model(User)
        self.now = timezone.now()
        self.two_years_ago = self.now - datetime.timedelta(days=730)
        self.one_year_ago = self.now - datetime.timedelta(days=365)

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
        self.logged = message("logged", self.two_years_ago)
        self.unlogged = message("unlogged")
        # created outside the admin and changed there twice later on
        self.changed = message(
            "changed", self.now - datetime.timedelta(days=180), self.one_year_ago
        )
        self.newest = message("newest")
        # an entry about some other kind of object is ignored
        log(user_type, self.newest.pk, self.two_years_ago)

    def test_created_at_backfilled(self):
        migration.backfill_created_at(apps, None)
        created = dict(Message.objects.values_list("pk", "created_at"))

        self.assertEqual(created[self.logged.pk], self.two_years_ago)
        self.assertEqual(created[self.changed.pk], self.one_year_ago)
        # no entry: the next newer message's time is an upper bound
        self.assertEqual(created[self.unlogged.pk], self.one_year_ago)
        # no entry and nothing newer: the time of the migration
        self.assertGreaterEqual(created[self.newest.pk], self.now)
