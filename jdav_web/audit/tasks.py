import datetime

from celery import shared_task
from django.conf import settings
from django.utils import timezone

from .models import AuditEntry

#: Rows deleted per statement, so that pruning never holds a long lock.
BATCH = 5000

#: The client of the Django admin's history, imported by ``audit.0002_import_admin_log``.
IMPORTED = "admin"


def _delete(queryset):
    deleted = 0
    while True:
        ids = list(queryset.values_list("id", flat=True)[:BATCH])
        if not ids:
            return deleted
        deleted += AuditEntry.objects.filter(id__in=ids).delete()[0]


@shared_task
def prune_audit_log():
    """Once a night: delete what is older than the retention periods.

    Reads are kept for ``[audit] read_retention_days``, everything for
    ``[audit] retention_days``; 0 keeps them for good. The history imported
    from the Django admin is kept for good: it is all there is of an object's
    history before the trail. Returns the number of rows deleted.
    """
    now = timezone.now()
    deleted = 0
    if settings.AUDIT_READ_RETENTION_DAYS:
        cutoff = now - datetime.timedelta(days=settings.AUDIT_READ_RETENTION_DAYS)
        deleted += _delete(AuditEntry.objects.filter(kind=AuditEntry.READ, timestamp__lt=cutoff))
    if settings.AUDIT_RETENTION_DAYS:
        cutoff = now - datetime.timedelta(days=settings.AUDIT_RETENTION_DAYS)
        deleted += _delete(
            AuditEntry.objects.filter(timestamp__lt=cutoff).exclude(
                kind=AuditEntry.WRITE, client=IMPORTED
            )
        )
    return deleted
