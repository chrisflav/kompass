"""Carry the Django admin's history (``django_admin_log``) over into the audit trail.

Every ``LogEntry`` becomes a ``write`` entry, so the history of an object
reaches back before the audit trail existed, and survives the admin's
removal. They are marked with the client ``admin`` and keep the admin's own
description in ``data["message"]``. Without the admin's models (the admin
removed before this ran), there is nothing to carry over.

An entry of a proxy model (``StatementSubmitted``, ``MemberUnconfirmedProxy``,
``LoginDatum`` …) is filed under its concrete model, as the trail does, so that
an object has one history. The import runs in one transaction (MySQL runs a
migration without one) and only once: rows of the client ``admin`` already
there mean it ran.
"""

from django.db import migrations
from django.db import transaction

ACTIONS = {1: "create", 2: "update", 3: "delete"}
CLIENT = "admin"
BATCH = 2000


def concrete_label(app_label, model):
    """``app_label.model`` of the concrete model of a content type's model."""
    from django.apps import apps as live

    try:
        return live.get_model(app_label, model)._meta.concrete_model._meta.label_lower
    except LookupError:
        # A model no longer there: its history keeps the name it had.
        return f"{app_label}.{model}"


def import_admin_log(apps, schema_editor):
    try:
        LogEntry = apps.get_model("admin", "LogEntry")
    except LookupError:
        return
    AuditEntry = apps.get_model("audit", "AuditEntry")
    if AuditEntry.objects.filter(client=CLIENT).exists():
        return
    with transaction.atomic():
        _import(apps, LogEntry, AuditEntry)


def _import(apps, LogEntry, AuditEntry):
    ContentType = apps.get_model("contenttypes", "ContentType")
    User = apps.get_model("auth", "User")
    labels = {ct.pk: concrete_label(ct.app_label, ct.model) for ct in ContentType.objects.all()}
    names = dict(User.objects.values_list("pk", "username"))
    batch = []
    for log in LogEntry.objects.order_by("pk").iterator(chunk_size=BATCH):
        batch.append(
            AuditEntry(
                timestamp=log.action_time,
                kind="write",
                action=ACTIONS.get(log.action_flag, "update"),
                model=labels.get(log.content_type_id, ""),
                object_id=(log.object_id or "")[:64],
                object_repr=log.object_repr[:200],
                actor_id=log.user_id,
                actor_label=names.get(log.user_id, ""),
                client=CLIENT,
                data={"message": log.change_message} if log.change_message else {},
            )
        )
        if len(batch) == BATCH:
            AuditEntry.objects.bulk_create(batch)
            batch = []
    AuditEntry.objects.bulk_create(batch)


def remove_imported(apps, schema_editor):
    apps.get_model("audit", "AuditEntry").objects.filter(client=CLIENT).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("audit", "0003_field_names_only"),
        ("contenttypes", "0002_remove_content_type_name"),
        ("auth", "0012_alter_user_first_name_max_length"),
    ]

    operations = [
        migrations.RunPython(import_admin_log, remove_imported),
    ]
