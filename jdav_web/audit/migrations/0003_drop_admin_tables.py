"""Drop the tables the Django admin and django-jet left behind when 3.0 removed them.

``django_admin_log`` was carried over into the trail by ``0002`` (and read by
``mailer.0011``), so it goes once both have run. Kept, it would keep users with
a history in the old admin from being deleted: nothing deletes its rows with
the user any more, and on MySQL its foreign key refuses the deletion. The
bookmarks and pinned applications of django-jet go with it, and so do the
content types of both apps, and with them their permissions, which grant
nothing any more. Not reversible: the admin is not coming back.

Not atomic: MySQL and MariaDB cannot roll back DDL, and Django refuses a
``DROP TABLE`` inside the transaction it would otherwise wrap ``RunPython`` in.
Each step can be repeated, so a migration interrupted halfway simply runs again.
"""

from django.db import migrations
from django.db import transaction

TABLES = ["django_admin_log", "jet_bookmark", "jet_pinnedapplication"]
APPS = ["admin", "jet"]


def drop_admin_tables(apps, schema_editor):
    existing = set(schema_editor.connection.introspection.table_names())
    for table in TABLES:
        if table in existing:
            schema_editor.execute("DROP TABLE {}".format(schema_editor.quote_name(table)))
    ContentType = apps.get_model("contenttypes", "ContentType")
    with transaction.atomic(using=schema_editor.connection.alias):
        ContentType.objects.filter(app_label__in=APPS).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("audit", "0002_import_admin_log"),
        ("mailer", "0011_message_created_at"),
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [
        migrations.RunPython(drop_admin_tables, migrations.RunPython.noop, atomic=False),
    ]
