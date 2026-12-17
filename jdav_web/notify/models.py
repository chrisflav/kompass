import uuid

from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.db import models
from django.utils.translation import gettext_lazy as _

from . import triggers


def _key():
    return uuid.uuid4().hex


class NotificationRule(models.Model):
    """When ``trigger`` fires, mail these recipients.

    The recipients are the dynamic sets in ``dynamic`` (relative to the
    object, a subset of the trigger's) and, for a configurable trigger, the
    static ``to_groups`` and ``to_members``. A duty trigger takes no static
    recipients. The text is the trigger's default text from ``texts.toml``;
    choosing a mail template comes with the templates (#44).
    """

    IMMEDIATE, DAILY = "immediate", "daily"
    MODES = ((IMMEDIATE, _("immediately")), (DAILY, _("daily digest")))

    trigger = models.CharField(_("trigger"), max_length=64, choices=triggers.choices)
    to_groups = models.ManyToManyField(
        "members.Group", verbose_name=_("groups"), blank=True, related_name="+"
    )
    to_members = models.ManyToManyField(
        "members.Member", verbose_name=_("members"), blank=True, related_name="+"
    )
    dynamic = models.JSONField(_("recipients relative to the object"), default=list, blank=True)
    mode = models.CharField(_("mode"), max_length=16, choices=MODES, default=IMMEDIATE)
    opt_out_allowed = models.BooleanField(_("recipients may opt out"), default=True)
    active = models.BooleanField(_("active"), default=True)
    created_by = models.ForeignKey(
        "members.Member",
        verbose_name=_("created by"),
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )

    class Meta:
        verbose_name = _("notification rule")
        verbose_name_plural = _("notification rules")
        # Interim codename of the capability ``notifications.manage``.
        permissions = (("manage_notificationrule", _("Can manage notification rules")),)

    def __str__(self):
        return str(self.label)

    @property
    def label(self):
        trigger = triggers.REGISTRY.get(self.trigger)
        return trigger.label if trigger is not None else self.trigger

    def clean(self):
        try:
            trigger = triggers.get(self.trigger)
        except KeyError:
            raise ValidationError({"trigger": _("Unknown trigger.")}) from None
        if not isinstance(self.dynamic, list) or not set(self.dynamic) <= set(trigger.dynamic):
            raise ValidationError(
                {"dynamic": _("Choose among the recipients this trigger offers.")}
            )

    def check_static_recipients(self):
        """A duty trigger takes no static recipients (to call once they are set)."""
        trigger = triggers.get(self.trigger)
        if trigger.duty and (self.to_groups.exists() or self.to_members.exists()):
            raise ValidationError(_("This trigger takes no groups or single members."))


class NotificationOptOut(models.Model):
    """A member's state for a rule, with the key of the opt-out link in their mails."""

    rule = models.ForeignKey(NotificationRule, on_delete=models.CASCADE, related_name="opt_outs")
    member = models.ForeignKey("members.Member", on_delete=models.CASCADE, related_name="+")
    key = models.CharField(max_length=32, unique=True, default=_key)
    opted_out = models.BooleanField(default=False)

    class Meta:
        verbose_name = _("notification opt-out")
        verbose_name_plural = _("notification opt-outs")
        constraints = [
            models.UniqueConstraint(fields=["rule", "member"], name="notify_optout_unique"),
        ]

    @classmethod
    def key_for(cls, rule, member):
        return cls.objects.get_or_create(rule=rule, member=member)[0].key


class NotificationDelivery(models.Model):
    """That ``member`` was notified by ``rule`` about an object, or is to be.

    One row per (rule, event, member), where the event is one ``notify.emit``:
    a retried or doubled dispatch of the event sends nothing twice, and the
    next event about the same object, a registration that is ready again for
    example, notifies again. A row without ``sent_at`` waits for the daily
    digest. Ids only, but for the ``context`` of a duty notification that
    waits; pruned after ``RETENTION_DAYS``.
    """

    RETENTION_DAYS = 90

    rule = models.ForeignKey(NotificationRule, on_delete=models.CASCADE, related_name="+")
    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE, related_name="+")
    object_id = models.PositiveBigIntegerField()
    #: the ``notify.emit`` this row is for
    event = models.CharField(max_length=32)
    member = models.ForeignKey("members.Member", on_delete=models.CASCADE, related_name="+")
    #: the text's values of a duty notification, taken when it happened, for
    #: the digest to send it although its object is gone; dropped once sent
    context = models.JSONField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = _("notification delivery")
        verbose_name_plural = _("notification deliveries")
        constraints = [
            models.UniqueConstraint(
                fields=["rule", "event", "member"], name="notify_delivery_event_unique"
            ),
        ]
        indexes = [models.Index(fields=["rule", "sent_at"], name="notify_delivery_sent")]
