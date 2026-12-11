"""Notification rules (``notifications.manage``) and one's own opt-outs.

A rule of a duty trigger (the four seeded ones, D-N3) is shown but cannot be
changed, deleted or made anew: it reaches exactly the people the object names,
and nobody opts out of it.
"""

import audit
from contrib.api.perms import Forbidden
from contrib.api.perms import get_authorized
from contrib.api.perms import get_member
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils.translation import gettext_lazy as _
from members.models import Group
from members.models import Member
from ninja import Router

from .. import triggers
from ..models import NotificationDelivery
from ..models import NotificationOptOut
from ..models import NotificationRule
from .guards import guard_change_rule
from .guards import guard_manage_rules
from .guards import guard_own_opt_outs
from .guards import is_duty
from .schemas import MyOptOutIn
from .schemas import MyRuleOut
from .schemas import RuleIn
from .schemas import RuleOut
from .schemas import TriggerOut

router = Router()


def rules():
    return NotificationRule.objects.select_related("created_by").prefetch_related(
        "to_groups", "to_members"
    )


@router.get("/triggers", response=list[TriggerOut])
def list_triggers(request):
    """The triggers, with the recipients relative to the object each offers."""
    guard_manage_rules(request)
    return [
        {
            "name": trigger.name,
            "label": str(trigger.label),
            "duty": trigger.duty,
            "dynamic": [
                {"name": name, "label": str(triggers.DYNAMIC_SETS[name].label)}
                for name in trigger.dynamic
            ],
        }
        for trigger in triggers.REGISTRY.values()
    ]


@router.get("/rules", response=list[RuleOut])
def list_rules(request):
    guard_manage_rules(request)
    return rules().order_by("pk")


@router.get("/rules/{rule_id}", response=RuleOut)
def retrieve_rule(request, rule_id: int):
    guard_manage_rules(request)
    return get_object_or_404(rules(), pk=rule_id)


def _apply(rule, payload):
    trigger = triggers.REGISTRY.get(payload.trigger)
    if trigger is None:
        raise ValidationError({"trigger": [_("Unknown trigger.")]})
    if trigger.duty:
        raise ValidationError({"trigger": [_("This notification is a duty and has its own rule.")]})
    groups = list(Group.objects.filter(pk__in=payload.to_groups))
    members = list(Member.objects.filter(pk__in=payload.to_members))
    if len(groups) != len(set(payload.to_groups)) or len(members) != len(set(payload.to_members)):
        raise ValidationError(_("Unknown group or member."))
    for field in ("trigger", "dynamic", "mode", "opt_out_allowed", "active"):
        setattr(rule, field, getattr(payload, field))
    rule.full_clean()
    rule.save()
    rule.to_groups.set(groups)
    rule.to_members.set(members)
    return get_object_or_404(rules(), pk=rule.pk)


@router.post("/rules", response={201: RuleOut})
def create_rule(request, payload: RuleIn):
    guard_manage_rules(request)
    rule = NotificationRule(created_by=getattr(request.user, "member", None))
    return 201, _apply(rule, payload)


@router.put("/rules/{rule_id}", response=RuleOut)
def update_rule(request, rule_id: int, payload: RuleIn):
    rule = get_authorized(request, NotificationRule, rule_id, guard_change_rule)
    return _apply(rule, payload)


@router.delete("/rules/{rule_id}", response={204: None})
def delete_rule(request, rule_id: int):
    get_authorized(request, NotificationRule, rule_id, guard_change_rule).delete()
    return 204, None


# --- one's own opt-outs ------------------------------------------------------


def may_opt_out(rule):
    return rule.opt_out_allowed and not is_duty(rule)


def set_opted_out(rule, member, opted_out):
    """Opt ``member`` out of ``rule`` or back in, with an audit event if it changed."""
    row = NotificationOptOut.objects.get_or_create(rule=rule, member=member)[0]
    if row.opted_out != opted_out:
        row.opted_out = opted_out
        row.save(update_fields=["opted_out"])
        name = "notification.opted_out" if opted_out else "notification.opted_in"
        audit.event(name, rule, member=member.pk)
    return row


def reaching(member):
    """The active rules that reach ``member``, or may: those naming them or
    their groups, those for the youth leaders if they lead a group or an
    excursion, and those that mailed them before."""
    leads = member.leited_groups.exists() or member.freizeit_set.exists()
    named = NotificationRule.objects.filter(
        Q(to_members=member) | Q(to_groups__in=member.group.all())
    ).values_list("pk", flat=True)
    seen = {
        *named,
        *NotificationOptOut.objects.filter(member=member).values_list("rule", flat=True),
        *NotificationDelivery.objects.filter(member=member).values_list("rule", flat=True),
    }
    return [
        rule
        for rule in NotificationRule.objects.filter(active=True).order_by("pk")
        if rule.pk in seen or (leads and "leaders_of_object" in rule.dynamic)
    ]


def _mine(rule, opted_out):
    allowed = may_opt_out(rule)
    return {
        "id": rule.pk,
        "label": str(rule.label),
        "duty": is_duty(rule),
        "opt_out_allowed": allowed,
        "opted_out": allowed and opted_out,
    }


def _opted_out(member):
    return set(
        NotificationOptOut.objects.filter(member=member, opted_out=True).values_list(
            "rule", flat=True
        )
    )


@router.get("/me", response=list[MyRuleOut])
def list_my_rules(request):
    """The notifications that reach the caller, with their opt-out state."""
    guard_own_opt_outs(request)
    member = get_member(request)
    out = _opted_out(member)
    return [_mine(rule, rule.pk in out) for rule in reaching(member)]


@router.put("/me/{rule_id}", response=MyRuleOut)
def update_my_rule(request, rule_id: int, payload: MyOptOutIn):
    """Opt out of a notification that reaches the caller, or back in."""
    guard_own_opt_outs(request)
    member = get_member(request)
    rule = next((r for r in reaching(member) if r.pk == rule_id), None)
    if rule is None:
        raise Http404
    if not may_opt_out(rule):
        raise Forbidden(_("This notification cannot be opted out of."))
    row = set_opted_out(rule, member, payload.opted_out)
    return _mine(rule, row.opted_out)
