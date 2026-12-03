"""One namespace for the local parts of incoming mail.

A forwarding address (:class:`~mailer.models.EmailAddress`) and a login's
personal address (its username, see ``mailer.routing.resolve``) share the
local parts of ``settings.DOMAIN``, compared case-insensitively. Each table is
unique on its own; these checks keep the two apart, so that neither one
silently shadows the other when mail is routed.
"""

from django.conf import settings
from django.contrib.auth import get_user_model
from django.utils.translation import gettext_lazy as _

USERNAME_TAKEN = _(
    "The address %(address)s is already the personal address of the login %(username)s. "
    "Choose another name."
)
EMAIL_ADDRESS_TAKEN = _(
    "The address %(address)s is already used as a forwarding address. Choose another username."
)


def _address(local_part):
    return "{}@{}".format(local_part, settings.DOMAIN)


def username_conflict(name):
    """The error for a forwarding address ``name`` a login already uses, or ``None``."""
    if not name:
        return None
    user = get_user_model().objects.filter(username__iexact=name).first()
    if user is None:
        return None
    return USERNAME_TAKEN % {"address": _address(name), "username": user.username}


def email_address_conflict(username):
    """The error for a ``username`` a forwarding address already uses, or ``None``."""
    from .models import EmailAddress

    if not username or not EmailAddress.objects.filter(name__iexact=username).exists():
        return None
    return EMAIL_ADDRESS_TAKEN % {"address": _address(username)}


def collisions():
    """Pairs of ``(email_address, user)`` that share a local part, ordered by name."""
    from .models import EmailAddress

    users = {}
    for user in get_user_model().objects.order_by("username"):
        users.setdefault(user.username.lower(), []).append(user)
    return [
        (address, user)
        for address in EmailAddress.objects.order_by("name")
        for user in users.get(address.name.lower(), ())
    ]
