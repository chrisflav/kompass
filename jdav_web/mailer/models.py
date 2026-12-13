import datetime
import logging
import os
import secrets

import audit
from contrib.models import CommonModel
from contrib.rules import has_global_perm
from django import forms
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.core.validators import validate_email
from django.db import models
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _
from utils import RestrictedFileField

from . import templating
from .addresses import name_unchanged
from .addresses import username_conflict
from .mailutils import addr_with_name
from .mailutils import get_content
from .mailutils import NOT_SENT
from .mailutils import PARTLY_SENT
from .mailutils import send
from .mailutils import SENT
from .recipients import RecipientSet
from .rules import is_creator

logger = logging.getLogger(__name__)

#: the longest subject of a message or template, as long as the delivery log
#: keeps; a long subject header is folded over several lines when it is sent
SUBJECT_MAX_LENGTH = 255

alphanumeric = RegexValidator(
    r"^[0-9a-zA-Z._-]*$", _("Only alphanumeric characters, ., - and _ are allowed")
)


class EmailAddress(models.Model):
    """Represents an email address, that is forwarded to specific members"""

    name = models.CharField(_("name"), max_length=50, validators=[alphanumeric], unique=True)
    external_email = models.EmailField(
        _("external email address"),
        blank=True,
        help_text=_(
            "Set this to an arbitrary external email address. "
            "No forwarding happens for external email addresses; "
            "forwarding fields (participants, groups) must be left empty."
        ),
    )
    to_members = models.ManyToManyField(
        "members.Member", verbose_name=_("Forward to participants"), blank=True
    )
    to_groups = models.ManyToManyField(
        "members.Group", verbose_name=_("Forward to group"), blank=True
    )
    to_external = models.JSONField(
        _("Forward to external addresses"),
        default=list,
        blank=True,
        help_text=_(
            "Plain e-mail addresses outside of Kompass to forward to, "
            "for example a mailbox of the section."
        ),
    )
    internal_only = models.BooleanField(
        verbose_name=_("Restrict to internal email addresses"),
        # the help_text stays free of settings so that it is the same in every
        # deployment, the admin form below names the configured domains
        help_text=_(
            "Only allow forwarding to this e-mail address from one of the internal domains."
        ),
        default=False,
    )
    allowed_senders = models.ManyToManyField(
        "members.Group",
        verbose_name=_("Allowed sender"),
        help_text=_(
            "Only forward e-mails of members of selected groups. Leave empty to allow all senders."
        ),
        blank=True,
        related_name="allowed_sender_on_emailaddresses",
    )

    @property
    def email(self):
        if self.external_email:
            return self.external_email
        return "{}@{}".format(self.name, settings.DOMAIN)

    @property
    def forwards(self):
        if self.external_email:
            return set()
        mails = {member.email for member in self.to_members.all()}
        mails.update(
            [member.email for group in self.to_groups.all() for member in group.member_set.all()]
        )
        known = {mail.lower() for mail in mails if mail}
        mails.update(target for target in self.to_external if target.lower() not in known)
        return mails

    def __str__(self):
        return self.email

    def clean(self):
        super().clean()
        self.to_external = clean_external_targets(self.to_external)
        if name_unchanged(self, "name"):
            return
        conflict = username_conflict(self.name)
        if conflict:
            raise ValidationError({"name": conflict})

    class Meta:
        verbose_name = _("email address")
        verbose_name_plural = _("email addresses")


def clean_external_targets(targets):
    """Validate and normalise the external forwarding targets of an alias.

    Returns the addresses stripped and without duplicates (compared case
    insensitively), in their given order. Raises a ``ValidationError`` on
    ``to_external`` for an invalid address, for an address in
    ``settings.DOMAIN`` and for more than ``settings.MAIL_MAX_EXTERNAL_FORWARDS``
    addresses.

    Mail to ``settings.DOMAIN`` is routed by kompass itself, so a target there
    would send every copy straight back to the router: forwarding to one of
    our own addresses is what ``to_members`` and ``to_groups`` are for.
    """
    if targets is None:
        return []
    if not isinstance(targets, list | tuple) or not all(isinstance(t, str) for t in targets):
        raise ValidationError({"to_external": _("Enter a list of e-mail addresses.")})
    cleaned = []
    seen = set()
    errors = []
    domain = settings.DOMAIN.lower()
    for target in targets:
        target = target.strip()
        if not target or target.lower() in seen:
            continue
        try:
            validate_email(target)
        except ValidationError:
            errors.append(_("%(address)s is not a valid e-mail address.") % {"address": target})
            continue
        if target.rpartition("@")[2].lower() == domain:
            errors.append(
                _(
                    "%(address)s is an address of Kompass itself. Forward to its members "
                    "or groups instead."
                )
                % {"address": target}
            )
            continue
        seen.add(target.lower())
        cleaned.append(target)
    limit = settings.MAIL_MAX_EXTERNAL_FORWARDS
    if len(cleaned) > limit:
        errors.append(_("At most %(limit)d external addresses are allowed.") % {"limit": limit})
    if errors:
        raise ValidationError({"to_external": errors})
    return cleaned


def forwarding_error(external_email, groups, members, external=()):
    """The error for an alias' forwarding targets, or ``None`` if they are fine.

    An internal alias needs a group, a member or an external address to forward
    to, an external one is delivered elsewhere and must not have any.
    """
    if external_email:
        if groups or members or external:
            return _(
                "No forwarding happens for external email addresses. "
                "Please leave the forwarding fields (participants, groups, "
                "external addresses) empty."
            )
        return None
    if not groups and not members and not external:
        return _(
            "Either a group, at least one member or an external address is required "
            "as forward recipient."
        )
    return None


class EmailAddressForm(forms.ModelForm):
    class Meta:
        model = EmailAddress
        exclude = []

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["internal_only"].help_text = _(
            "Only allow forwarding to this e-mail address from one of the following domains: %(domains)s."
        ) % {"domains": ", ".join(settings.ALLOWED_EMAIL_DOMAINS_FOR_INVITE_AS_USER)}

    def clean(self):
        super().clean()
        error = forwarding_error(
            self.cleaned_data.get("external_email"),
            self.cleaned_data.get("to_groups"),
            self.cleaned_data.get("to_members"),
            self.cleaned_data.get("to_external"),
        )
        if error:
            raise ValidationError(error)


class MailTemplate(models.Model):
    """A subject and body to start a message from, with ``{placeholder}`` fields.

    The placeholders a template may use depend on its ``context_kind`` (see
    :mod:`mailer.templating`), and are checked when it is saved. A template is
    a starting point: a message made from it is a copy, so editing the template
    never changes a message.
    """

    NONE = "none"
    EXCURSION = "excursion"
    GROUP = "group"
    EXCURSION_INVITATION = "excursion_invitation"
    CONTEXT_KINDS = [
        (NONE, _("No object")),
        (EXCURSION, _("Excursion")),
        (GROUP, _("Group")),
        (EXCURSION_INVITATION, _("Excursion invitation")),
    ]

    name = models.CharField(_("name"), max_length=80)
    subject = models.CharField(_("subject"), max_length=SUBJECT_MAX_LENGTH)
    body = models.TextField(_("body"))
    context_kind = models.CharField(
        _("context"), max_length=32, choices=CONTEXT_KINDS, default=NONE
    )
    shared = models.BooleanField(_("shared"), default=False)
    created_by = models.ForeignKey(
        "members.Member",
        verbose_name=_("Created by"),
        blank=True,
        null=True,
        on_delete=models.SET_NULL,
        related_name="created_mail_templates",
    )
    archived = models.BooleanField(_("archived"), default=False)

    class Meta:
        verbose_name = _("mail template")
        verbose_name_plural = _("mail templates")
        ordering = ["name", "id"]
        default_permissions = ()
        # ``mail_templates.manage`` of the permission redesign (D-T1)
        permissions = (
            ("manage_mailtemplate", _("Can manage shared and other people's mail templates")),
        )

    def __str__(self):
        return self.name

    @property
    def templating_kind(self):
        """The context kind of :mod:`mailer.templating` the placeholders come from."""
        return templating.RECIPIENT if self.context_kind == self.NONE else self.context_kind

    def clean(self):
        super().clean()
        errors = {}
        for field in ("subject", "body"):
            try:
                templating.check(getattr(self, field), self.templating_kind)
            except templating.TemplateError as e:
                errors[field] = [str(e)]
        if (
            "body" not in errors
            and self.context_kind == self.EXCURSION_INVITATION
            and "registration_link" not in templating.placeholders_in(self.body)
        ):
            errors["body"] = [
                _("An excursion invitation must contain the placeholder {registration_link}.")
            ]
        if errors:
            raise ValidationError(errors)


# Create your models here.
class Message(CommonModel):
    """Represents a message that can be sent to some members

    Sending runs in a Celery task (D-T3): :meth:`enqueue` queues the message,
    the task claims it and calls :meth:`submit`. ``send_state`` tells how the
    latest send went, and only a message that is not queued or being sent can
    be queued, so no message is sent twice by one request, a double click or a
    task delivered twice. ``sent`` stays true once a send succeeded.

    Sending is at most once: a worker that dies after claiming a message leaves
    it ``sending``, and the beat task ``mailer.tasks.fail_stale_messages`` marks
    it ``failed`` after ``STALE_AFTER``, so it can be sent again by hand. It is
    never sent again on its own, as some of its mails may have gone out.

    The state only changes by a conditional update (:meth:`set_send_state`):
    :meth:`save` leaves it out, so an edit loaded before the message was queued
    cannot put it back.
    """

    QUEUED = "queued"
    SENDING = "sending"
    SENT = "sent"
    PARTLY_SENT = "partly_sent"
    FAILED = "failed"
    SEND_STATES = [
        ("", _("Not sent")),
        (QUEUED, _("Queued")),
        (SENDING, _("Being sent")),
        (SENT, _("Sent")),
        (PARTLY_SENT, _("Partly sent")),
        (FAILED, _("Failed")),
    ]
    #: the states of a message on its way out, which nobody may change or queue again
    BUSY = (QUEUED, SENDING)
    #: the fields only :meth:`set_send_state` writes
    STATE_FIELDS = ("send_state", "send_state_changed_at")
    #: how long a message may stay queued or being sent before it counts as failed
    STALE_AFTER = datetime.timedelta(minutes=30)

    subject = models.CharField(_("subject"), max_length=SUBJECT_MAX_LENGTH)
    content = models.TextField(_("content"))
    to_groups = models.ManyToManyField("members.Group", verbose_name=_("to group"), blank=True)
    to_freizeit = models.ForeignKey(
        "members.Freizeit",
        verbose_name=_("to freizeit"),
        on_delete=models.CASCADE,
        blank=True,
        null=True,
    )
    to_notelist = models.ForeignKey(
        "members.MemberNoteList",
        verbose_name=_("to notes list"),
        on_delete=models.CASCADE,
        blank=True,
        null=True,
    )
    to_members = models.ManyToManyField("members.Member", verbose_name=_("to member"), blank=True)
    reply_to = models.ManyToManyField(
        "members.Member",
        verbose_name=_("reply to participant"),
        blank=True,
        related_name="reply_to",
    )
    reply_to_email_address = models.ManyToManyField(
        "mailer.EmailAddress",
        verbose_name=_("reply to custom email address"),
        blank=True,
        related_name="reply_to_email_addr",
    )
    sent = models.BooleanField(_("sent"), default=False)
    created_by = models.ForeignKey(
        "members.Member",
        verbose_name=_("Created by"),
        blank=True,
        null=True,
        on_delete=models.SET_NULL,
        related_name="created_messages",
    )
    created_at = models.DateTimeField(_("created"), auto_now_add=True)
    template = models.ForeignKey(
        MailTemplate,
        verbose_name=_("template"),
        blank=True,
        null=True,
        on_delete=models.SET_NULL,
        related_name="messages",
    )
    personalised = models.BooleanField(
        _("personalised"),
        default=False,
        help_text=_(
            "Made from a template and naming {prename} or {name}: every recipient gets "
            "a mail of their own with these filled in."
        ),
    )
    send_state = models.CharField(
        _("sending"), max_length=16, choices=SEND_STATES, default="", blank=True
    )
    send_state_changed_at = models.DateTimeField(
        _("sending state changed at"), null=True, blank=True
    )

    def save(self, *args, **kwargs):
        # D-T2: only a message made from a template replaces {prename} and {name}.
        # Decided on every save, so an edit anywhere (API or admin) keeps it right.
        self.personalised = self.template_id is not None and templating.personalisable(
            self.subject, self.content
        )
        if not self._state.adding and self.pk is not None and "update_fields" not in kwargs:
            # Only ``set_send_state`` changes the state (D-T3). This also never
            # inserts a message deleted since it was loaded again.
            kwargs["update_fields"] = [
                f.name
                for f in self._meta.concrete_fields
                if not f.primary_key and f.name not in self.STATE_FIELDS
            ]
        super().save(*args, **kwargs)

    @classmethod
    def set_send_state(cls, pk, state, *, only_from=None, **fields):
        """Move message ``pk`` to ``state``, if it is in one of ``only_from`` (any if ``None``).

        One conditional update, so two runs cannot both make the same move.
        ``fields`` are written along. Returns whether the message moved.
        """
        messages = cls.objects.filter(pk=pk)
        if only_from is not None:
            messages = messages.filter(send_state__in=only_from)
        return bool(
            messages.update(send_state=state, send_state_changed_at=timezone.now(), **fields)
        )

    @property
    def busy(self):
        """Whether the message is queued or being sent."""
        return self.send_state in self.BUSY

    def __str__(self):
        return self.subject

    def get_dropdown_display(self):
        """Return a string suitable for display in admin dropdown menus."""
        return self.subject

    def get_recipients(self):
        recipients = [g.name for g in self.to_groups.all()]
        if self.to_freizeit is not None:
            recipients.append(self.to_freizeit.name)
        if self.to_notelist is not None:
            recipients.append(self.to_notelist.title)
        # set by ``prefetch_recipients``, otherwise the members are counted
        # in the database, so that a long member list is never loaded
        member_count = getattr(self, "_member_count", None)
        if member_count is None:
            member_count = self.to_members.count()
        if 3 > member_count > 0:
            recipients.extend([m.name for m in self.to_members.all()])
        elif member_count > 2:
            recipients.append(gettext("Some other members"))
        return ", ".join(recipients)

    get_recipients.short_description = _("recipients")

    @classmethod
    def prefetch_recipients(cls, messages):
        """Load what ``get_recipients`` reads for all ``messages`` at once.

        The number of queries does not depend on the number of messages. The
        members are only counted, and their names are loaded just for the
        messages that list them by name. Like ``to_members``, the count only
        includes confirmed members.
        """
        messages = list(messages)
        models.prefetch_related_objects(messages, "to_freizeit", "to_notelist", "to_groups")
        through = cls.to_members.through
        counts = dict(
            through.objects.filter(message__in=messages, member__confirmed=True)
            .values("message")
            .annotate(count=models.Count("member"))
            .values_list("message", "count")
        )
        for message in messages:
            message._member_count = counts.get(message.pk, 0)
        member_model = cls._meta.get_field("to_members").related_model
        models.prefetch_related_objects(
            [message for message in messages if 3 > message._member_count > 0],
            models.Prefetch(
                "to_members",
                queryset=member_model.objects.only("id", "prename", "lastname"),
            ),
        )
        return messages

    def recipient_set(self):
        """The recipients chosen in the ``to_*`` fields."""
        return RecipientSet(
            groups=self.to_groups.all(),
            members=self.to_members.all(),
            excursion=self.to_freizeit,
            notelist=self.to_notelist,
        )

    def enqueue(self, sender):
        """Queue the message for the Celery task that sends it, as ``sender``.

        Returns ``False`` and queues nothing if the message is already queued
        or being sent. The task is started once the current transaction is
        committed, so it finds the message queued.
        """
        queued = (
            Message.objects.filter(pk=self.pk)
            .exclude(send_state__in=self.BUSY)
            .update(send_state=self.QUEUED, send_state_changed_at=timezone.now())
        )
        if not queued:
            return False
        self.send_state = self.QUEUED
        pk, sender_pk = self.pk, sender.pk
        transaction.on_commit(lambda: Message._start_sending(pk, sender_pk))
        return True

    @classmethod
    def _start_sending(cls, pk, sender_pk):
        """Hand the queued message ``pk`` to the task; if the broker refuses it, it failed."""
        from .tasks import send_message  # tasks imports this module

        try:
            send_message.delay(pk, sender_pk)
        except Exception:
            logger.exception("Message %s could not be queued for sending.", pk)
            cls.set_send_state(pk, cls.FAILED, only_from=(cls.QUEUED,))

    def submit(self, sender=None):
        """Sends the mail to the specified group of members

        Called by the task ``mailer.tasks.send_message``; queue a message with
        :meth:`enqueue`. Sets ``send_state`` to ``sent``, ``partly_sent`` or
        ``failed``, by an update, so a message deleted meanwhile stays deleted.
        """
        members = self.recipient_set().members_for()
        filtered = [m for m in members if m.gets_newsletter]
        logger.info(f"sending mail to {filtered}")

        attach = [a.f.path for a in Attachment.objects.filter(msg__id=self.pk) if a.f.name]

        emails = [member.email for member in filtered]
        emails.extend([member.alternative_email for member in filtered if member.alternative_email])
        # remove any underscores from subject to prevent Arne from using
        # terrible looking underscores in subjects
        self.subject = self.subject.replace("_", " ")
        # generate message id
        message_id = "<{pk}@{domain}>".format(pk=self.pk, domain=settings.DOMAIN)
        # reply to addresses
        reply_to = [jl.association_email for jl in self.reply_to.all()]
        reply_to.extend([ml.email for ml in self.reply_to_email_address.all()])
        # set correct from address
        # if the sender is none or if sending from association emails has been
        # disabled, use the default sending mail
        if sender is None:
            from_addr = addr_with_name(settings.DEFAULT_SENDING_MAIL, settings.DEFAULT_SENDING_NAME)
        elif sender and settings.SEND_FROM_ASSOCIATION_EMAIL:
            from_addr = addr_with_name(sender.association_email, sender.name)
        else:
            from_addr = addr_with_name(settings.DEFAULT_SENDING_MAIL, sender.name)
        # if sending from the association email has been disabled,
        # a sender was supplied and the reply to is empty, add the sender's
        # DAV360 email as reply to
        if (
            sender
            and not settings.SEND_FROM_ASSOCIATION_EMAIL
            and sender.has_internal_email()
            and reply_to == []
        ):
            reply_to.append(addr_with_name(sender.email, sender.name))
        success, sent = NOT_SENT, 0
        try:
            if self.personalised:
                outcome = self._submit_personalised(
                    members, from_addr, reply_to, message_id, attach
                )
                success, sent = outcome.status, outcome.sent
            else:
                success = send(
                    self.subject,
                    get_content(self.content, registration_complete=True),
                    from_addr,
                    emails,
                    message_id=message_id,
                    attachments=attach,
                    reply_to=reply_to,
                )
                # ``send`` mails every address once, and all or none of them.
                sent = len(set(emails)) if success != NOT_SENT else 0
            if success == SENT or success == PARTLY_SENT:
                self.sent = True
                # A message that was not sent stays a draft, attachments included.
                for a in Attachment.objects.filter(msg__id=self.pk):
                    if a.f.name:
                        os.remove(a.f.path)
                    a.delete()
        except Exception as e:
            # ``success`` tells whether the mails were handed over before this
            logger.error(f"Caught exception while sending email: {e}")
        finally:
            self.send_state = {SENT: self.SENT, PARTLY_SENT: self.PARTLY_SENT}.get(
                success, self.FAILED
            )
            self.set_send_state(self.pk, self.send_state, subject=self.subject, sent=self.sent)
        if success == NOT_SENT:
            logger.error(f"Message {self.pk} could not be sent.")
        audit.event(
            "message.sent",
            obj=self,
            result=success,
            recipients=sent,
            **({"template": self.template_id} if self.template_id else {}),
        )
        return success

    def _submit_personalised(self, members, sender, reply_to, message_id, attachments):
        """One mail per recipient, with their ``{prename}`` and ``{name}`` filled in (D-T2).

        Only these two fields are replaced; every other brace is sent as written.
        Returns the ``Outcome``.
        """
        from . import outbox  # outbox imports this module

        template = outbox.Template(
            templating.recipient_template(self.subject),
            templating.recipient_template(get_content(self.content, registration_complete=True)),
        )
        return outbox.send_personalised(
            template,
            members,
            {},
            kind=outbox.NEWSLETTER,
            sender=sender,
            reply_to=reply_to,
            message_id=message_id,
            attachments=attachments,
        )

    def add_members(self, queryset):
        self.to_members.add(*queryset)
        self.save()

    @classmethod
    def filter_queryset_by_change_permissions_member(cls, member, queryset):
        return member.filter_messages_by_permissions(queryset)

    @classmethod
    def filter_queryset_by_change_permissions(cls, user, queryset=None):
        queryset = super().filter_queryset_by_change_permissions(user, queryset)
        return queryset.filter(sent=False).exclude(send_state__in=cls.BUSY)

    class Meta(CommonModel.Meta):
        verbose_name = _("message")
        verbose_name_plural = _("messages")
        permissions = (("submit_mails", _("Can submit mails")),)
        rules_permissions = {
            "view_obj": has_global_perm("mailer.view_global_message") | is_creator,
            "change_obj": has_global_perm("mailer.change_global_message") | is_creator,
            "delete_obj": has_global_perm("mailer.delete_global_message") | is_creator,
        }


class MessageForm(forms.ModelForm):
    class Meta:
        model = Message
        exclude = []

    def clean(self):
        group = self.cleaned_data.get("to_groups")
        freizeit = self.cleaned_data.get("to_freizeit")
        notelist = self.cleaned_data.get("to_notelist")
        members = self.cleaned_data.get("to_members")
        if not group and freizeit is None and not members and notelist is None:
            raise ValidationError(
                _("Either a group, a memberlist or at least one member is required as recipient")
            )


class Attachment(CommonModel):
    """Represents an attachment to an email"""

    msg = models.ForeignKey(Message, on_delete=models.CASCADE)
    # file (not naming it file because of builtin)
    f = RestrictedFileField(_("file"), upload_to="attachments", max_upload_size=10)

    def __str__(self):
        return os.path.basename(self.f.name) if self.f.name else str(_("Empty"))

    class Meta:
        verbose_name = _("attachment")
        verbose_name_plural = _("attachments")
        rules_permissions = {
            "add_obj": has_global_perm("mailer.view_global_message") | is_creator,
            "view_obj": has_global_perm("mailer.view_global_message") | is_creator,
            "change_obj": has_global_perm("mailer.change_global_message") | is_creator,
            "delete_obj": has_global_perm("mailer.delete_global_message") | is_creator,
        }


class MailDeliveryState(models.Model):
    """Delivery health of one external address we forward to.

    Keyed on the address rather than on a member: suppression is a property of
    the mailbox, and two members may legitimately share one. Bounces are
    reported asynchronously by the receiving side, so this is the only place
    where we learn that an address has stopped working.
    """

    email = models.EmailField(_("email"), max_length=254, unique=True)
    hard_bounces = models.PositiveIntegerField(_("hard bounces"), default=0)
    soft_bounces = models.PositiveIntegerField(_("soft bounces"), default=0)
    last_bounce_at = models.DateTimeField(_("last bounce"), null=True, blank=True)
    last_bounce_status = models.CharField(_("last status"), max_length=32, blank=True)
    last_bounce_detail = models.TextField(_("last bounce detail"), blank=True)
    suspended = models.BooleanField(
        _("suspended"),
        default=False,
        help_text=_("No mail is forwarded to this address until it is reactivated."),
    )

    def record_bounce(self, permanent, status="", detail=""):
        """Note a bounce and suspend the address once it is clearly gone."""
        if permanent:
            self.hard_bounces += 1
            if self.hard_bounces >= settings.MAIL_HARD_BOUNCE_LIMIT and not self.suspended:
                self.suspended = True
                audit.event("delivery.suspended", obj=self, reason="bounces")
        else:
            self.soft_bounces += 1
        self.last_bounce_at = timezone.now()
        self.last_bounce_status = status[:32]
        self.last_bounce_detail = detail[:2000]
        self.save()

    @classmethod
    def suspended_addresses(cls, emails):
        """Return the subset of ``emails`` that must not be delivered to."""
        return set(
            cls.objects.filter(email__in=list(emails), suspended=True).values_list(
                "email", flat=True
            )
        )

    def __str__(self):
        return self.email

    class Meta:
        verbose_name = _("mail delivery state")
        verbose_name_plural = _("mail delivery states")


class DeliveryAttempt(models.Model):
    """One forwarded copy of one incoming message to one target address.

    The ``token`` is carried in the envelope sender of the copy, so a bounce
    arriving later identifies exactly which address failed. The row doubles as
    the idempotency record: postfix retries the whole message when we defer it,
    and already delivered targets must not receive a second copy.
    """

    token = models.CharField(_("token"), max_length=32, unique=True)
    message_id = models.CharField(_("message id"), max_length=255, db_index=True)
    # Filtered on and listed (distinct) by the delivery log.
    address = models.CharField(_("local address"), max_length=254, db_index=True)
    recipient = models.EmailField(_("recipient"), max_length=254)
    envelope_from = models.CharField(_("envelope sender"), max_length=254, blank=True)
    subject = models.CharField(_("subject"), max_length=255, blank=True)
    # The delivery log is ordered by it, and old copies are pruned by it.
    created_at = models.DateTimeField(_("created"), auto_now_add=True, db_index=True)
    sent_at = models.DateTimeField(_("sent"), null=True, blank=True)
    bounced_at = models.DateTimeField(_("bounced"), null=True, blank=True)
    bounce_status = models.CharField(_("bounce status"), max_length=32, blank=True)

    @staticmethod
    def new_token():
        return secrets.token_urlsafe(16)[:32]

    def bounce_address(self):
        """The envelope sender to use for this copy."""
        return "{}+{}@{}".format(settings.MAIL_BOUNCE_LOCAL_PART, self.token, settings.DOMAIN)

    def __str__(self):
        return "{} -> {}".format(self.address, self.recipient)

    class Meta:
        verbose_name = _("delivery attempt")
        verbose_name_plural = _("delivery attempts")
        constraints = [
            models.UniqueConstraint(
                fields=["message_id", "recipient"], name="unique_delivery_per_recipient"
            )
        ]
