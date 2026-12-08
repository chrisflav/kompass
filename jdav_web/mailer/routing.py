"""
Resolution of incoming mail addresses to their forwarding targets.

Both kinds of forwarding collapse onto the same :class:`Route` type: a
personal address is simply a route with a single target. Everything
downstream of :func:`resolve` therefore treats them identically.
"""

import logging
from dataclasses import dataclass

from django.conf import settings
from django.contrib.auth.models import User
from django.db.models import Q

from .addresses import is_reserved

logger = logging.getLogger(__name__)

PERSONAL = "personal"
LIST = "list"


@dataclass(frozen=True)
class Route:
    """Where mail to a local address has to go."""

    #: local part the mail was addressed to
    local_part: str
    #: ``personal`` for a member's own address, ``list`` for a configured one
    kind: str
    #: external addresses to forward to, never empty
    targets: tuple[str, ...]
    #: the configured address, if this is a list route
    email_address: object = None

    @property
    def address(self):
        return "{}@{}".format(self.local_part, settings.DOMAIN)


def split_address(address, casefold=True):
    """Split ``local@domain`` into its local part and domain.

    Lowercased by default, since addresses are matched case insensitively.
    Callers that carry a case sensitive payload in the local part — the bounce
    token does — pass ``casefold=False`` and fold only what they compare.
    The domain is optional so that callers may pass a bare local part.
    """
    address = (address or "").strip()
    if casefold:
        address = address.lower()
    if "@" not in address:
        return address, ""
    local, _, domain = address.partition("@")
    return local, domain


def strip_detail(local_part):
    """Remove an ``+detail`` suffix, matching postfix' recipient_delimiter."""
    base, _, detail = local_part.partition("+")
    return base, detail


def resolve(address):
    """Return the :class:`Route` for ``address``, or ``None`` if unknown.

    A configured :class:`~mailer.models.EmailAddress` takes precedence over a
    member's personal address, mirroring the order the sieve rules used.
    """
    from .models import EmailAddress

    local_part, _ = split_address(address)
    if not local_part:
        return None

    email_address = EmailAddress.objects.filter(name__iexact=local_part).first()
    if email_address is not None:
        if email_address.external_email:
            # delivered by an external provider, nothing to forward here
            return None
        targets = tuple(sorted(target for target in email_address.forwards if target))
        if not targets:
            logger.warning("Address %s has no forwarding targets configured.", local_part)
            return None
        return Route(
            local_part=email_address.name,
            kind=LIST,
            targets=targets,
            email_address=email_address,
        )

    if is_reserved(local_part):
        # Mail to these belongs to the operators, so a login that got hold of
        # such a name before it was reserved does not receive it.
        logger.warning("Not forwarding reserved address %s to a login.", local_part)
        return None

    user = User.objects.filter(username__iexact=local_part).select_related("member").first()
    member = getattr(user, "member", None) if user is not None else None
    if member is not None and member.email:
        return Route(local_part=local_part, kind=PERSONAL, targets=(member.email,))

    return None


def envelope_allowed(route, envelope_from):
    """Check the sender restrictions of a list route against the envelope alone.

    This is what can be decided at ``RCPT`` time, before the message is known.
    The envelope sender is only a claim, so passing here is not enough to
    deliver: :func:`sender_allowed` repeats it once the message has arrived and
    additionally requires the sender to be authenticated. Personal routes and
    unrestricted lists are open to everyone. Returns ``(allowed, reason)``
    where ``reason`` is a human readable explanation for the rejection.
    """
    from members.models import Member

    email_address = route.email_address
    if email_address is None:
        return True, ""

    allowed_groups = email_address.allowed_senders.all()
    if not email_address.internal_only and not allowed_groups:
        return True, ""

    if not envelope_from:
        # A null sender is what bounces and auto replies use. It belongs to
        # nobody, and would otherwise match every member without an address.
        return False, "address does not accept mail from the null sender"

    _, domain = split_address(envelope_from)

    if email_address.internal_only:
        allowed_domains = settings.ALLOWED_EMAIL_DOMAINS_FOR_INVITE_AS_USER
        if "*" not in allowed_domains and domain not in allowed_domains:
            return False, "address accepts internal senders only"

    if allowed_groups:
        # Both addresses count: a member writing from the alternative address
        # they registered is still that member, and rejecting them here is
        # permanent rather than a deferral.
        senders = Member.objects.filter(
            Q(email__iexact=envelope_from) | Q(alternative_email__iexact=envelope_from),
            group__in=allowed_groups,
        )
        if not senders.exists():
            return False, "sender is not a member of an allowed group"

    return True, ""


def is_restricted(route):
    """Whether only some senders may write to ``route``."""
    email_address = route.email_address
    if email_address is None:
        return False
    return email_address.internal_only or email_address.allowed_senders.exists()


def sender_allowed(route, envelope_from, message):
    """Check the sender restrictions of a route for a received ``message``.

    On a restricted list the envelope sender must pass :func:`envelope_allowed`
    and be authenticated: our MTA has to have verified it, and the ``From:``
    the recipients will see has to name the same address. Returns
    ``(allowed, reason)``.
    """
    from .authentication import verify_sender

    allowed, reason = envelope_allowed(route, envelope_from)
    if not allowed or not is_restricted(route):
        return allowed, reason
    return verify_sender(message, envelope_from)
