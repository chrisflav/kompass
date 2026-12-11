"""``Message.send_state``: how the latest send of a message went (T4, D-T3).

Messages are now sent by a Celery task. A message already sent is marked
``sent``, every other one has never been sent.
"""

from django.db import migrations
from django.db import models


def mark_sent(apps, schema_editor):
    Message = apps.get_model("mailer", "Message")
    Message.objects.filter(sent=True).update(send_state="sent")


class Migration(migrations.Migration):
    dependencies = [
        ("mailer", "0017_default_excursion_invitation_template"),
    ]

    operations = [
        migrations.AddField(
            model_name="message",
            name="send_state",
            field=models.CharField(
                blank=True,
                choices=[
                    ("", "Not sent"),
                    ("queued", "Queued"),
                    ("sending", "Being sent"),
                    ("sent", "Sent"),
                    ("partly_sent", "Partly sent"),
                    ("failed", "Failed"),
                ],
                default="",
                max_length=16,
                verbose_name="sending",
            ),
        ),
        migrations.AddField(
            model_name="message",
            name="send_state_changed_at",
            field=models.DateTimeField(
                blank=True, null=True, verbose_name="sending state changed at"
            ),
        ),
        migrations.RunPython(mark_sent, migrations.RunPython.noop),
    ]
