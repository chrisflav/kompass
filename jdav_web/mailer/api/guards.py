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


#: Why a message on its way out may not be changed, deleted or sent again.
BEING_SENT = _("This message is being sent.")


def guard_change_message(request, message):
    authorize(request, "mailer.change_obj_message", message)
    if message.sent:
        raise Forbidden(_("A sent message can no longer be edited."))
    if message.busy:
        raise Forbidden(BEING_SENT)


def guard_change_attachments(request, message):
    """Who may remove a message's attachments: not while it is being sent."""
    authorize(request, "mailer.change_obj_message", message)
    if message.busy:
        raise Forbidden(BEING_SENT)


def guard_delete_message(request, message):
    authorize(request, "mailer.delete_obj_message", message)
    if message.busy:
        raise Forbidden(BEING_SENT)


def guard_sender(request):
    """The member sending messages for this account, who needs an internal address."""
    sender = get_member(request)
    if not sender.has_internal_email():
        raise Forbidden(
            _("Your email address is not an internal email address and may not send messages.")
        )
    return sender


def guard_send_message(request, message):
    """Who may send ``message``; returns the sender. Not while it is being sent."""
    authorize(request, "mailer.change_obj_message", message)
    sender = guard_sender(request)
    if message.busy:
        raise Forbidden(BEING_SENT)
    return sender


#: ``mail_templates.manage`` of the permission redesign (D-T1), until it is switched on.
MANAGE_TEMPLATES = "mailer.manage_mailtemplate"


def guard_use_templates(request):
    """Who may use templates and keep their own: whoever may write messages."""
    guard_create_message(request)


def guard_manage_templates(request):
    """Who may write shared templates and other people's."""
    guard_use_templates(request)
    authorize(request, MANAGE_TEMPLATES)


def guard_view_template(request, template):
    """A shared template is everybody's, a personal one its creator's (and the managers')."""
    guard_use_templates(request)
    if template.shared or template.created_by_id == get_member(request).pk:
        return
    authorize(request, MANAGE_TEMPLATES)


def guard_change_template(request, template):
    """Only the creator changes a personal template; shared ones and other people's
    need ``mail_templates.manage``."""
    guard_use_templates(request)
    if not template.shared and template.created_by_id == get_member(request).pk:
        return
    authorize(request, MANAGE_TEMPLATES)


def may_see_template_name(request, template):
    """Whether a message's viewer sees the name of the template it was made from.

    A shared template is named to everybody. A personal one only to its
    creator and to whoever manages templates, as only they see it in the list.
    """
    if template.shared or request.user.has_perm(MANAGE_TEMPLATES):
        return True
    member = getattr(request.user, "member", None)
    return member is not None and template.created_by_id == member.pk


class MailTemplatePermissions(ObjectPermissions):
    """``change``: edit the template. ``delete``: delete or archive it."""


def template_permissions(request, template):
    change = allowed(guard_change_template, request, template)
    return {"change": change, "delete": change}


def message_permissions(request, message):
    return {
        "view_history": history_flag(request, "mailer.message", message),
        "change": allowed(guard_change_message, request, message),
        "delete": allowed(guard_delete_message, request, message),
        "send": allowed(guard_send_message, request, message),
    }
