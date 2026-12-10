"""Helpers for tests that look at the audit trail."""

import contextlib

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
