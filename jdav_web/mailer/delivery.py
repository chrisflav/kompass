"""
Forwarding of an incoming message to the targets of its route.

Postfix keeps the message in its queue until we accept it, so this module does
not need a queue of its own: a target that cannot be delivered right now is
reported back to postfix, which retries the whole message later. Because a
retry replays targets that already succeeded, every copy is recorded first and
skipped on subsequent attempts.
"""

import logging
import re
from dataclasses import dataclass
from dataclasses import field
from smtplib import SMTPDataError
from smtplib import SMTPException
from smtplib import SMTPRecipientsRefused
from smtplib import SMTPServerDisconnected

from django.conf import settings
from django.core.mail import get_connection
from django.db import transaction
from django.utils import timezone

from . import munge as munging
from . import routing
from .models import DeliveryAttempt
from .models import MailDeliveryState

logger = logging.getLogger(__name__)

# An RFC 3463 enhanced status code at the start of a reply text.
ENHANCED_STATUS = re.compile(rb"^\s*([245]\.\d{1,3}\.\d{1,3})\b")


class Relay:
    """The connection to the outgoing SMTP server, shared by all copies of a message.

    It is only opened once there is something to send, so a retry that finds
    every copy delivered does not connect at all.
    """

    def __init__(self):
        self._backend = None

    def send(self, envelope_from, recipient, message_bytes):
        """Hand one rendered copy to the outgoing SMTP server."""
        if self._backend is None:
            backend = get_connection(backend="django.core.mail.backends.smtp.EmailBackend")
            backend.open()
            self._backend = backend
        self._backend.connection.sendmail(envelope_from, [recipient], message_bytes)

    def close(self):
        if self._backend is None:
            return
        backend, self._backend = self._backend, None
        try:
            backend.close()
        except (SMTPException, OSError) as error:
            # Every copy has been handed over by now; failing to say goodbye
            # must not turn the message into a deferral.
            logger.warning("Could not close the connection to the relay: %s", error)


def _attempt_for(message_id, recipient, route, envelope_from, subject):
    """Fetch or create the record for one copy.

    ``get_or_create`` retries the lookup inside a savepoint if a concurrent
    delivery inserted the row first, which is exactly the unique constraint we
    have, so a redelivery racing with itself resolves to the same record.
    """
    return DeliveryAttempt.objects.get_or_create(
        message_id=message_id,
        recipient=recipient,
        defaults={
            "token": DeliveryAttempt.new_token(),
            "address": route.address,
            "envelope_from": envelope_from[:254],
            "subject": subject[:255],
        },
    )[0]


def _already_handled(attempt):
    """Whether this copy was dealt with recently enough to treat a repeat as a retry.

    Dealt with means sent, or refused outright by the relay: retrying a refused
    copy because another one was deferred would count the same refusal again.

    The key is the sender's Message-ID, which nothing stops a sender from
    reusing. Without a bound, a device that reuses one would have every later
    message silently accepted and dropped, so the record only suppresses
    redeliveries for as long as an MTA would plausibly still be retrying.
    """
    handled_at = attempt.sent_at or attempt.bounced_at
    if handled_at is None:
        return False
    age = timezone.now() - handled_at
    return age.days < settings.MAIL_DUPLICATE_WINDOW_DAYS


def _refusal(error, recipient):
    """The reply code and text (bytes, as smtplib has them) refusing ``recipient``."""
    return error.recipients.get(recipient, (451, b""))


def _bounce_status(code, reply):
    """The enhanced status code of a reply, or the generic one for its class."""
    match = ENHANCED_STATUS.match(reply)
    if match is not None:
        return match.group(1).decode()
    return "{}.0.0".format(code // 100)


def _record_refusal(attempt, code, reply, against_address=True):
    """Note a synchronous 5xx refusal of a copy.

    The copy counts as handled either way, so a retry does not send it again.
    Only a refusal of the recipient (``against_address``) also counts as a
    bounce of the target address; refused content is not the address' fault.
    """
    status = _bounce_status(code, reply)
    attempt.bounced_at = timezone.now()
    attempt.bounce_status = status
    attempt.save(update_fields=["bounced_at", "bounce_status"])
    if not against_address:
        return
    state, _created = MailDeliveryState.objects.get_or_create(email=attempt.recipient)
    detail = "{} {}".format(code, reply.decode(errors="replace"))
    state.record_bounce(permanent=True, status=status, detail=detail[:2000])


# What became of one copy, see :func:`_send_copy`.
SENT = "sent"
REFUSED = "refused"
DEFERRED = "deferred"
DISCONNECTED = "disconnected"
UNAVAILABLE = "unavailable"


def _send_copy(relay, attempt, route, payload):
    """Hand one copy to the relay and record the outcome.

    Returns ``SENT``; ``REFUSED`` for a permanent refusal, which is recorded
    and never retried; ``DEFERRED`` if this copy has to wait for a retry;
    ``DISCONNECTED`` if the relay closed the connection, which a new one may
    get past; and ``UNAVAILABLE`` if the relay is no use for the remaining
    copies of this message either.
    """
    recipient = attempt.recipient
    try:
        relay.send(attempt.bounce_address(), recipient, payload)
    except SMTPRecipientsRefused as error:
        code, reply = _refusal(error, recipient)
        if code >= 500:
            # A permanent refusal of this one address is the clearest
            # failure signal we get, so it is recorded like the bounce
            # it is instead of making the MTA redeliver for days.
            logger.warning("Relay refused %s for %s: %s %s", recipient, route.address, code, reply)
            _record_refusal(attempt, code, reply)
            return REFUSED
        # A 4xx says nothing about the address: the relay may be
        # rate limiting or have a local problem. Only a retry tells.
        logger.warning("Relay deferred %s for %s: %s %s", recipient, route.address, code, reply)
        return DISCONNECTED if code == 421 else DEFERRED
    except SMTPDataError as error:
        # The relay took the recipient and then refused the content, which is
        # not the address' fault. Refused for good, the copy is given up
        # rather than deferring the whole message until the MTA gives up;
        # temporarily, the MTA retries.
        logger.warning(
            "Relay refused the message to %s for %s: %s", recipient, route.address, error
        )
        if error.smtp_code >= 500:
            _record_refusal(attempt, error.smtp_code, error.smtp_error, against_address=False)
            return REFUSED
        return DISCONNECTED if error.smtp_code == 421 else DEFERRED
    except SMTPServerDisconnected as error:
        # Relays commonly close after a number of messages per connection.
        logger.warning("Relay disconnected before %s for %s: %s", recipient, route.address, error)
        return DISCONNECTED
    except (SMTPException, OSError) as error:
        # Connection failures, and the relay refusing our own envelope
        # sender, concern every copy and never the target address.
        logger.warning("Could not forward %s to %s: %s", route.address, recipient, error)
        code = getattr(error, "smtp_code", None)
        return DISCONNECTED if code == 421 else UNAVAILABLE

    attempt.sent_at = timezone.now()
    attempt.save(update_fields=["sent_at"])
    return SENT


@dataclass
class Outcome:
    """What :func:`forward` did with the copies of a message."""

    #: targets that could not be delivered and have to wait for a retry
    deferred: list = field(default_factory=list)
    #: number of copies handed to the relay
    sent: int = 0


def forward(message, route, envelope_from, message_id):
    """Deliver ``message`` to every target of ``route``.

    Returns an :class:`Outcome`. Without ``deferred`` targets the message may
    be accepted; otherwise it has to be deferred so postfix retries.
    """
    munged = munging.munge(
        message,
        list_address=route.address,
        display_suffix=settings.MAIL_MUNGE_DISPLAY_SUFFIX,
        is_list=route.kind == routing.LIST,
        restricted=routing.is_restricted(route),
    )
    payload = munging.serialize(munged)
    subject = str(munged.get("Subject", ""))

    suspended = MailDeliveryState.suspended_addresses(route.targets)
    outcome = Outcome()
    relay = Relay()
    # Set once the relay as a whole is unavailable or asks us to slow down.
    # The copies still to go are then deferred without trying them, rather
    # than hammering it once per remaining target.
    relay_unavailable = False
    # A relay closing the connection is given one new one per message.
    reconnected = False

    try:
        for recipient in route.targets:
            if recipient in suspended:
                logger.info("Skipping suspended address %s for %s.", recipient, route.address)
                continue

            attempt = _attempt_for(message_id, recipient, route, envelope_from, subject)
            if _already_handled(attempt):
                logger.debug("Copy to %s already handled, skipping on retry.", recipient)
                continue

            if relay_unavailable:
                outcome.deferred.append(recipient)
                continue

            # The same message may arrive for two addresses sharing a target
            # at once, in two transactions. The row lock makes the second wait
            # until the first has sent the copy, and then skip it.
            with transaction.atomic():
                attempt = DeliveryAttempt.objects.select_for_update().get(pk=attempt.pk)
                if _already_handled(attempt):
                    logger.debug("Copy to %s handled concurrently, skipping.", recipient)
                    continue
                result = _send_copy(relay, attempt, route, payload)
                if result == DISCONNECTED and not reconnected:
                    reconnected = True
                    relay.close()
                    result = _send_copy(relay, attempt, route, payload)

            if result == SENT:
                outcome.sent += 1
            elif result != REFUSED:
                outcome.deferred.append(recipient)
                relay_unavailable = result in (DISCONNECTED, UNAVAILABLE)
    finally:
        relay.close()

    return outcome
