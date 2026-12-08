import datetime

from celery import shared_task
from django.conf import settings
from django.db.models import Q
from django.utils import timezone

from .models import DeliveryAttempt


@shared_task
def prune_delivery_attempts():
    """Once a day: forget forwarded copies older than the retention period.

    Every forwarded copy leaves a row behind, so without this the delivery log
    grows with every mail for good. A copy is kept as long as it may still
    suppress a redelivery (``MAIL_DUPLICATE_WINDOW_DAYS``), counted from the
    last time it was sent or refused. Returns the number of rows deleted.
    """
    days = max(settings.MAIL_DELIVERY_ATTEMPT_RETENTION_DAYS, settings.MAIL_DUPLICATE_WINDOW_DAYS)
    cutoff = timezone.now() - datetime.timedelta(days=days)
    deleted, _per_model = DeliveryAttempt.objects.filter(
        Q(sent_at__isnull=True) | Q(sent_at__lt=cutoff),
        Q(bounced_at__isnull=True) | Q(bounced_at__lt=cutoff),
        created_at__lt=cutoff,
    ).delete()
    return deleted
