"""Send the daily digests every morning and prune the delivery table every night.

The beat entries are created here rather than left to the periodic-task admin,
as ``mailer/migrations/0014_schedule_prune_delivery_attempts.py`` does.
"""

from django.db import migrations

TASKS = [
    # name, task, minute, hour
    ("notify: send daily digests", "notify.tasks.send_digests", "0", "7"),
    ("notify: prune deliveries", "notify.tasks.prune_deliveries", "50", "3"),
]


def create_schedules(apps, schema_editor):
    CrontabSchedule = apps.get_model("django_celery_beat", "CrontabSchedule")
    PeriodicTask = apps.get_model("django_celery_beat", "PeriodicTask")
    for name, task, minute, hour in TASKS:
        schedule, _created = CrontabSchedule.objects.get_or_create(
            minute=minute, hour=hour, day_of_week="*", day_of_month="*", month_of_year="*"
        )
        PeriodicTask.objects.update_or_create(
            name=name, defaults={"crontab": schedule, "task": task, "enabled": True}
        )


def remove_schedules(apps, schema_editor):
    PeriodicTask = apps.get_model("django_celery_beat", "PeriodicTask")
    PeriodicTask.objects.filter(name__in=[name for name, *_rest in TASKS]).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("notify", "0001_initial"),
        ("django_celery_beat", "0019_alter_periodictasks_options"),
    ]

    operations = [
        migrations.RunPython(create_schedules, remove_schedules),
    ]
