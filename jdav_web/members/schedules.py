"""The beat entries of the members tasks, kept after ``migrate``.

Until 3.0 these were created by hand in the admin's periodic-task pages. With the admin gone,
``ensure_beat_schedules`` creates them after every ``migrate`` (which every start of the master
container runs) at the times of day ``[schedules]`` in ``settings.toml`` gives, in ``TIME_ZONE``,
so changing a time there takes effect on the next start. An entry made by hand for the same task is taken over (renamed
and rescheduled) rather than duplicated; further ones are left alone.

The anonymised snapshots (``members.anonymised``) are taken daily too; whether the feature is on
is checked by the task itself, so that expired snapshots are deleted while it is off.

The crisis intervention lists always go out at midnight: the leaders' heads-up names that time
(``Freizeit.notify_leaders_crisis_intervention_list``).
"""

from django.apps import apps as global_apps
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.utils import timezone

MIDNIGHT = "00:00"
FIELDS = ["name", "task", "enabled", "crontab_id", "interval_id", "solar_id", "clocked_id"]

#: (name of the beat entry, task, setting with the time of day or ``None`` for midnight)
SCHEDULES = [
    (
        "members: ask waiters to confirm",
        "members.tasks.ask_for_waiting_confirmation",
        "WAITING_CONFIRMATION_TIME",
    ),
    (
        "members: notify leaders of crisis intervention lists",
        "members.tasks.send_notification_crisis_intervention_list",
        "CRISIS_INTERVENTION_NOTIFICATION_TIME",
    ),
    (
        "members: send crisis intervention lists",
        "members.tasks.send_crisis_intervention_list",
        None,
    ),
    (
        "members: take anonymised snapshots",
        "members.tasks.take_anonymised_snapshots",
        "ANONYMISED_SNAPSHOTS_TIME",
    ),
]


def parse_time(setting, value):
    """``"HH:MM"`` as ``(hour, minute)`` strings for a crontab, ``None`` if empty (off)."""
    if value == "":
        return None
    try:
        hour, minute = (int(part) for part in str(value).split(":"))
    except ValueError:
        hour = minute = -1
    if not (0 <= hour < 24 and 0 <= minute < 60):
        raise ImproperlyConfigured(
            f'{setting} must be a time of day like "07:30", or "" to switch the task off; got {value!r}.'
        )
    return str(hour), str(minute)


def ensure_beat_schedules(sender, using, apps=global_apps, **kwargs):
    """Create or update the beat entries of ``SCHEDULES``. Connected in ``MembersConfig.ready``."""
    try:
        CrontabSchedule = apps.get_model("django_celery_beat", "CrontabSchedule")
        PeriodicTask = apps.get_model("django_celery_beat", "PeriodicTask")
        PeriodicTasks = apps.get_model("django_celery_beat", "PeriodicTasks")
    except LookupError:
        return
    entries = PeriodicTask.objects.using(using)
    changed = False
    for name, task, setting in SCHEDULES:
        time = parse_time(setting, getattr(settings, setting) if setting else MIDNIGHT)
        entry = (
            entries.filter(name=name).first() or entries.filter(task=task).order_by("pk").first()
        )
        if entry is None:
            if time is None:
                continue  # switched off before it ever existed
            entry = PeriodicTask(name=name, task=task)
        before = [getattr(entry, field) for field in FIELDS] if entry.pk else None
        if time is not None:
            hour, minute = time
            entry.crontab, _created = CrontabSchedule.objects.using(using).get_or_create(
                minute=minute,
                hour=hour,
                day_of_week="*",
                day_of_month="*",
                month_of_year="*",
                timezone=settings.TIME_ZONE,
            )
            entry.interval = entry.solar = entry.clocked = None
        entry.name = name
        entry.task = task
        entry.enabled = time is not None
        if [getattr(entry, field) for field in FIELDS] != before:
            entry.save(using=using)
            changed = True
    if changed:
        # What ``PeriodicTask.save`` does, which the migrated state's model doesn't: tell beat.
        PeriodicTasks.objects.using(using).update_or_create(
            ident=1, defaults={"last_update": timezone.now()}
        )
