"""One namespace for the local parts of incoming mail.

A forwarding address (:class:`~mailer.models.EmailAddress`) and a login's
personal address (its username, see ``mailer.routing.resolve``) share the
local parts of ``settings.DOMAIN``, compared case-insensitively. Each table is
unique on its own; these checks keep the two apart, so that neither one
silently shadows the other when mail is routed.

The checks run in ``clean()`` and are not enforced by the database, so two
admins creating a forwarding address and a login of the same name at the same
moment can still collide; that race is accepted, and
``check_address_collisions`` finds the result.

Only a new record or a changed name is checked: a pair that collided before
these checks existed must not block every other edit of either side.

Some local parts belong to the operators (``postmaster``, ``abuse``, the bounce
address, the configured section addresses, see :func:`reserved_local_parts`).
No new login may take one of them as its username, and ``mailer.routing`` does
not forward them to a login that has one anyway. A forwarding address may use
them: that is how an operator routes them somewhere on purpose.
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
NAME_RESERVED = _("The address %(address)s is reserved. Choose another username.")

#: Settings naming addresses of the section or of kompass itself. Those in our
#: own domain must not become anybody's personal address.
CONFIGURED_ADDRESSES = (
    "DEFAULT_SENDING_MAIL",
    "SEKTION_CONTACT_MAIL",
    "SEKTION_BOARD_MAIL",
    "SEKTION_CRISIS_INTERVENTION_MAIL",
    "SEKTION_FINANCE_MAIL",
    "RESPONSIBLE_MAIL",
    "DIGITAL_MAIL",
)


def _address(local_part):
    return "{}@{}".format(local_part, settings.DOMAIN)


def name_unchanged(instance, field):
    """Whether ``instance`` is stored and its ``field`` equals the stored value, ignoring case."""
    if instance._state.adding:
        return False
    stored = (
        type(instance)._default_manager.filter(pk=instance.pk).values_list(field, flat=True).first()
    )
    return stored is not None and stored.lower() == (getattr(instance, field) or "").lower()


def reserved_local_parts():
    """The lowercased local parts no login may use as its username.

    ``settings.MAIL_RESERVED_LOCAL_PARTS``, the bounce local part, and the local
    parts of the configured addresses that are in ``settings.DOMAIN``.
    """
    reserved = {name.lower() for name in settings.MAIL_RESERVED_LOCAL_PARTS}
    reserved.add(settings.MAIL_BOUNCE_LOCAL_PART.lower())
    domain = settings.DOMAIN.lower()
    for setting in CONFIGURED_ADDRESSES:
        local_part, _at, address_domain = (getattr(settings, setting, "") or "").rpartition("@")
        if local_part and address_domain.strip().lower() == domain:
            reserved.add(local_part.strip().lower())
    return reserved


def is_reserved(username):
    """Whether the personal address of ``username`` would be a reserved one."""
    return bool(username) and username.lower() in reserved_local_parts()


def reserved_conflict(username):
    """The error for a ``username`` that is a reserved local part, or ``None``."""
    if not is_reserved(username):
        return None
    return NAME_RESERVED % {"address": _address(username)}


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
