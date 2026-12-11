"""A delivery is unique per event (one ``notify.emit``) rather than per object.

So the next event about the same object notifies again, while a retried
dispatch of one event still sends nothing twice. Existing rows get an event of
their own each. Going back, the rows of later events about the same object
are dropped, the earliest kept, so the old constraint can hold again.
"""

import uuid

from django.db import migrations
from django.db import models


def fill_events(apps, schema_editor):
    NotificationDelivery = apps.get_model("notify", "NotificationDelivery")
    for delivery in NotificationDelivery.objects.only("pk"):
        NotificationDelivery.objects.filter(pk=delivery.pk).update(event=uuid.uuid4().hex)


def dedupe(apps, schema_editor):
    """Keep the earliest delivery per (rule, content type, object, member)."""
    NotificationDelivery = apps.get_model("notify", "NotificationDelivery")
    seen, later = set(), []
    for delivery in NotificationDelivery.objects.order_by("created_at", "pk").values(
        "pk", "rule", "content_type", "object_id", "member"
    ):
        key = (
            delivery["rule"],
            delivery["content_type"],
            delivery["object_id"],
            delivery["member"],
        )
        if key in seen:
            later.append(delivery["pk"])
        seen.add(key)
    NotificationDelivery.objects.filter(pk__in=later).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("notify", "0002_schedule_digests_and_pruning"),
    ]

    operations = [
        migrations.AddField(
            model_name="notificationdelivery",
            name="event",
            field=models.CharField(default="", max_length=32),
            preserve_default=False,
        ),
        migrations.RunPython(fill_events, migrations.RunPython.noop),
        migrations.RemoveConstraint(
            model_name="notificationdelivery",
            name="notify_delivery_unique",
        ),
        migrations.RunPython(migrations.RunPython.noop, dedupe),
        migrations.AddConstraint(
            model_name="notificationdelivery",
            constraint=models.UniqueConstraint(
                fields=("rule", "event", "member"), name="notify_delivery_event_unique"
            ),
        ),
    ]
