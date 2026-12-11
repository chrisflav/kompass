import datetime

from celery import shared_task
from django.conf import settings
from django.db.models import Q
from django.utils import timezone
from django.utils.module_loading import import_string
from members.models import Member

from . import outbox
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


@shared_task
def send_personalised(
    subject,
    body,
    member_ids,
    context,
    *,
    kind,
    sender,
    reply_to=(),
    per_recipient=None,
    per_recipient_args=(),
    message_id=None,
    attachments=(),
):
    """``outbox.send_personalised`` in a worker, so a request never renders hundreds of mails.

    Every argument is plain data. The members are given by id, and
    ``per_recipient``, if given, is the dotted path of a function called as
    ``function(member, *per_recipient_args)``. Returns the ``Outcome`` as a dict.
    """
    if per_recipient is not None:
        function = import_string(per_recipient)

        def values(member):
            return function(member, *per_recipient_args)

    else:
        values = None
    outcome = outbox.send_personalised(
        outbox.Template(subject, body),
        Member._base_manager.filter(pk__in=member_ids).order_by("pk"),
        context,
        kind=kind,
        sender=sender,
        reply_to=reply_to,
        per_recipient=values,
        message_id=message_id,
        attachments=attachments,
    )
    return outcome.as_dict()
