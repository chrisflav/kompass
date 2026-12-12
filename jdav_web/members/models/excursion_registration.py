"""Registration for an excursion by a personal link (#120).

A leader invites existing members; each invitation carries a random key, and
the member registers or declines on a public page behind it, with one
optional free-text answer. Registering puts the member on the excursion's
participant list and writes the answer into the entry's comment.

Withdrawing or declining removes only a list entry the registration itself
created; an entry a leader added by hand stays on the list, without the
answer.
"""

import audit
import notify
from contrib.models import CommonModel
from contrib.rules import has_global_perm
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.db import models
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from mailer.mailutils import flow_link
from members.rules import is_leader_of_excursion

from .base import gen_key
from .member_on_list import NewMemberOnList

# Marks the line of a participant's comment that holds the answer of the
# registration, so that a new answer replaces it and the leader's notes stay.
ANSWER_PREFIX = "Anmeldung: "

#: The page of the frontend a registration link opens.
REGISTRATION_PATH = "/freizeit/anmelden"


def _excursion_rules(app_perm):
    return has_global_perm(f"members.{app_perm}_global_freizeit") | is_leader_of_excursion


class ExcursionRegistrationSettings(CommonModel):
    """How members register for one excursion, created when first needed."""

    excursion = models.OneToOneField(
        "Freizeit",
        verbose_name=_("Excursion"),
        on_delete=models.CASCADE,
        related_name="registration_settings",
    )
    open = models.BooleanField(
        _("Registration open"),
        default=False,
        help_text=_("Registration links work only while registration is open."),
    )
    deadline = models.DateTimeField(
        _("Registration deadline"),
        null=True,
        blank=True,
        help_text=_("Empty means the begin of the excursion. At the latest its end."),
    )
    capacity = models.PositiveIntegerField(
        _("Maximum number of participants"),
        null=True,
        blank=True,
        help_text=_("Registrations beyond it are refused. Empty means no limit."),
    )
    question = models.CharField(
        _("Question"),
        max_length=200,
        blank=True,
        default="",
        help_text=_("The prompt of the free-text answer. Empty means no answer is asked for."),
    )
    consent_text = models.TextField(
        _("Consent text"),
        blank=True,
        default="",
        help_text=_(
            "The text of a tick box every member must tick to register. Empty means no tick box."
        ),
    )

    class Meta(CommonModel.Meta):
        verbose_name = _("Excursion registration settings")
        verbose_name_plural = _("Excursion registration settings")
        rules_permissions = {
            "add_obj": _excursion_rules("change"),
            "view_obj": _excursion_rules("view"),
            "change_obj": _excursion_rules("change"),
            "delete_obj": _excursion_rules("change"),
        }

    def __str__(self):
        return str(self.excursion)

    def clean(self):
        super().clean()
        if self.deadline is not None and self.deadline > self.excursion.end:
            raise ValidationError(
                {"deadline": _("The deadline must not be after the end of the excursion.")}
            )

    def effective_deadline(self):
        """The deadline, but never after the end of the excursion.

        The excursion's dates may move after the deadline was set; the links
        stop working once it is over all the same.
        """
        return min(self.deadline or self.excursion.date, self.excursion.end)

    def accepts_answers(self, now=None):
        """Whether the links of this excursion work: open and before the deadline."""
        return self.open and (now or timezone.now()) < self.effective_deadline()

    def registered_count(self):
        """The participants on the list, the leaders not counted."""
        return self.excursion.participant_count

    def is_full(self):
        return self.capacity is not None and self.registered_count() >= self.capacity


class ExcursionInvitation(CommonModel):
    """A member's personal invitation to register for an excursion."""

    PENDING = "pending"
    REGISTERED = "registered"
    DECLINED = "declined"
    STATUS_CHOICES = [
        (PENDING, _("Pending")),
        (REGISTERED, _("Registered")),
        (DECLINED, _("Declined")),
    ]

    excursion = models.ForeignKey(
        "Freizeit",
        verbose_name=_("Excursion"),
        on_delete=models.CASCADE,
        related_name="registration_invitations",
    )
    member = models.ForeignKey(
        "Member",
        verbose_name=_("Member"),
        on_delete=models.CASCADE,
        related_name="excursion_invitations",
    )
    key = models.CharField(max_length=32, default=gen_key, db_index=True, editable=False)
    status = models.CharField(_("Status"), max_length=10, choices=STATUS_CHOICES, default=PENDING)
    sent_at = models.DateTimeField(_("Sent at"), null=True, blank=True)
    responded_at = models.DateTimeField(_("Responded at"), null=True, blank=True)
    participant = models.ForeignKey(
        NewMemberOnList,
        verbose_name=_("Participant"),
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    participant_created = models.BooleanField(
        _("Participant entry created by the registration"),
        default=False,
        help_text=_("Only an entry the registration created is removed when the member withdraws."),
    )
    consent_at = models.DateTimeField(
        _("Consent given at"),
        null=True,
        blank=True,
        help_text=_("When the member ticked the consent box on registering, if one was asked for."),
    )
    created_by = models.ForeignKey(
        "Member",
        verbose_name=_("Created by"),
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="created_excursion_invitations",
    )

    class Meta(CommonModel.Meta):
        verbose_name = _("Excursion invitation")
        verbose_name_plural = _("Excursion invitations")
        constraints = [
            models.UniqueConstraint(
                fields=["excursion", "member"], name="members_excursioninvitation_unique"
            ),
        ]
        rules_permissions = {
            "add_obj": _excursion_rules("change"),
            "view_obj": _excursion_rules("view"),
            "change_obj": _excursion_rules("change"),
            "delete_obj": _excursion_rules("change"),
        }

    def __str__(self):
        return "{} – {}".format(self.excursion, self.member)

    def link(self):
        """The member's personal registration link."""
        return flow_link(REGISTRATION_PATH, self.key)

    def answer(self):
        """The answer the member gave, read from the participant's comment."""
        if self.participant is None:
            return ""
        for line in self.participant.comments.splitlines():
            if line.startswith(ANSWER_PREFIX):
                return line[len(ANSWER_PREFIX) :]
        return ""

    def respond(self, attending, answer="", consent=False):
        """Register or decline as the member, and say what happened.

        Registering puts the member on the participant list, or keeps the
        entry a leader made already, and writes ``answer`` into its comment.
        When the registration asks for consent, registering needs ``consent``
        and records when it was given; nothing else is stored of it.
        Declining after registering takes the entry off the list again if the
        registration created it; an entry a leader made stays, without the
        answer. The capacity is checked under a lock on the settings, so that
        two members registering at once cannot both take the last place. The
        invitation is read again under that lock, so that two answers through
        the same link at once act one after the other. Returns the name of the
        audit event it recorded, or ``None`` when nothing changed; a change
        also notifies the excursion's leaders (``notify``).
        """
        with transaction.atomic():
            settings = ExcursionRegistrationSettings.objects.select_for_update().get(
                excursion=self.excursion_id
            )
            self.refresh_from_db(fields=["status", "participant", "participant_created"])
            if attending:
                event = self._register(settings, answer, consent)
            else:
                event = self._decline()
            self.responded_at = timezone.now()
            self.save(
                update_fields=[
                    "status",
                    "participant",
                    "participant_created",
                    "responded_at",
                    "consent_at",
                ]
            )
            if event is not None:
                audit.event(event, obj=self.excursion, member=self.member_id)
                notify.emit("excursion.participant_registered", self)
        return event

    def _register(self, settings, answer, consent):
        if settings.consent_text and not consent:
            raise ValidationError(_("Please tick the consent box to register."))
        self.consent_at = timezone.now() if settings.consent_text else None
        entry = self.participant
        if entry is None:
            entry = self._existing_entry()
            self.participant_created = entry is None
        if entry is None:
            if settings.is_full():
                raise ValidationError(_("Sorry, the excursion is fully booked."))
            entry = NewMemberOnList(memberlist=self.excursion, member=self.member)
        if settings.question:
            entry.comments = with_answer(entry.comments, answer)
        entry.save()
        event = None if self.status == self.REGISTERED else "excursion.registered"
        self.status = self.REGISTERED
        self.participant = entry
        return event

    def _existing_entry(self):
        content_type = ContentType.objects.get_for_model(self.excursion)
        return NewMemberOnList.objects.filter(
            content_type=content_type, object_id=self.excursion_id, member=self.member_id
        ).first()

    def _decline(self):
        if self.status == self.REGISTERED:
            event = "excursion.registration_withdrawn"
            entry = self.participant
            if entry is not None and self.participant_created:
                entry.delete()
            elif entry is not None:
                entry.comments = with_answer(entry.comments, "")
                entry.save(update_fields=["comments"])
        elif self.status == self.PENDING:
            event = "excursion.registration_declined"
        else:
            event = None
        self.status = self.DECLINED
        self.consent_at = None
        self.participant = None
        self.participant_created = False
        return event


def mailable(member):
    """Whether an invitation may be mailed to ``member``.

    An invitation is a mass mail: members who opted out of the newsletter are
    left out (D-R1), and so are those without an address.
    """
    return member.gets_newsletter and bool(member.email or member.alternative_email)


def with_answer(comments, answer):
    """``comments`` with the registration's line replaced by ``answer``.

    The answer is kept on one line; an empty answer drops the line. The
    other lines are the leader's notes and stay as they are.
    """
    lines = [line for line in comments.splitlines() if not line.startswith(ANSWER_PREFIX)]
    answer = " ".join(answer.split())
    if answer:
        lines.append(ANSWER_PREFIX + answer)
    return "\n".join(lines)
