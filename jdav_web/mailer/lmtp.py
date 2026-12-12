"""
LMTP endpoint that postfix delivers to instead of dovecot.

LMTP (RFC 2033) is the standard hand-off between an MTA and final delivery, so
this speaks the same protocol dovecot did and postfix needs only its
``virtual_transport`` repointed. It also lets us answer with real SMTP status
codes: a temporary problem becomes a ``4xx`` and postfix keeps the message and
retries, rather than the mail being silently dropped into a mailbox nobody
reads.

Recipients are accepted or rejected during RCPT, where a rejection is still
cheap and precise. Everything that can only be decided once the body is known
happens in DATA.

By the time postfix hands a message over, it has accepted it from the sender,
so every permanent refusal here makes postfix send a bounce to the envelope
sender. That sender is forged in most spam, so a refusal would hit an innocent
third party (backscatter). Refusals after DATA are therefore only sent to a
sender our MTA verified; anything else is accepted and dropped, and logged.
Loops and out of office replies to lists are always dropped: bouncing them
only feeds the loop.
"""

import hashlib
import logging

from asgiref.sync import sync_to_async
from audit import context as audit_context
from django.conf import settings
from django.db import close_old_connections

from . import bounce
from . import delivery
from . import munge as munging
from . import ratelimit
from . import routing
from .authentication import envelope_verified
from .models import DeliveryAttempt

logger = logging.getLogger(__name__)

BOUNCE = "bounce"
RATE_LIMITED = "450 4.7.1 Too much mail, try again later"
DROPPED = "250 2.0.0 Accepted and dropped"


def _classify(address):
    """Decide what an incoming recipient address is, and whether we take it."""
    # The bounce token is case sensitive, so the local part is split without
    # folding and only the parts that get compared are lowercased.
    local_part, domain = routing.split_address(address, casefold=False)
    base, detail = routing.strip_detail(local_part)

    if domain and domain.lower() != settings.DOMAIN.lower():
        # The MTA should only route our own domain here, but this endpoint is
        # reachable from the compose network and forwards under a From we sign.
        return None, "550 5.1.1 Relay access denied"

    if base.lower() == settings.MAIL_BOUNCE_LOCAL_PART.lower():
        if not detail:
            return None, "550 5.1.1 Malformed bounce address"
        return (BOUNCE, detail), None

    # Resolve the address without its +detail, the way the MTA's
    # recipient_delimiter handling did before.
    route = routing.resolve(base.lower())
    if route is None:
        return None, "550 5.1.1 No such address"
    return route, None


def _answers_our_copy(message_ids):
    """Whether any of ``message_ids`` is a message we forwarded copies of."""
    return DeliveryAttempt.objects.filter(message_id__in=message_ids).exists()


def _with_connection(work):
    """Run ORM work with a connection that is known to be healthy.

    The LMTP server is long lived, so a connection idle since the last message
    may have been dropped by the database in the meantime. This belongs here
    at the thread boundary rather than inside the routing functions: closing a
    connection while a transaction is open would abort it.
    """
    close_old_connections()
    try:
        # One audit scope per message (or recipient check), written when it is done.
        with audit_context.scope(actor="command:run_lmtp"):
            return work()
    finally:
        close_old_connections()


def _check_recipient(address, envelope_from):
    """Synchronous RCPT handling; returns the SMTP reply to send."""
    try:
        target, error = _classify(address)
    except Exception:
        logger.exception("Failed to resolve recipient %s.", address)
        return "451 4.3.0 Recipient resolution temporarily unavailable"

    if error is not None:
        return error
    if isinstance(target, tuple):
        return "250 2.1.5 Ok"

    if not envelope_from and routing.is_restricted(target):
        # Nobody can be told about a refused null sender, so this one refusal
        # costs no bounce. Every other sender restriction is checked at DATA,
        # where it is known whether the sender is genuine.
        logger.info("Rejecting mail from the null sender to %s.", address)
        return "550 5.7.1 Address does not accept mail from the null sender"
    if ratelimit.exceeded(target, envelope_from):
        logger.warning("Deferring mail from %s to %s: rate limit.", envelope_from, address)
        return RATE_LIMITED
    return "250 2.1.5 Ok"


def _deliver(address, envelope_from, content):
    """Synchronous DATA handling for a single recipient."""
    target, error = _classify(address)
    if error is not None:
        return error

    if (
        not isinstance(target, tuple)
        and len(target.targets) > 1
        and len(content) > settings.MAIL_MAX_LIST_MESSAGE_SIZE
    ):
        # Every byte goes out once per target, so a list takes less than a
        # personal address. Refused before parsing, which is the costly part.
        logger.info("Refusing %d byte message to %s.", len(content), target.address)
        return "552 5.3.4 Message too big for a mailing list"

    message = munging.parse(content)
    message_id = str(message.get("Message-ID", "")).strip()[:255]

    if isinstance(target, tuple):
        _, token = target
        if bounce.handle(token, message):
            return "250 2.0.0 Bounce recorded"
        return DROPPED

    looping, why = munging.is_loop(
        message, target.address, max_received=settings.MAIL_MAX_RECEIVED_HEADERS
    )
    if looping:
        logger.warning("Dropping looping message to %s (%s).", target.address, why)
        return DROPPED

    if target.kind == routing.LIST and len(target.targets) > 1:
        automatic, why = munging.is_auto_reply(message, _answers_our_copy)
        if automatic:
            # An out of office reply to a list would reach every member, and
            # their own auto replies would answer it in turn. Other mail no
            # person wrote, like newsletters and notifications, is delivered.
            logger.info("Dropping automatic reply to %s (%s).", target.address, why)
            return DROPPED

    # The RCPT check only saw the claimed envelope sender. Whether it is
    # genuine can only be told from the headers our MTA added.
    allowed, reason = routing.sender_allowed(target, envelope_from, message)
    if not allowed:
        if envelope_from and not envelope_verified(message, envelope_from):
            logger.info(
                "Dropping mail from unverified sender %s to %s: %s",
                envelope_from,
                address,
                reason,
            )
            return DROPPED
        logger.info("Rejecting mail from %s to %s: %s", envelope_from, address, reason)
        return "550 5.7.1 {}".format(reason.capitalize())

    if not message_id:
        # Without a Message-ID a retry cannot be recognised, so the key is
        # derived from the message itself: a redelivery of the same bytes
        # produces the same key and is skipped, a different message does not.
        digest = hashlib.sha256(content).hexdigest()[:32]
        message_id = "<sha256-{}@{}>".format(digest, settings.DOMAIN)
        logger.info("Incoming message to %s had no Message-ID.", target.address)

    if ratelimit.exceeded(target, envelope_from):
        # Checked again: several transactions may have passed RCPT at once.
        logger.warning("Deferring mail from %s to %s: rate limit.", envelope_from, target.address)
        return RATE_LIMITED
    # Counted before forwarding, so that a transaction checking the limit in
    # the meantime sees these copies, and corrected afterwards: copies skipped
    # because a retry already delivered them, or deferred, were not sent.
    reserved = len(target.targets)
    ratelimit.record(target, envelope_from, reserved)
    outcome = delivery.forward(message, target, envelope_from, message_id)
    ratelimit.release(target, envelope_from, reserved - outcome.sent)

    if outcome.deferred:
        return "451 4.4.1 Could not forward to {}, will retry".format(", ".join(outcome.deferred))
    return "250 2.0.0 Forwarded"


def _in_thread(work):
    """Run ``work`` in a worker thread of its own.

    ``sync_to_async`` normally runs everything in one shared thread, which would
    make every LMTP session wait for the message currently being forwarded.
    The work of one transaction is independent of any other, and each worker
    thread keeps its own database connection, which ``_with_connection`` looks
    after.
    """
    return sync_to_async(_with_connection, thread_sensitive=False)(work)


class RouterHandler:
    """aiosmtpd handler translating LMTP delivery into kompass routing."""

    async def handle_RCPT(self, server, session, envelope, address, rcpt_options):
        if envelope.rcpt_tos:
            # LMTP wants one reply per recipient after DATA and aiosmtpd sends
            # exactly one, so a second recipient in the same transaction would
            # desynchronise the protocol. Deferring it makes the MTA deliver it
            # separately instead of depending on its recipient limit.
            return "452 4.5.3 One recipient per transaction"
        mail_from = envelope.mail_from or ""
        reply = await _in_thread(lambda: _check_recipient(address, mail_from))
        if reply.startswith("250"):
            envelope.rcpt_tos.append(address)
        return reply

    async def handle_DATA(self, server, session, envelope):
        content = envelope.original_content or envelope.content
        mail_from = envelope.mail_from or ""
        replies = []
        for address in envelope.rcpt_tos:
            try:
                replies.append(
                    await _in_thread(lambda address=address: _deliver(address, mail_from, content))
                )
            except Exception:
                logger.exception("Unhandled error delivering to %s.", address)
                replies.append("451 4.3.0 Temporary delivery failure")
        # postfix is configured with one recipient per transaction, so the
        # worst reply is also the only reply in practice.
        for reply in replies:
            if not reply.startswith("250"):
                return reply
        return replies[0] if replies else "250 2.0.0 Ok"
