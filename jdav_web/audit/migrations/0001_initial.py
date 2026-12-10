"""The audit trail's table, and the nightly prune (see ``audit.tasks.prune_audit_log``).

The beat entry is created here rather than left to the periodic-task admin, so
that the retention periods hold from the first night on.
"""

import django.core.serializers.json
import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations
from django.db import models

TASK_NAME = "audit: prune audit log"


def create_schedule(apps, schema_editor):
    CrontabSchedule = apps.get_model("django_celery_beat", "CrontabSchedule")
    PeriodicTask = apps.get_model("django_celery_beat", "PeriodicTask")
    schedule, _created = CrontabSchedule.objects.get_or_create(
        minute="15", hour="4", day_of_week="*", day_of_month="*", month_of_year="*"
    )
    PeriodicTask.objects.update_or_create(
        name=TASK_NAME,
        defaults={
            "crontab": schedule,
            "task": "audit.tasks.prune_audit_log",
            "enabled": True,
        },
    )


def remove_schedule(apps, schema_editor):
    PeriodicTask = apps.get_model("django_celery_beat", "PeriodicTask")
    PeriodicTask.objects.filter(name=TASK_NAME).delete()


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("django_celery_beat", "0019_alter_periodictasks_options"),
    ]

    operations = [
        migrations.CreateModel(
            name="AuditEntry",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                (
                    "timestamp",
                    models.DateTimeField(default=django.utils.timezone.now, verbose_name="Time"),
                ),
                (
                    "kind",
                    models.CharField(
                        choices=[("write", "Write"), ("read", "Read"), ("event", "Event")],
                        max_length=5,
                        verbose_name="Kind",
                    ),
                ),
                ("action", models.CharField(max_length=64, verbose_name="Action")),
                ("model", models.CharField(blank=True, max_length=100, verbose_name="Model")),
                (
                    "object_id",
                    models.CharField(blank=True, max_length=64, verbose_name="Object ID"),
                ),
                ("actor_label", models.CharField(blank=True, max_length=150, verbose_name="Actor")),
                ("client", models.CharField(blank=True, max_length=100, verbose_name="Client")),
                (
                    "ip",
                    models.GenericIPAddressField(blank=True, null=True, verbose_name="IP address"),
                ),
                (
                    "user_agent",
                    models.CharField(blank=True, max_length=255, verbose_name="User agent"),
                ),
                (
                    "request_id",
                    models.CharField(blank=True, max_length=32, verbose_name="Request ID"),
                ),
                ("path", models.CharField(blank=True, max_length=255, verbose_name="Endpoint")),
                (
                    "data",
                    models.JSONField(
                        blank=True,
                        default=dict,
                        encoder=django.core.serializers.json.DjangoJSONEncoder,
                        verbose_name="Details",
                    ),
                ),
                (
                    "actor",
                    models.ForeignKey(
                        blank=True,
                        db_constraint=False,
                        db_index=False,
                        null=True,
                        on_delete=django.db.models.deletion.DO_NOTHING,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="User",
                    ),
                ),
            ],
            options={
                "verbose_name": "Audit entry",
                "verbose_name_plural": "Audit log",
                "default_permissions": ("view",),
                "indexes": [
                    models.Index(fields=["model", "object_id", "timestamp"], name="audit_object"),
                    models.Index(fields=["actor", "timestamp"], name="audit_actor"),
                    models.Index(fields=["timestamp"], name="audit_time"),
                    models.Index(fields=["kind", "timestamp"], name="audit_kind"),
                    models.Index(fields=["action", "timestamp"], name="audit_action"),
                    models.Index(fields=["request_id"], name="audit_request"),
                ],
            },
        ),
        migrations.RunPython(create_schedule, remove_schedule),
    ]
