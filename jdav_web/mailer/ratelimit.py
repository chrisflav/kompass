"""
Limits on how many copies incoming mail may make us send.

Every message to a route becomes one outgoing copy per target, so a sender
writing to an open list makes us send many times what it sent. The copies are
counted per envelope sender and per local address over a fixed hour. Once
either count would pass its limit, further mail is deferred with a ``4xx`` and
the MTA delivers it later, so a burst slows down rather than getting lost.

Only copies that are actually sent count: those a retry finds delivered
already, and those deferred again, are taken back once the message has been
forwarded.

A message is always let through while its count is still at zero, so that a
list with more targets than the limit is not blocked for good. The envelope
sender is only a claim and a sender can change it at will, which is what the
per address count is for.

The counts live in the cache. Should it be unavailable, nothing is counted and
mail keeps flowing.
"""

import hashlib

from django.conf import settings
from django.core.cache import cache

WINDOW_SECONDS = 3600


def _digest(value):
    return hashlib.sha256(value.casefold().encode()).hexdigest()


def _keys(route, envelope_from):
    return (
        (
            "mail_copies_sender_{}".format(_digest(envelope_from or "<>")),
            settings.MAIL_SENDER_COPIES_PER_HOUR,
        ),
        (
            "mail_copies_address_{}".format(_digest(route.local_part)),
            settings.MAIL_ADDRESS_COPIES_PER_HOUR,
        ),
    )


def exceeded(route, envelope_from):
    """Whether forwarding to ``route`` now would pass one of the limits."""
    copies = len(route.targets)
    keys = _keys(route, envelope_from)
    counts = cache.get_many([key for key, _ in keys])
    return any(
        limit and counts.get(key, 0) and counts.get(key, 0) + copies > limit for key, limit in keys
    )


def record(route, envelope_from, copies):
    """Count ``copies`` of a message about to be forwarded to ``route``."""
    for key, _ in _keys(route, envelope_from):
        cache.add(key, 0, WINDOW_SECONDS)
        try:
            cache.incr(key, copies)
        except ValueError:
            # Expired since `add`, or the cache is unavailable.
            cache.set(key, copies, WINDOW_SECONDS)


def release(route, envelope_from, copies):
    """Take back ``copies`` counted by :func:`record` that were not sent after all."""
    if copies <= 0:
        return
    for key, _ in _keys(route, envelope_from):
        try:
            cache.decr(key, copies)
        except ValueError:
            # Expired in the meantime, or the cache is unavailable.
            pass
