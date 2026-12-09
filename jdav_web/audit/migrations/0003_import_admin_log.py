"""Carry the Django admin's history (``django_admin_log``) over into the audit trail.

Every ``LogEntry`` becomes a ``write`` entry, so the history of an object
reaches back before the audit trail existed, and survives the admin's
removal. They are marked with the client ``admin`` and keep the admin's own
description in ``data["message"]``. Without the admin's models (the admin
removed before this ran), there is nothing to carry over.
"""

from django.db import migrations

ACTIONS = {1: "create", 2: "update", 3: "delete"}
CLIENT = "admin"
BATCH = 2000


def import_admin_log(apps, schema_editor):
    try:
        LogEntry = apps.get_model("admin", "LogEntry")
    except LookupError:
        return
    AuditEntry = apps.get_model("audit", "AuditEntry")
    ContentType = apps.get_model("contenttypes", "ContentType")
    User = apps.get_model("auth", "User")
    labels = {ct.pk: f"{ct.app_label}.{ct.model}" for ct in ContentType.objects.all()}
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
        ("audit", "0002_schedule_prune"),
        ("contenttypes", "0002_remove_content_type_name"),
        ("auth", "0012_alter_user_first_name_max_length"),
    ]

    operations = [
        migrations.RunPython(import_admin_log, remove_imported),
    ]
