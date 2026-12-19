"""The leaders' side of the registration for an excursion by a personal link (#120).

The registration's settings, the invitations with their status, inviting a
set of members, and resending or revoking one invitation. The member's side,
behind the key, is in :mod:`members.api.public`. See
``docs/source/development_manual/design-mail-notifications-registration.rst``,
section 4.

Everything here needs ``excursions.edit`` on the excursion, today
``members.change_obj_freizeit``: inviting is managing the participants
(D-R2). Members are chosen as participants are, any confirmed member.
Groups are limited to those a message may be addressed to, the groups whose
members the caller may list (:func:`members.api.guards.listable_groups`,
offered by ``GET /api/mailer/recipient-groups``); another group is refused
on ``groups``.
Sending needs neither ``messages.create`` nor an internal address of the
leader: the mail goes out from the default address with the leaders as
``Reply-To``, and its text is a template of the kind
``excursion_invitation``, which must contain the member's link.

The mails are a mass mail, rendered and sent by a Celery task
(:func:`members.tasks.send_excursion_invitations`) once the request has
committed. Members who opted out of the newsletter are left out (D-R1). A
second invitation to the same members sends nothing again, and resending is
one member at a time; both routes have a rate limit of their own
(``[api] invitation_throttle_rate``). ``dry_run`` gives the counts without
inviting anybody, for the client to confirm.

All routes are mounted under ``/api/members``, as the other excursion routes.
"""

from datetime import datetime
from typing import Literal

import audit
from contrib.api.perms import get_authorized
from contrib.api.throttling import INVITATION_THROTTLES
from django.core.exceptions import ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils.translation import gettext_lazy as _
from mailer.models import MailTemplate
from mailer.recipients import RecipientSet
from members.models import ExcursionInvitation
from members.models import ExcursionRegistrationSettings
from members.models import Freizeit
from members.models import Group
from members.models import MemberNoteList
from members.models.excursion_registration import mailable
from members.tasks import send_excursion_invitations
from ninja import Field
from ninja import Router
from ninja import Schema

from .guards import check_group_choices
from .guards import guard_change_excursion
from .guards import guard_view_note_lists
from .guards import listable_groups
from .schemas import MemberRef
from .validation import confirmed_members

router = Router()


# --- schemas ----------------------------------------------------------------


class RegistrationSettingsOut(Schema):
    """The registration of an excursion; its defaults until it is first saved.

    ``effective_deadline`` is the deadline that applies: the begin of the
    excursion when none is set, and never after its end. ``registered``
    counts the participants on the list, the leaders not counted.
    """

    open: bool
    deadline: datetime | None = None
    effective_deadline: datetime
    capacity: int | None = None
    question: str
    consent_text: str
    registered: int
    full: bool


class RegistrationSettingsIn(Schema):
    open: bool = False
    deadline: datetime | None = None
    capacity: int | None = Field(None, ge=0)
    question: str = ""
    #: the text of a tick box registering needs; empty means none
    consent_text: str = ""


class InvitationOut(Schema):
    id: int
    member: MemberRef
    status: Literal["pending", "registered", "declined"]
    sent_at: datetime | None = None
    responded_at: datetime | None = None
    #: the member's answer to the registration's question
    answer: str
    #: when the member ticked the consent box, if one was asked for
    consent_at: datetime | None = None
    created_by: MemberRef | None = None

    @staticmethod
    def resolve_answer(obj) -> str:
        return obj.answer()


class RecipientsIn(Schema):
    """Who to invite: the members of groups, single members and a note list's members."""

    groups: list[int] = []
    members: list[int] = []
    notelist: int | None = None


class InviteIn(Schema):
    """``template_id`` names a template of the kind ``excursion_invitation``, shared or
    the caller's own; without it the default shared one is used."""

    recipients: RecipientsIn
    template_id: int | None = None
    #: count only: invite nobody, send nothing
    dry_run: bool = False


class InviteOut(Schema):
    """What an invitation did, or would do with ``dry_run``.

    ``invited``: members newly invited, whose mails are queued.
    ``already_invited``: members invited before, who get no second mail.
    ``skipped``: members left out because they opted out of the newsletter or
    have no address, named in ``skipped_members``. The excursion's leaders are
    never invited and not counted.
    """

    invited: int
    already_invited: int
    skipped: int
    skipped_members: list[MemberRef]
    dry_run: bool


class ResendIn(Schema):
    template_id: int | None = None


# --- helpers ----------------------------------------------------------------


def _settings_of(excursion):
    """The excursion's registration settings, unsaved defaults if it has none yet."""
    try:
        return excursion.registration_settings
    except ExcursionRegistrationSettings.DoesNotExist:
        return ExcursionRegistrationSettings(excursion=excursion)


def _settings_out(registration):
    return {
        "open": registration.open,
        "deadline": registration.deadline,
        "effective_deadline": registration.effective_deadline(),
        "capacity": registration.capacity,
        "question": registration.question,
        "consent_text": registration.consent_text,
        "registered": registration.registered_count(),
        "full": registration.is_full(),
    }


def _check_open(excursion):
    """Refuse to send links that would not work."""
    if not _settings_of(excursion).accepts_answers():
        raise ValidationError(
            _("Registration for this excursion is not open. Open it before inviting members.")
        )


def _template(request, template_id):
    """The invitation template to send: ``template_id``, or the default shared one.

    A template of another kind, an archived one or another person's personal
    template is refused, and so is one whose text no longer passes its checks.
    """
    templates = MailTemplate.objects.filter(
        context_kind=MailTemplate.EXCURSION_INVITATION, archived=False
    )
    if template_id is None:
        template = templates.filter(shared=True).order_by("pk").first()
        if template is None:
            raise ValidationError(
                {"template_id": [_("There is no shared template for excursion invitations.")]}
            )
    else:
        member = getattr(request.user, "member", None)
        template = templates.filter(pk=template_id).first()
        if template is None or not (
            template.shared or (member is not None and template.created_by_id == member.pk)
        ):
            raise ValidationError({"template_id": [_("You may not use this template.")]})
    try:
        template.clean()
    except ValidationError as e:
        raise ValidationError({"template_id": e.messages}) from e
    return template


def _recipient_set(request, recipients):
    """The ``RecipientSet`` of the payload, refusing unknown groups, members and note lists.

    Groups must be ones the caller may address (:func:`listable_groups`, as
    for a message's ``to_groups``): the answer and the invitations name the
    members of the groups.

    A note list needs the same permission as viewing it (``guard_view_note_lists``):
    the answer, its ``skipped_members`` and the invitations would otherwise tell
    who is on a list the caller may not see.
    """
    groups = list(Group.objects.filter(pk__in=set(recipients.groups)))
    unknown = set(recipients.groups) - {group.pk for group in groups}
    if unknown:
        raise ValidationError(
            {
                "groups": [
                    _("Unknown groups: %(ids)s")
                    % {"ids": ", ".join(str(pk) for pk in sorted(unknown))}
                ]
            }
        )
    check_group_choices(request, "groups", recipients.groups, scope=listable_groups)
    notelist = None
    if recipients.notelist is not None:
        guard_view_note_lists(request)
        notelist = MemberNoteList.objects.filter(pk=recipients.notelist).first()
        if notelist is None:
            raise ValidationError({"notelist": [_("Unknown note list.")]})
    return RecipientSet(
        groups=groups,
        members=list(confirmed_members(recipients.members, "members")),
        notelist=notelist,
    )


def _queue(invitations, template):
    """Send the mails of ``invitations`` from a worker once the request has committed."""
    ids = [invitation.pk for invitation in invitations]
    subject, body = template.subject, template.body
    transaction.on_commit(lambda: send_excursion_invitations.delay(ids, subject, body))


def _invitation(request, invitation_id):
    """An invitation whose excursion the caller may edit."""
    invitation = get_object_or_404(
        ExcursionInvitation.objects.select_related("excursion", "member"), pk=invitation_id
    )
    guard_change_excursion(request, invitation.excursion)
    return invitation


# --- settings ---------------------------------------------------------------


@router.get("/excursions/{excursion_id}/registration", response=RegistrationSettingsOut)
def retrieve_registration(request, excursion_id: int):
    """The registration settings of an excursion."""
    excursion = get_authorized(request, Freizeit, excursion_id, guard_change_excursion)
    return _settings_out(_settings_of(excursion))


@router.put("/excursions/{excursion_id}/registration", response=RegistrationSettingsOut)
def update_registration(request, excursion_id: int, payload: RegistrationSettingsIn):
    """Set the registration of an excursion; a deadline after its end is refused."""
    excursion = get_authorized(request, Freizeit, excursion_id, guard_change_excursion)
    registration = _settings_of(excursion)
    for field, value in payload.dict().items():
        setattr(registration, field, value)
    registration.full_clean()
    registration.save()
    return _settings_out(registration)


# --- invitations ------------------------------------------------------------


@router.get("/excursions/{excursion_id}/invitations", response=list[InvitationOut])
def list_invitations(request, excursion_id: int):
    """The invitations of an excursion with their status."""
    excursion = get_authorized(request, Freizeit, excursion_id, guard_change_excursion)
    return excursion.registration_invitations.select_related(
        "member", "created_by", "participant"
    ).order_by("member__prename", "member__lastname", "pk")


@router.post(
    "/excursions/{excursion_id}/invitations", response=InviteOut, throttle=INVITATION_THROTTLES
)
def invite(request, excursion_id: int, payload: InviteIn):
    """Invite the members of ``recipients`` and queue their mails.

    Creates the invitations still missing, one per member, and mails only
    those. Returns how many were invited, invited before and left out.
    """
    excursion = get_authorized(request, Freizeit, excursion_id, guard_change_excursion)
    _check_open(excursion)
    template = _template(request, payload.template_id)
    members = (
        _recipient_set(request, payload.recipients)
        .members_for()
        .exclude(pk__in=excursion.jugendleiter.values("pk"))
        .order_by("prename", "lastname", "pk")
    )
    invited_before = set(excursion.registration_invitations.values_list("member", flat=True))
    new, already_invited, skipped = [], 0, []
    for member in members:
        if member.pk in invited_before:
            already_invited += 1
        elif mailable(member):
            new.append(member)
        else:
            skipped.append(member)
    if not payload.dry_run and new:
        creator = getattr(request.user, "member", None)
        with transaction.atomic():
            # A request inviting the same members at the same time created those already.
            created = [
                ExcursionInvitation.objects.get_or_create(
                    excursion=excursion, member=member, defaults={"created_by": creator}
                )
                for member in new
            ]
            invitations = [invitation for invitation, is_new in created if is_new]
            if invitations:
                audit.event("excursion.invitations_sent", obj=excursion, count=len(invitations))
                _queue(invitations, template)
    return {
        "invited": len(new),
        "already_invited": already_invited,
        "skipped": len(skipped),
        "skipped_members": skipped,
        "dry_run": payload.dry_run,
    }


@router.post(
    "/excursion-invitations/{invitation_id}/resend",
    response=InvitationOut,
    throttle=INVITATION_THROTTLES,
)
def resend_invitation(request, invitation_id: int, payload: ResendIn):
    """Mail one member's invitation again, with the same link."""
    invitation = _invitation(request, invitation_id)
    _check_open(invitation.excursion)
    template = _template(request, payload.template_id)
    if not mailable(invitation.member):
        raise ValidationError(_("This member opted out of the newsletter or has no email address."))
    audit.event(
        "excursion.invitations_sent", obj=invitation.excursion, count=1, member=invitation.member_id
    )
    _queue([invitation], template)
    return invitation


@router.delete("/excursion-invitations/{invitation_id}", response={204: None})
def revoke_invitation(request, invitation_id: int):
    """Revoke an invitation: its link stops working.

    A member who registered stays on the participant list; the leader takes
    them off it there.
    """
    _invitation(request, invitation_id).delete()
    return 204, None
