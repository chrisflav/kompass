"""Helpers for tests that look at the audit trail."""

import contextlib
from importlib import import_module

from django.db import connection
from django.db.models import Max

from . import context
from .models import AuditEntry


class AuditTestMixin:
    """For a ``TestCase``: ``recorded()`` collects what a block adds to the trail.

    Writes are only collected once their transaction commits, which a
    ``TestCase`` never does; ``recorded`` runs the commit callbacks at the end
    of the block, as a commit would.
    """

    @contextlib.contextmanager
    def recorded(self):
        before = AuditEntry.objects.aggregate(last=Max("id"))["last"] or 0
        entries = []
        with self.captureOnCommitCallbacks(execute=True):
            yield entries
        context.reads.flush()
        entries.extend(AuditEntry.objects.filter(id__gt=before).order_by("id"))

    def assertEvent(self, entries, name, obj=None):
        """The one entry of event ``name`` (about ``obj``) among ``entries``."""
        found = [e for e in entries if e.kind == AuditEntry.EVENT and e.action == name]
        if obj is not None:
            found = [e for e in found if e.object_id == str(obj.pk)]
        self.assertEqual(len(found), 1, [(e.action, e.object_id) for e in entries])
        return found[0]

    def assertNotStored(self, entry, *values):
        """None of ``values`` is in any column of ``entry``."""
        stored = str(AuditEntry.objects.filter(pk=entry.pk).values().get())
        for value in values:
            self.assertNotIn(value, stored)

    def assertWrite(self, entries, obj, action="update"):
        """The one write ``action`` on ``obj`` among ``entries``."""
        found = [
            e
            for e in entries
            if e.kind == AuditEntry.WRITE
            and e.action == action
            and e.model == obj._meta.label_lower
            and e.object_id == str(obj.pk)
        ]
        self.assertEqual(len(found), 1, [(e.action, e.model, e.object_id) for e in entries])
        return found[0]


class AdminLogTableMixin:
    """For a ``TestCase``: the old admin's ``django_admin_log``, as ``cls.LogEntry``.

    The admin is gone, and with it the table in a new database; the migrations
    that read what an older one still has are tested against this one. It is
    created before the class's transaction and dropped after it, as MySQL
    commits on every schema change.
    """

    @classmethod
    def setUpClass(cls):
        cls.LogEntry = import_module("audit.migrations.0002_import_admin_log").log_entry_model()
        with connection.schema_editor() as editor:
            editor.create_model(cls.LogEntry)
        cls.addClassCleanup(cls._drop_admin_log)
        super().setUpClass()

    @classmethod
    def _drop_admin_log(cls):
        with connection.schema_editor() as editor:
            editor.delete_model(cls.LogEntry)
