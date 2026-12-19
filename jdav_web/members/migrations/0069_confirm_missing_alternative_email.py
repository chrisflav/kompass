from django.db import migrations
from django.db.models import Q


def confirm_missing_alternative_email(apps, schema_editor):
    """Registrations whose alternative email was cleared before ``Member.save``
    started confirming an empty one still carry the pending flag, which blocks
    their confirmation for good.

    The historical model lacks ``all_objects``; its base manager is just as
    unfiltered, so unconfirmed registrations are included."""
    Member = apps.get_model("members", "Member")
    Member._base_manager.filter(
        Q(alternative_email__isnull=True) | Q(alternative_email=""),
        confirmed_alternative_mail=False,
    ).update(confirmed_alternative_mail=True, confirm_alternative_mail_key="")


class Migration(migrations.Migration):
    dependencies = [
        ("members", "0068_invitation_note"),
    ]

    operations = [
        migrations.RunPython(confirm_missing_alternative_email, migrations.RunPython.noop),
    ]
