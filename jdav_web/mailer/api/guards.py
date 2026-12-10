"""The guards of the message endpoints, and the permission flags read off them.

Each ``guard_*`` raises what its endpoint answers before it changes anything.
The endpoint calls it, and :func:`message_permissions` asks it through
:func:`contrib.api.flags.allowed`. See :mod:`contrib.api.flags`.
"""

from contrib.api.flags import allowed
from contrib.api.flags import history_flag
from contrib.api.flags import ObjectPermissions
from contrib.api.perms import authorize
from contrib.api.perms import Forbidden
from contrib.api.perms import get_member
from django.utils.translation import gettext_lazy as _


class MessagePermissions(ObjectPermissions):
    """``change``: edit the unsent message and its attachments. ``send``: send it,
    which needs a sender with an internal e-mail address."""

    send: bool = False
    view_history: bool = False


def guard_create_message(request):
    authorize(request, "mailer.add_global_message")
    get_member(request)


def guard_change_message(request, message):
    authorize(request, "mailer.change_obj_message", message)
    if message.sent:
        raise Forbidden(_("A sent message can no longer be edited."))


def guard_delete_message(request, message):
    authorize(request, "mailer.delete_obj_message", message)


def guard_sender(request):
    """The member sending messages for this account, who needs an internal address."""
    sender = get_member(request)
    if not sender.has_internal_email():
        raise Forbidden(
            _("Your email address is not an internal email address and may not send messages.")
        )
    return sender


def guard_send_message(request, message):
    """Who may send ``message``; returns the sender."""
    authorize(request, "mailer.change_obj_message", message)
    return guard_sender(request)


def message_permissions(request, message):
    return {
        "view_history": history_flag(request, "mailer.message", message),
        "change": allowed(guard_change_message, request, message),
        "delete": allowed(guard_delete_message, request, message),
        "send": allowed(guard_send_message, request, message),
    }
