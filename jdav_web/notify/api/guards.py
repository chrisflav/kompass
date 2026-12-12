"""The guards of the notification endpoints, and the permission flags read off them.

See :mod:`contrib.api.flags`. Managing rules is the capability
``notifications.manage`` of the permission redesign, until it is switched on
the interim codename ``notify.manage_notificationrule``. One's own opt-outs
need only ``kompass.use``: an account linked to a member.
"""

from contrib.api.flags import allowed
from contrib.api.flags import ObjectPermissions
from contrib.api.perms import authorize
from contrib.api.perms import Forbidden
from contrib.api.perms import get_member
from django.utils.translation import gettext_lazy as _

from .. import triggers

#: ``notifications.manage`` of the permission redesign, until it is switched on.
MANAGE_RULES = "notify.manage_notificationrule"


def guard_manage_rules(request):
    authorize(request, MANAGE_RULES)


def is_duty(rule):
    trigger = triggers.REGISTRY.get(rule.trigger)
    return trigger is None or trigger.duty


def guard_change_rule(request, rule):
    """A duty rule (D-N3) is Kompass's own: nobody changes or deletes it."""
    guard_manage_rules(request)
    if is_duty(rule):
        raise Forbidden(_("This notification is a duty and cannot be changed."))


def guard_own_opt_outs(request):
    get_member(request)


def rule_permissions(request, rule):
    change = allowed(guard_change_rule, request, rule)
    return {"change": change, "delete": change}


class RulePermissions(ObjectPermissions):
    """``change``, ``delete``: edit or delete the rule; never for a duty rule."""
