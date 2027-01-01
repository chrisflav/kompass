"""Today's grants become roles (section 3.1 of the permission redesign).

The import compares every account's rights before and after and refuses, with
nothing written, if an account would lose one or a codename the mapping
doesn't know is granted; the message is the comparison. ``manage.py
access_import --dry-run`` prints the same comparison without writing, for
running before the upgrade.
"""

from django.db import migrations


def forwards(apps, schema_editor):
    from access import importer

    importer.run(apps)


class Migration(migrations.Migration):
    dependencies = [
        ("access", "0002_drop_member_scope_add_role_origin"),
        ("auth", "0012_alter_user_first_name_max_length"),
        ("members", "0072_anonymisedsnapshotlock"),
        ("finance", "0032_approval_withdrawn"),
        ("logindata", "0009_personalaccesstoken_anonymised"),
    ]

    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
