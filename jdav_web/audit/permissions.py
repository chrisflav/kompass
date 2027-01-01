"""Who may read the audit trail. Kept in one place, so that the coming
permission model can map it onto a role of its own.

- The whole trail (the *Protokoll*): superusers and accounts with
  ``audit.view_auditentry``, which no default group has.
- An object's history (its *Verlauf*): auditors, and whoever may change the
  object (:func:`history_guards`). They see its changes and events, not who read it
  and not from which address: that is the auditors' business.
"""

from access.policy import can_all
from contrib.api.flags import allowed
from contrib.api.perms import authorize
from contrib.api.perms import Forbidden
from django.apps import apps
from django.utils.translation import gettext_lazy as _

AUDIT_PERMISSION = "audit.view"

NOT_AN_AUDITOR = _("Only auditors may read the audit log.")


def may_view_audit(user):
    return can_all(user, AUDIT_PERMISSION)


def guard_view_audit(request):
    if not may_view_audit(request.user):
        raise Forbidden(NOT_AN_AUDITOR)


def _change_message(request, message):
    # Not ``guard_change_message``: a sent message is no longer edited, but its
    # history is still its editors' to see.
    authorize(request, "messages.edit", message)


def history_guards():
    """The models with a history tab, and the guards of which one has to let
    the caller through (or the caller is an auditor)."""
    from finance.api.guards import guard_change_statement
    from finance.api.guards import guard_confirmed_statement
    from finance.api.guards import guard_process_statement
    from members.api.guards import guard_change_excursion
    from members.api.guards import guard_change_member
    from members.api.guards import guard_change_registration

    return {
        "members.member": [guard_change_member, guard_change_registration],
        "members.freizeit": [guard_change_excursion],
        "finance.statement": [
            guard_change_statement,
            guard_process_statement,
            guard_confirmed_statement,
        ],
        "mailer.message": [_change_message],
    }


def history_object(model, object_id):
    """The object of the history of ``model`` ``object_id``, or ``None``."""
    if model not in history_guards():
        return None
    queryset = apps.get_model(model)._base_manager
    return queryset.filter(pk=object_id).first() if object_id.isdecimal() else None


def may_view_history(request, model, obj):
    """Whether the caller may see the history of ``obj`` (a ``model`` of :func:`history_guards`)."""
    if may_view_audit(request.user):
        return True
    return any(allowed(guard, request, obj) for guard in history_guards()[model])
