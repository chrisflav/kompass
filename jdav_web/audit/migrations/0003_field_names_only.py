"""The trail stores which fields changed, never their values.

Entries written before this held old and new values of an update, the values of
a create and of a ``QuerySet.update``, and personal values in a few events; they
are reduced to the field names here. Entries of a proxy model are moved to its
concrete model, as new ones are. The index of its own on ``actor`` goes: the one
on (actor, timestamp) serves every lookup.
"""

from django.conf import settings
from django.db import migrations
from django.db import models

#: Event data that held personal values (or a user's own labels).
EVENT_KEYS = {
    "member.email_confirmed": {"email"},
    "auth.login_failed": {"username"},
    "auth.two_factor_removed": {"factor"},
}

BATCH = 1000


def names_only(entry):
    """``entry.data`` without values, or ``None`` where it holds none."""
    data = entry.data
    if not isinstance(data, dict):
        return None
    if entry.kind == "write":
        stripped = {k: v for k, v in data.items() if k not in ("changes", "values")}
        if isinstance(data.get("changes"), dict):
            stripped["fields"] = sorted(data["changes"])
        elif isinstance(data.get("values"), dict) and entry.action == "bulk_update":
            stripped["fields"] = sorted(data["values"])
    elif entry.kind == "event" and entry.action in EVENT_KEYS:
        stripped = {k: v for k, v in data.items() if k not in EVENT_KEYS[entry.action]}
    else:
        return None
    return stripped if stripped != data else None


def concrete(apps, label):
    """The concrete model's label for a proxy's ``label``, else ``None``."""
    try:
        model = apps.get_model(label)
    except (LookupError, ValueError):
        return None
    if not model._meta.proxy:
        return None
    return model._meta.concrete_model._meta.label_lower


def strip_values(apps, schema_editor):
    AuditEntry = apps.get_model("audit", "AuditEntry")
    entries = AuditEntry.objects.filter(kind__in=["write", "event"]).only(
        "id", "kind", "action", "data"
    )
    last = 0
    while True:
        batch = list(entries.filter(id__gt=last).order_by("id")[:BATCH])
        if not batch:
            break
        last = batch[-1].id
        for entry in batch:
            data = names_only(entry)
            if data is not None:
                AuditEntry.objects.filter(id=entry.id).update(data=data)
    for label in AuditEntry.objects.values_list("model", flat=True).distinct():
        target = concrete(apps, label) if label else None
        if target:
            for entry in AuditEntry.objects.filter(model=label).only("id", "data").iterator():
                data = dict(entry.data) if isinstance(entry.data, dict) else {}
                data["proxy"] = label
                AuditEntry.objects.filter(id=entry.id).update(model=target, data=data)


class Migration(migrations.Migration):
    dependencies = [
        ("audit", "0002_schedule_prune"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AlterField(
            model_name="auditentry",
            name="actor",
            field=models.ForeignKey(
                blank=True,
                db_constraint=False,
                db_index=False,
                null=True,
                on_delete=models.deletion.DO_NOTHING,
                related_name="+",
                to=settings.AUTH_USER_MODEL,
                verbose_name="User",
            ),
        ),
        migrations.RunPython(strip_values, migrations.RunPython.noop),
    ]
