"""What the caller may do beyond single objects, for navigation and "new" buttons.

Each capability is answered by the guard of the endpoint it stands for (see
:mod:`contrib.api.flags`): ``create_statement`` is whether ``POST
/finance/statements`` (without an excursion) lets the caller through,
``view_klettertreff`` whether ``GET /members/klettertreff`` does.
"""

from audit.permissions import guard_view_audit
from contrib.api.flags import allowed
from finance.api.guards import guard_create_statement
from finance.api.guards import guard_view_transactions
from mailer.api.guards import guard_create_message
from mailer.api.guards import guard_manage_templates
from mailer.api.guards import guard_sender
from ninja import Schema
from notify.api.guards import guard_manage_rules

from . import guards


class Capabilities(Schema):
    """``has_member``: the account is linked to a member, which every personal
    view (the own material, statements and messages) needs. ``send_messages``:
    the member may send messages (an internal e-mail address).
    ``confirm_dav_membership``: the caller may confirm DAV membership numbers,
    though never their own (see the member's flag of the same name)."""

    has_member: bool = False
    send_messages: bool = False
    create_member: bool = False
    create_group: bool = False
    create_excursion: bool = False
    create_training: bool = False
    create_klettertreff: bool = False
    create_note_list: bool = False
    create_statement: bool = False
    create_message: bool = False
    manage_mail_templates: bool = False
    manage_notification_rules: bool = False
    view_klettertreff: bool = False
    view_note_lists: bool = False
    view_activity_categories: bool = False
    view_training_categories: bool = False
    view_transactions: bool = False
    view_audit: bool = False
    confirm_dav_membership: bool = False


CAPABILITIES = {
    "send_messages": guard_sender,
    "create_member": guards.guard_create_member,
    "create_group": guards.guard_create_group,
    "create_excursion": guards.guard_create_excursion,
    "create_training": guards.guard_create_training,
    "create_klettertreff": guards.guard_create_klettertreff,
    "create_note_list": guards.guard_create_note_list,
    "create_statement": guard_create_statement,
    "create_message": guard_create_message,
    "manage_mail_templates": guard_manage_templates,
    "manage_notification_rules": guard_manage_rules,
    "view_klettertreff": guards.guard_view_klettertreff,
    "view_note_lists": guards.guard_view_note_lists,
    "view_activity_categories": guards.guard_view_activity_categories,
    "view_training_categories": guards.guard_view_training_categories,
    "view_transactions": guard_view_transactions,
    "view_audit": guard_view_audit,
    "confirm_dav_membership": guards.guard_confirm_dav_membership,
}


def capabilities(request):
    flags = {name: allowed(guard, request) for name, guard in CAPABILITIES.items()}
    flags["has_member"] = getattr(request.user, "member", None) is not None
    return flags
