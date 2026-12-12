"""Carry the Django admin's history (``django_admin_log``) over into the audit trail.

Every ``LogEntry`` becomes a ``write`` entry, so the history of an object
reaches back before the audit trail existed, and survives the admin's
removal. They are marked with the client ``admin``. The log is read from its
table, ``django_admin_log``, which the admin left behind when it was removed in
3.0 (``0003_drop_admin_tables`` drops it after this). Without that table (a
database the admin never ran on), there is nothing to carry over.

An entry keeps what an entry of the trail keeps, and nothing more: who, when,
which object (model and id: not the admin's ``object_repr``, which is a name),
and the names of the fields that changed. The admin's ``change_message`` is
JSON (``[{"changed": {"fields": ["E-Mail"]}}, {"added": {"name": "Notfallkontakt",
"object": "Hans Müller"}}]``) naming the fields by their *labels*; they are
turned back into field names (``{"fields": ["email"]}``), and a label that names
no field of the model is left out. An inline object added, changed or deleted
is kept as its model only (``{"inlines": [{"action": "added", "model":
"members.emergencycontact"}]}``), never its name or description. A message
that is no such JSON (a custom text) is not kept.

An entry of a proxy model (``StatementSubmitted``, ``MemberUnconfirmedProxy``,
``LoginDatum`` …) is filed under its concrete model, as the trail does, so that
an object has one history. The import runs in one transaction (MySQL runs a
migration without one) and only once: rows of the client ``admin`` already
there mean it ran.
"""

import json

from django.apps.registry import Apps
from django.conf import settings
from django.db import migrations
from django.db import models
from django.db import transaction
from django.utils import translation

ACTIONS = {1: "create", 2: "update", 3: "delete"}
CLIENT = "admin"
BATCH = 2000


def log_entry_model():
    """The admin's ``LogEntry``, over its table, without the admin installed.

    Registered with an empty app registry of its own, so it is known to no
    migration state and to nothing else in Kompass.
    """

    class LogEntry(models.Model):
        action_time = models.DateTimeField()
        user_id = models.IntegerField()
        content_type_id = models.IntegerField(null=True)
        object_id = models.TextField(null=True)
        action_flag = models.PositiveSmallIntegerField()
        change_message = models.TextField(blank=True)

        class Meta:
            apps = Apps()
            app_label = "admin"
            db_table = "django_admin_log"
            managed = False

    return LogEntry


def admin_log(connection):
    """``log_entry_model()`` where ``connection`` has the admin's table, else ``None``."""
    if "django_admin_log" not in connection.introspection.table_names():
        return None
    return log_entry_model()


def concrete_label(app_label, model):
    """``app_label.model`` of the concrete model of a content type's model."""
    from django.apps import apps as live

    try:
        return live.get_model(app_label, model)._meta.concrete_model._meta.label_lower
    except LookupError:
        # A model no longer there: its history keeps the name it had.
        return f"{app_label}.{model}"


def _model(label):
    from django.apps import apps as live

    try:
        return live.get_model(label)
    except (LookupError, ValueError):
        return None


def _key(text):
    """``text`` in the forms a label was logged in: as is, and lower case."""
    return str(text).strip().lower()


def field_names(label):
    """``{label as logged: field name}`` for the fields of model ``label``, in
    the site's language and in English (the language a label was logged in)."""
    model = _model(label)
    if model is None:
        return {}
    names = {}
    for language in ("en", settings.LANGUAGE_CODE):
        with translation.override(language):
            for field in model._meta.get_fields():
                if hasattr(field, "verbose_name") and not field.auto_created:
                    names[_key(field.verbose_name)] = field.name
                    names[_key(field.name)] = field.name
    return names


def related_models(label):
    """``{verbose name as logged: model label}`` of the models that can be inlines
    of model ``label`` (those with a relation to it), in both languages."""
    from django.apps import apps as live

    model = _model(label)
    if model is None:
        return {}
    found = {}
    for other in live.get_models():
        if not any(
            f.is_relation and f.related_model is model and f.concrete
            for f in other._meta.get_fields()
        ):
            continue
        for language in ("en", settings.LANGUAGE_CODE):
            with translation.override(language):
                found[_key(other._meta.verbose_name)] = other._meta.label_lower
    return found


def reduced(message, fields, related):
    """The details of an entry with the admin's ``message``: field names and
    inline models, no names, labels or texts."""
    try:
        parts = json.loads(message)
    except ValueError:
        return {}
    if not isinstance(parts, list):
        return {}
    changed, inlines = [], []
    for part in parts:
        if not isinstance(part, dict):
            continue
        for action, detail in part.items():
            if action not in ("added", "changed", "deleted") or not isinstance(detail, dict):
                continue
            if "name" in detail:
                model = related.get(_key(detail["name"]))
                if model:
                    inlines.append({"action": action, "model": model})
            elif action == "changed":
                for name in detail.get("fields") or []:
                    field = fields.get(_key(name))
                    if field and field not in changed:
                        changed.append(field)
    data = {}
    if changed:
        data["fields"] = changed
    if inlines:
        data["inlines"] = inlines
    return data


def import_admin_log(apps, schema_editor):
    LogEntry = admin_log(schema_editor.connection)
    if LogEntry is None:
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
    fields, related = {}, {}
    batch = []
    for log in LogEntry.objects.order_by("pk").iterator(chunk_size=BATCH):
        model = labels.get(log.content_type_id, "")
        data = {}
        if log.change_message:
            if model not in fields:
                fields[model], related[model] = field_names(model), related_models(model)
            data = reduced(log.change_message, fields[model], related[model])
        batch.append(
            AuditEntry(
                timestamp=log.action_time,
                kind="write",
                action=ACTIONS.get(log.action_flag, "update"),
                model=model,
                object_id=(log.object_id or "")[:64],
                actor_id=log.user_id,
                actor_label=names.get(log.user_id, ""),
                client=CLIENT,
                data=data,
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
        ("audit", "0001_initial"),
        ("contenttypes", "0002_remove_content_type_name"),
        ("auth", "0012_alter_user_first_name_max_length"),
    ]

    operations = [
        migrations.RunPython(import_admin_log, remove_imported),
    ]
