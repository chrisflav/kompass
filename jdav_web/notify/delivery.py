"""Who a notification reaches, and sending it: immediately or in the daily digest.

``dispatch`` runs in ``notify.tasks.dispatch`` after a trigger fired. For every
active rule of the trigger it resolves the recipients, keeps those who may
view the object (configurable triggers only) and have not opted out, records
a ``NotificationDelivery`` per recipient and sends the mails of an
``immediate`` rule at once. The rest, and the mails of a rule that went
beyond ``[notify] max_per_rule_per_hour`` this hour, wait for ``send_digests``.
Rules of a duty trigger are not held back: they are the notifications Kompass
always sent at once.

For a duty trigger, ``notify.emit`` takes the text's values and the members
the object names when the event happens (``capture``), so that the mails, and
the digest's retry of one that could not be sent, need the object no longer.
"""

import datetime
import logging
import uuid
from collections import defaultdict

import audit
from access.policy import can
from access.policy import can_all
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

    The account's grants (:mod:`access.policy`) on the object the trigger
    names, or without one the capability at its widest scope.
    """
    user = member.user
    if user is None or not user.is_active:
        return False
    viewed = trigger.viewed(obj)
    return can_all(user, trigger.view) if viewed is None else can(user, trigger.view, viewed)


def opted_out(rule, members):
    """The ids of ``members`` who opted out of ``rule``."""
    if not rule.opt_out_allowed:
        return set()
    return set(
        NotificationOptOut.objects.filter(
            rule=rule, member__in=members, opted_out=True
        ).values_list("member", flat=True)
    )


def capture(trigger, obj):
    """What a notification of ``trigger`` about ``obj`` needs once ``obj`` may be gone, as JSON.

    The values of its text, and the ids of the members each dynamic set names,
    with the reason.
    """
    return {
        "context": {key: str(value) for key, value in trigger.context(obj).items()},
        "recipients": {
            name: [
                [member.pk, str(reason)]
                for member, reason in triggers.DYNAMIC_SETS[name].members(obj)
            ]
            for name in trigger.dynamic
        },
    }


def recipients(rule, trigger, obj, captured=None):
    """The members ``rule`` reaches for ``obj``, their reasons, and how many were left out.

    Returns ``(members, reasons, skipped)``: ``reasons`` maps a member id to
    why a dynamic set named them, ``skipped`` counts those left out by the
    view filter or their opt-out. With ``captured`` (``capture``), the dynamic
    sets are those taken when the event happened.
    """
    reasons = {}
    for name in rule.dynamic:
        if name in trigger.dynamic:
            if captured is None:
                named = [
                    (member.pk, reason)
                    for member, reason in triggers.DYNAMIC_SETS[name].members(obj)
                ]
            else:
                named = captured["recipients"].get(name, [])
            for pk, reason in named:
                reasons.setdefault(pk, reason)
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


def dispatch(name, model, pk, event=None, captured=None):
    """Notify every active rule of trigger ``name`` about the object ``model`` ``pk``.

    ``event`` identifies the ``notify.emit``: dispatching it again sends
    nothing twice. ``captured`` is what ``notify.emit`` took of the object
    (``capture``); with it, the object may have been deleted since.
    """
    trigger = triggers.get(name)
    model = apps.get_model(model)
    obj = model._base_manager.filter(pk=pk).first()
    if obj is None:
        if captured is None:
            # Deleted before the task ran, and nothing was taken of it.
            return
        # Deleted before the task ran: what was taken of it is enough, the
        # object stands for its id only.
        obj = model(pk=pk)
    event = event or uuid.uuid4().hex
    for rule in NotificationRule.objects.filter(trigger=name, active=True).order_by("pk"):
        dispatch_rule(rule, trigger, obj, event, captured)


def claim(rule, obj, event, members, context=None):
    """Record a delivery of ``event`` for each of ``members``; returns those this call recorded.

    One row at a time: of two dispatches of the same event running at once,
    each member is claimed, and mailed, by one of them only. ``context``, the
    text's values taken when the event happened, is kept for the digest.
    """
    content_type = ContentType.objects.get_for_model(obj)
    claimed = []
    for member in members:
        _delivery, created = NotificationDelivery.objects.get_or_create(
            rule=rule,
            event=event,
            member=member,
            defaults={"content_type": content_type, "object_id": obj.pk, "context": context},
        )
        if created:
            claimed.append(member)
    return claimed


def _done(deliveries):
    # The text's values are kept only until the mail is sent.
    deliveries.update(sent_at=timezone.now(), context=None)


def dispatch_rule(rule, trigger, obj, event, captured=None):
    context = None if captured is None else captured["context"]
    members, reasons, skipped = recipients(rule, trigger, obj, captured)
    members = claim(rule, obj, event, members, context)
    if members and rule.mode == NotificationRule.IMMEDIATE:
        if not trigger.duty and flooded(rule):
            logger.warning(
                "Notification rule %s went beyond %d mails this hour; "
                "the rest of the hour goes to the daily digest.",
                rule.pk,
                settings.NOTIFY_MAX_PER_RULE_PER_HOUR,
            )
        else:
            send_now(rule, trigger, obj, event, members, reasons, context)
    # One event per dispatch, also when nobody was left. Counts only: who
    # got it is in the delivery table, for a while.
    audit.event("notification.sent", obj, rule=rule.pk, recipients=len(members), skipped=skipped)


def send_now(rule, trigger, obj, event, members, reasons, context=None):
    def done(members):
        _done(NotificationDelivery.objects.filter(rule=rule, event=event, member__in=members))

    # Nobody to retry for a member without an address to send to.
    lost = unreachable(members)
    done([m for m in members if m.pk in lost])
    members = [m for m in members if m.pk not in lost]
    if not members:
        return
    if context is None:
        context = trigger.context(obj)
    text = getattr(settings, trigger.default_text)
    outcome = _send(rule, trigger, str(trigger.subject), text, members, context, reasons)
    # Not sent: the digest tries again.
    if outcome.status != NOT_SENT:
        done(members)


def send_digests():
    """Send every waiting notification: one mail per rule and member. Returns the mails sent.

    The view filter and the opt-out are asked again, as both may have changed
    since. A duty notification is sent with the values taken when it happened,
    also when its object is gone. A notification of a configurable trigger
    about a deleted object, or one of a trigger no longer declared, is
    dropped, and so is one for a member it cannot reach.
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
        _done(NotificationDelivery.objects.filter(pk__in=[d.pk for d in deliveries]))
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
        context = delivery.context
        if context is None:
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
