# Messages had no timestamp so far. The creation time of an existing message is
# recovered from the admin log where it has one: the first entry about it is its
# creation, or an upper bound for messages created outside the admin. Messages
# without any entry take the time of the next newer message (ids grow with
# time), and the newest ones the time of this migration. Each estimate is at or
# after the real creation, so a recent message is never dated as an old one.
#
# The admin log is read from its table: the admin was removed in 3.0, and with
# it its models and migrations (see audit.0002_import_admin_log). Without that
# table (a new database) no message has an entry.

from django.apps.registry import Apps
from django.db import migrations
from django.db import models
from django.db.models import Min
from django.utils import timezone


def log_entry_model():
    """The admin's ``LogEntry``, over its table, in an app registry of its own."""

    class LogEntry(models.Model):
        action_time = models.DateTimeField()
        content_type_id = models.IntegerField(null=True)
        object_id = models.TextField(null=True)

        class Meta:
            apps = Apps()
            app_label = "admin"
            db_table = "django_admin_log"
            managed = False

    return LogEntry


def backfill_created_at(apps, schema_editor):
    Message = apps.get_model("mailer", "Message")
    ContentType = apps.get_model("contenttypes", "ContentType")
    logged = {}
    content_type = ContentType.objects.filter(app_label="mailer", model="message").first()
    tables = schema_editor.connection.introspection.table_names()
    if content_type is not None and "django_admin_log" in tables:
        first_entries = (
            log_entry_model()
            .objects.filter(content_type_id=content_type.pk, object_id__isnull=False)
            .order_by()
            .values("object_id")
            .annotate(first=Min("action_time"))
            .values_list("object_id", "first")
        )
        # A crash here would leave the column added but the migration
        # unrecorded on MariaDB (no transactional DDL), so skip odd ids.
        logged = {int(pk): first for pk, first in first_entries if pk and pk.isdigit()}
    later = timezone.now()
    messages = list(Message.objects.order_by("-id").only("id"))
    for message in messages:
        later = min(logged.get(message.pk, later), later)
        message.created_at = later
    Message.objects.bulk_update(messages, ["created_at"], batch_size=500)


class Migration(migrations.Migration):
    dependencies = [
        ("contenttypes", "0002_remove_content_type_name"),
        ("mailer", "0010_alter_emailaddress_internal_only"),
    ]

    operations = [
        migrations.AddField(
            model_name="message",
            name="created_at",
            field=models.DateTimeField(null=True, verbose_name="created"),
        ),
        migrations.RunPython(backfill_created_at, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="message",
            name="created_at",
            field=models.DateTimeField(auto_now_add=True, verbose_name="created"),
        ),
    ]
