import datetime
import logging

from celery import shared_task
from django.conf import settings
from django.db.models import Q
from django.utils import timezone
from members.models import Member

from . import outbox
from .mailutils import NOT_SENT
from .models import DeliveryAttempt
from .models import Message

logger = logging.getLogger(__name__)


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
def send_message(message_id, sender_id):
    """Send the message ``message_id`` queued by ``Message.enqueue``, as member ``sender_id``.

    The task first claims the message by moving it from ``queued`` to
    ``sending`` in one update. Only one run can do that, so a task delivered
    twice sends nothing the second time, and neither does one whose message has
    been deleted. Returns ``Message.submit``'s result, or ``None`` if there was
    nothing to send.

    Whatever goes wrong after the claim ends in ``failed`` (or in the state
    ``submit`` recorded). A worker killed meanwhile leaves the message
    ``sending``; :func:`fail_stale_messages` cleans that up.
    """
    if not Message.set_send_state(message_id, Message.SENDING, only_from=(Message.QUEUED,)):
        logger.info("Message %s is not queued, so it is not sent again.", message_id)
        return None
    try:
        message = Message.objects.get(pk=message_id)
        sender = Member._base_manager.filter(pk=sender_id).first()
        return message.submit(sender)
    except Exception:
        logger.exception("Sending message %s failed.", message_id)
        Message.set_send_state(message_id, Message.FAILED, only_from=(Message.SENDING,))
        return NOT_SENT


@shared_task
def fail_stale_messages():
    """Mark messages queued or being sent for longer than ``Message.STALE_AFTER`` as failed.

    Their task was lost: the broker dropped it or the worker died while
    sending. They are not sent again on their own, as some mails may have gone
    out (at most once, D-T3), but can be sent again by hand. Returns how many.
    """
    stale = Message.objects.filter(
        send_state__in=Message.BUSY,
        send_state_changed_at__lt=timezone.now() - Message.STALE_AFTER,
    )
    pks = list(stale.values_list("pk", flat=True))
    # The same conditions in the update: a task that finishes meanwhile wins.
    failed = stale.update(send_state=Message.FAILED, send_state_changed_at=timezone.now())
    if failed:
        logger.warning("Messages %s were stuck on their way out and are marked failed.", pks)
    return failed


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
