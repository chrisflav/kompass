"""Who a notification reaches, and sending it: immediately or in the daily digest.

``dispatch`` runs in ``notify.tasks.dispatch`` after a trigger fired. For every
active rule of the trigger it resolves the recipients, keeps those who may
view the object (configurable triggers only) and have not opted out, records
a ``NotificationDelivery`` per recipient and sends the mails of an
``immediate`` rule at once. The rest, and the mails of a rule that went
beyond ``[notify] max_per_rule_per_hour`` this hour, wait for ``send_digests``.
Rules of a duty trigger are not held back: they are the notifications Kompass
always sent at once.
"""

import datetime
import logging
import uuid
from collections import defaultdict

import audit
from access import legacy
from django.apps import apps
from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from django.utils import timezone
from django.utils.translation import gettext as _
from mailer import outbox
from mailer import templating
from mailer.mailutils import flow_link
from mailer.mailutils import NOT_SENT
from mailer.models import MailDeliveryState
from mailer.recipients import RecipientSet
from members.models import Member

from . import triggers
from .models import NotificationDelivery
from .models import NotificationOptOut
from .models import NotificationRule

logger = logging.getLogger(__name__)

OPT_OUT_PATH = "/benachrichtigung/abbestellen"


def may_view(member, trigger, obj):
    """Whether ``member``'s account may view ``obj`` as ``trigger`` requires.

    Today's answer (``access.legacy``) until the permission redesign is
    switched on; then ``Grants.for_user(account).can(trigger.view, obj)``.
    """
    user = member.user
    if user is None or not user.is_active:
        return False
    return legacy.check(user, trigger.view, trigger.viewed(obj))


def opted_out(rule, members):
    """The ids of ``members`` who opted out of ``rule``."""
    if not rule.opt_out_allowed:
        return set()
    return set(
        NotificationOptOut.objects.filter(
            rule=rule, member__in=members, opted_out=True
        ).values_list("member", flat=True)
    )


def recipients(rule, trigger, obj):
    """The members ``rule`` reaches for ``obj``, their reasons, and how many were left out.

    Returns ``(members, reasons, skipped)``: ``reasons`` maps a member id to
    why a dynamic set named them, ``skipped`` counts those left out by the
    view filter or their opt-out.
    """
    reasons = {}
    for name in rule.dynamic:
        if name in trigger.dynamic:
            for member, reason in triggers.DYNAMIC_SETS[name].members(obj):
                reasons.setdefault(member.pk, reason)
    ids = set(reasons)
    # A duty trigger reaches only the people the object names.
    if not trigger.duty:
        static = RecipientSet(
            groups=list(rule.to_groups.all()), members=list(rule.to_members.all())
        )
        ids.update(static.members_for().values_list("pk", flat=True))
    candidates = list(Member._base_manager.filter(pk__in=ids).select_related("user").order_by("pk"))
    members = [m for m in candidates if trigger.duty or may_view(m, trigger, obj)]
    out = opted_out(rule, members)
    members = [m for m in members if m.pk not in out]
    return members, reasons, len(candidates) - len(members)


def footer(rule, member, reason=None):
    """The last lines of every notification: the opt-out link, or why it cannot be had."""
    if rule.opt_out_allowed:
        link = flow_link(OPT_OUT_PATH, NotificationOptOut.key_for(rule, member))
        return _(
            "You get this mail because of the notification rule “%(rule)s”. "
            "To stop getting it: %(link)s"
        ) % {"rule": rule.label, "link": link}
    return _("You get this mail %(reason)s.") % {
        "reason": reason
        or _("as a recipient of the notification rule “%(rule)s”") % {"rule": rule.label}
    }


def _send(rule, trigger, subject, body, members, context, reasons=None):
    reasons = reasons or {}
    template = outbox.Template(subject, body + "\n\n-- \n{notification_footer}")

    def values(member):
        return {
            **trigger.recipient(member),
            "notification_footer": footer(rule, member, reasons.get(member.pk)),
        }

    return outbox.send_personalised(
        template,
        members,
        context,
        kind=outbox.NOTIFICATION,
        sender=settings.DEFAULT_SENDING_MAIL,
        per_recipient=values,
    )


def unreachable(members):
    """The ids of ``members`` a notification cannot reach: no address, or only suspended ones."""
    addresses = {m.pk: outbox.addresses_of(m, outbox.NOTIFICATION) for m in members}
    suspended = MailDeliveryState.suspended_addresses(
        address for each in addresses.values() for address in each
    )
    return {pk for pk, each in addresses.items() if not set(each) - suspended}


def flooded(rule):
    """Whether ``rule`` went beyond its hourly limit this hour.

    Counts the deliveries recorded this hour, sent or held back, so once a rule
    went beyond the limit it stays held back until the hour is over.
    """
    hour = timezone.now().replace(minute=0, second=0, microsecond=0)
    recorded = NotificationDelivery.objects.filter(rule=rule, created_at__gte=hour).count()
    return recorded > settings.NOTIFY_MAX_PER_RULE_PER_HOUR


def dispatch(name, model, pk, event=None):
    """Notify every active rule of trigger ``name`` about the object ``model`` ``pk``.

    ``event`` identifies the ``notify.emit``: dispatching it again sends
    nothing twice.
    """
    trigger = triggers.get(name)
    obj = apps.get_model(model)._base_manager.filter(pk=pk).first()
    if obj is None:
        # Deleted before the task ran.
        return
    dispatch_object(trigger, obj, event or uuid.uuid4().hex)


def dispatch_object(trigger, obj, event):
    """Notify every active rule of ``trigger`` about ``obj`` for the event ``event``."""
    for rule in NotificationRule.objects.filter(trigger=trigger.name, active=True).order_by("pk"):
        dispatch_rule(rule, trigger, obj, event)


def claim(rule, obj, event, members):
    """Record a delivery of ``event`` for each of ``members``; returns those this call recorded.

    One row at a time: of two dispatches of the same event running at once,
    each member is claimed, and mailed, by one of them only.
    """
    content_type = ContentType.objects.get_for_model(obj)
    claimed = []
    for member in members:
        _delivery, created = NotificationDelivery.objects.get_or_create(
            rule=rule,
            event=event,
            member=member,
            defaults={"content_type": content_type, "object_id": obj.pk},
        )
        if created:
            claimed.append(member)
    return claimed


def _done(rule, event, members):
    NotificationDelivery.objects.filter(rule=rule, event=event, member__in=members).update(
        sent_at=timezone.now()
    )


def dispatch_rule(rule, trigger, obj, event):
    members, reasons, skipped = recipients(rule, trigger, obj)
    members = claim(rule, obj, event, members)
    if members and rule.mode == NotificationRule.IMMEDIATE:
        if not trigger.duty and flooded(rule):
            logger.warning(
                "Notification rule %s went beyond %d mails this hour; "
                "the rest of the hour goes to the daily digest.",
                rule.pk,
                settings.NOTIFY_MAX_PER_RULE_PER_HOUR,
            )
        else:
            send_now(rule, trigger, obj, event, members, reasons)
    # One event per dispatch, also when nobody was left. Counts only: who
    # got it is in the delivery table, for a while.
    audit.event("notification.sent", obj, rule=rule.pk, recipients=len(members), skipped=skipped)


def send_now(rule, trigger, obj, event, members, reasons):
    # Nobody to retry for a member without an address to send to.
    lost = unreachable(members)
    _done(rule, event, [m for m in members if m.pk in lost])
    members = [m for m in members if m.pk not in lost]
    if not members:
        return
    text = getattr(settings, trigger.default_text)
    outcome = _send(
        rule, trigger, str(trigger.subject), text, members, trigger.context(obj), reasons
    )
    # Not sent: the digest tries again.
    if outcome.status != NOT_SENT:
        _done(rule, event, members)


def send_digests():
    """Send every waiting notification: one mail per rule and member. Returns the mails sent.

    The view filter and the opt-out are asked again, as both may have changed
    since. A notification about a deleted object, or of a trigger no longer
    declared, is dropped, and so is one for a member it cannot reach.
    """
    waiting = defaultdict(list)
    for delivery in (
        NotificationDelivery.objects.filter(sent_at__isnull=True)
        .select_related("rule", "member__user", "content_type")
        .order_by("rule", "member", "created_at", "pk")
    ):
        waiting[(delivery.rule, delivery.member)].append(delivery)
    lost = unreachable({member for _rule, member in waiting})
    mails = 0
    for (rule, member), deliveries in waiting.items():
        items = [] if member.pk in lost else _digest_items(rule, member, deliveries)
        if items:
            outcome = _send(
                rule,
                triggers.get(rule.trigger),
                _("Notifications: {rule}"),
                "{digest}",
                [member],
                {"rule": str(rule.label), "digest": "\n\n".join(items)},
            )
            if outcome.status == NOT_SENT:
                continue
            mails += outcome.sent
        NotificationDelivery.objects.filter(pk__in=[d.pk for d in deliveries]).update(
            sent_at=timezone.now()
        )
    return mails


def _digest_items(rule, member, deliveries):
    trigger = triggers.REGISTRY.get(rule.trigger)
    if trigger is None or not rule.active or opted_out(rule, [member]):
        return []
    items, seen = [], set()
    for delivery in deliveries:
        # The same object again, from a later event: once is enough.
        if (delivery.content_type_id, delivery.object_id) in seen:
            continue
        seen.add((delivery.content_type_id, delivery.object_id))
        model = delivery.content_type.model_class()
        obj = model._base_manager.filter(pk=delivery.object_id).first()
        if obj is None or not (trigger.duty or may_view(member, trigger, obj)):
            continue
        context = trigger.context(obj)
        item = templating.render(str(trigger.subject), context)
        items.append("\n".join(filter(None, [item, context.get("link")])))
    return items


def prune():
    """Forget deliveries older than ``RETENTION_DAYS``. Returns the number deleted."""
    cutoff = timezone.now() - datetime.timedelta(days=NotificationDelivery.RETENTION_DAYS)
    deleted, _per_model = NotificationDelivery.objects.filter(created_at__lt=cutoff).delete()
    return deleted
