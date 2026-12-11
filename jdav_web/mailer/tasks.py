import datetime

from celery import shared_task
from django.conf import settings
from django.db.models import Q
from django.utils import timezone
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


#: The functions ``send_personalised`` may call for per-recipient values, by
#: dotted path. A task's arguments come from the broker, so it calls only
#: functions registered here, not whatever path it is handed. Declare them in
#: an app's ``per_recipient`` module: ``MailerConfig.ready`` imports those.
PER_RECIPIENT = {}


def per_recipient(function):
    """Register ``function`` as a ``per_recipient`` of ``send_personalised``."""
    PER_RECIPIENT[f"{function.__module__}.{function.__qualname__}"] = function
    return function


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
    ``per_recipient``, if given, is the dotted path of a function registered
    with :func:`per_recipient`, called as ``function(member,
    *per_recipient_args)``. Returns the ``Outcome`` as a dict.
    """
    if per_recipient is not None:
        if per_recipient not in PER_RECIPIENT:
            raise ValueError(f"{per_recipient!r} is not a registered per_recipient function")
        function = PER_RECIPIENT[per_recipient]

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
