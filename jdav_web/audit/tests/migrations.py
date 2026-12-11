from importlib import import_module

from django.apps.registry import Apps
from django.db import connection
from django.db import models
from finance.tests.migrations import MigrationTestCase


def jet_bookmark_model():
    """django-jet's bookmarks, as the admin's sidebar left them."""

    class Bookmark(models.Model):
        url = models.URLField()

        class Meta:
            apps = Apps()
            app_label = "jet"
            db_table = "jet_bookmark"

    return Bookmark


class DropAdminTablesMigrationTestCase(MigrationTestCase):
    """``0003`` drops what the admin and django-jet left in a database they ran on.

    There is no ``jet_pinnedapplication`` here: a table that is not there is
    left alone, as in a new database.
    """

    migrate_from = [("audit", "0002_import_admin_log")]

    @classmethod
    def setUpOldData(cls, apps):
        LogEntry = import_module("audit.migrations.0002_import_admin_log").log_entry_model()
        with connection.schema_editor() as editor:
            editor.create_model(LogEntry)
            editor.create_model(jet_bookmark_model())
        ContentType = apps.get_model("contenttypes", "ContentType")
        Permission = apps.get_model("auth", "Permission")
        Group = apps.get_model("auth", "Group")
        log_type = ContentType.objects.create(app_label="admin", model="logentry")
        ContentType.objects.create(app_label="jet", model="bookmark")
        permission = Permission.objects.create(
            content_type=log_type, codename="view_logentry", name="Can view log entry"
        )
        cls.group = Group.objects.create(name="Altes Admin-Recht")
        cls.group.permissions.add(permission)

    def test_the_tables_are_gone(self):
        tables = connection.introspection.table_names()
        self.assertNotIn("django_admin_log", tables)
        self.assertNotIn("jet_bookmark", tables)

    def test_the_content_types_and_permissions_are_gone(self):
        ContentType = self.apps.get_model("contenttypes", "ContentType")
        Group = self.apps.get_model("auth", "Group")
        self.assertFalse(ContentType.objects.filter(app_label__in=["admin", "jet"]).exists())
        self.assertFalse(Group.objects.get(pk=self.group.pk).permissions.exists())
