"""The trail names an object by its model and id only.

Entries written before this held ``str(instance)`` for deletes and events,
which can be a member's name, an e-mail address, a token's or a second
factor's name, or a registration password. A failed sign-in held the user
name that was tried, which may be an e-mail address or a mistyped password.
The column is dropped and the tried user names are blanked.
"""

from django.db import migrations


def blank(apps, schema_editor):
    AuditEntry = apps.get_model("audit", "AuditEntry")
    AuditEntry.objects.filter(action="auth.login_failed", actor__isnull=True).exclude(
        actor_label=""
    ).update(actor_label="")


class Migration(migrations.Migration):
    dependencies = [("audit", "0003_field_names_only")]

    operations = [
        migrations.RunPython(blank, migrations.RunPython.noop),
        migrations.RemoveField(model_name="auditentry", name="object_repr"),
    ]
