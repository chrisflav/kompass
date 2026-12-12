"""Inline CRUD routes for excursion / note-list participants and LJP proposals.

These mirror the Django admin *inlines* on the excursion (``Freizeit``) and
member-note-list (``MemberNoteList``) change views, letting the SPA add / list /
edit / remove the parent's related rows exactly like the admin:

* ``NewMemberOnList`` — the generic-FK "participants" inline shared by both
  ``Freizeit`` (``MemberOnListInline``) and ``MemberNoteList``. Writes are gated
  on the PARENT's change permission (an inline is editable iff the parent is):
  a ``Freizeit`` parent → object-level ``members.change_obj_freizeit``; a
  ``MemberNoteList`` parent → global ``members.change_membernotelist``.
* ``LJPProposal`` (``LJPOnListInline``) and its nested ``Intervention``
  (``InterventionOnLJPInline``) — the seminar-report inline of an excursion.
  Both are gated on the owning excursion's ``members.change_obj_freizeit`` (per
  the convention that an inline is editable iff the parent excursion is), which
  is equivalent to the models' own ``is_leader`` rules_permissions.

All routes are mounted under ``/api/members`` (a second router on that prefix).
Static path segments precede single-segment ``/{id}`` routes to avoid shadowing.
"""

from datetime import date
from datetime import datetime
from decimal import Decimal
from functools import partial

from contrib.api.perms import authorize
from contrib.api.perms import get_authorized
from contrib.api.perms import partial_clean
from contrib.api.perms import save_payload
from contrib.api.resolvers import attr
from contrib.api.resolvers import display
from contrib.api.resolvers import optional_text
from contrib.api.resolvers import patch_of
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from members.models import Freizeit
from members.models import Intervention
from members.models import LJPProposal
from members.models import Member
from members.models import MemberNoteList
from members.models import NewMemberOnList
from ninja import ModelSchema
from ninja import Router
from ninja import Schema

from .schemas import MemberRef

router = Router()


# --- schemas: participants (NewMemberOnList) ------------------------------


class ExcursionParticipantOut(ModelSchema):
    """A member-on-list row (participant / note-list entry) with its member.

    The member is named by :class:`MemberRef` only, like the admin inline's
    member select. ``may_view_member`` says whether the requesting user may
    open the member's own record, which seeing the list does not imply: see
    :func:`_with_viewer_context`. The member's personal data is filled in only
    when it is true, and null otherwise:

    * ``birth_date`` and ``age``, the member's age today;
    * ``age_at_excursion``, the age on the excursion's first day (also null for
      note-list entries and members without a birth date).
    """

    id: int
    member: MemberRef
    birth_date: date | None = None
    age: int | None = None
    age_at_excursion: int | None = None
    may_view_member: bool = False

    class Meta:
        model = NewMemberOnList
        fields = ["comments"]


class ExcursionParticipantCreate(Schema):
    """Add a member to a participant / note list (optionally with a comment)."""

    member_id: int
    comments: str = ""


class ExcursionParticipantUpdate(Schema):
    """Edit a participant row; only the free-text comment is editable."""

    comments: str | None = None


# --- schemas: LJP proposal + interventions --------------------------------


class LJPInterventionOut(ModelSchema):
    id: int
    ljp_proposal_id: int

    class Meta:
        model = Intervention
        fields = ["date_start", "duration", "activity"]


class LJPInterventionCreate(Schema):
    date_start: datetime
    duration: Decimal | None = None
    activity: str


LJPInterventionUpdate = patch_of(LJPInterventionCreate, "LJPInterventionUpdate")


class LJPProposalOut(ModelSchema):
    id: int
    excursion_id: int | None = None
    category_display: str
    goal_display: str
    not_bw_reason_display: str | None = None
    interventions: list[LJPInterventionOut] = []

    class Meta:
        model = LJPProposal
        fields = [
            "title",
            "category",
            "goal",
            "goal_strategy",
            "methods",
            "pedagogical_goals",
            "alpine_goals",
            "not_bw_reason",
        ]

    resolve_category_display = display("category")
    resolve_goal_display = display("goal")
    resolve_not_bw_reason_display = optional_text("get_not_bw_reason_display")
    resolve_interventions = attr("intervention_set")


class LJPProposalCreate(Schema):
    """Create payload for an excursion's LJP proposal.

    Unspecified ``category`` / ``goal`` fall back to the model defaults. The
    ``goal`` / ``category`` combination is validated exactly like the admin's
    ``LJPProposalForm.clean`` (see :func:`_validate_ljp_combination`).
    """

    title: str = ""
    category: int | None = None
    goal: int | None = None
    goal_strategy: str = ""
    methods: str = ""
    pedagogical_goals: str = ""
    alpine_goals: str = ""
    not_bw_reason: int | None = None


LJPProposalUpdate = patch_of(
    LJPProposalCreate,
    "LJPProposalUpdate",
    """Patch payload for an LJP proposal; only supplied fields are applied.""",
)


# --- permission helpers ---------------------------------------------------


def _authorize_participant_parent(request, parent, write):
    """Gate a participant row on its PARENT's view/change permission.

    ``Freizeit`` participants use the object-level ``*_obj_freizeit`` predicate;
    ``MemberNoteList`` entries use the global ``*_membernotelist`` permission
    (its admin is a plain ``ModelAdmin``). Any other parent type is a 404.
    """
    if isinstance(parent, Freizeit):
        authorize(
            request, "members.change_obj_freizeit" if write else "members.view_obj_freizeit", parent
        )
    elif isinstance(parent, MemberNoteList):
        authorize(
            request, "members.change_membernotelist" if write else "members.view_membernotelist"
        )
    else:
        raise Http404(_("Unknown participant list."))


_view_list = partial(_authorize_participant_parent, write=False)
_change_list = partial(_authorize_participant_parent, write=True)


def _with_viewer_context(request, parent, participants):
    """Attach the per-viewer fields of :class:`ExcursionParticipantOut`.

    Viewing an excursion only requires leading it, while a member's record is
    gated on the member ACL, so a youth leader may well list a participant from
    another group whose record they cannot open. The record is looked up the way
    the member detail route does (``Member.objects``, confirmed members only), so
    a link is offered exactly when it resolves, and the member's birth date and
    age are shown exactly when the record could be opened to read them. One
    query covers the whole list.
    """
    participants = list(participants)
    viewable = Member.objects.filter(pk__in={p.member_id for p in participants})
    if not request.user.has_perm("members.view_global_member"):
        member = getattr(request.user, "member", None)
        viewable = viewable.filter(member.member_acl_q("view")) if member else viewable.none()
    viewable_ids = set(viewable.values_list("pk", flat=True))
    start = timezone.localtime(parent.date) if isinstance(parent, Freizeit) else None
    for participant in participants:
        member = participant.member
        participant.may_view_member = participant.member_id in viewable_ids
        if not participant.may_view_member or not member.birth_date:
            continue
        participant.birth_date = member.birth_date
        participant.age = member.age()
        if start:
            participant.age_at_excursion = member.age_at(start)
    return participants


def _participant_rows(request, parent):
    """A parent's participant rows, with their members joined."""
    rows = parent.membersonlist.select_related("member")
    return _with_viewer_context(request, parent, rows)


def _authorize_ljp(request, proposal, write):
    """Gate an LJP proposal / intervention on its excursion's change permission.

    An LJP inline is editable iff its owning excursion is, so authorize
    ``members.change_obj_freizeit`` on the excursion. A proposal whose excursion
    was cleared (``SET_NULL``) falls back to the global excursion permission.
    """
    excursion = proposal.excursion
    if excursion is not None:
        authorize(
            request,
            "members.change_obj_freizeit" if write else "members.view_obj_freizeit",
            excursion,
        )
    else:
        authorize(
            request, "members.change_global_freizeit" if write else "members.view_global_freizeit"
        )


_view_ljp = partial(_authorize_ljp, write=False)
_change_ljp = partial(_authorize_ljp, write=True)


def _validate_ljp_combination(goal, category):
    """Replicate ``LJPProposalForm.clean``: goal/category must be compatible."""
    if goal is None or category is None:
        return
    if goal == LJPProposal.LJP_QUALIFICATION:
        if category != LJPProposal.LJP_STAFF_TRAINING:
            raise ValidationError(
                _(
                    "The learning goal 'Qualification' can only be combined with "
                    "the category 'Staff training'."
                )
            )
    elif category != LJPProposal.LJP_EDUCATIONAL:
        raise ValidationError(
            _(
                "The learning goals 'Participation', 'Personality development', and "
                "'Environment' can only be combined with the category 'Educational programme'."
            )
        )


# --- excursion participants ----------------------------------------------


@router.get("/excursions/{excursion_id}/participants", response=list[ExcursionParticipantOut])
def list_excursion_participants(request, excursion_id: int):
    """List an excursion's participants (gated on ``view_obj_freizeit``)."""
    excursion = get_authorized(request, Freizeit, excursion_id, _view_list)
    return _participant_rows(request, excursion)


@router.post("/excursions/{excursion_id}/participants", response={201: ExcursionParticipantOut})
def add_excursion_participant(request, excursion_id: int, payload: ExcursionParticipantCreate):
    """Add a member to an excursion (gated on ``change_obj_freizeit``)."""
    excursion = get_authorized(request, Freizeit, excursion_id, _change_list)
    participant = _create_participant(excursion, payload)
    return 201, _with_viewer_context(request, excursion, [participant])[0]


# --- note-list participants ----------------------------------------------


@router.get("/note-lists/{notelist_id}/participants", response=list[ExcursionParticipantOut])
def list_notelist_participants(request, notelist_id: int):
    """List a note list's members (gated on ``view_membernotelist``)."""
    notelist = get_authorized(request, MemberNoteList, notelist_id, _view_list)
    return _participant_rows(request, notelist)


@router.post("/note-lists/{notelist_id}/participants", response={201: ExcursionParticipantOut})
def add_notelist_participant(request, notelist_id: int, payload: ExcursionParticipantCreate):
    """Add a member to a note list (gated on ``change_membernotelist``)."""
    notelist = get_authorized(request, MemberNoteList, notelist_id, _change_list)
    participant = _create_participant(notelist, payload)
    return 201, _with_viewer_context(request, notelist, [participant])[0]


def _create_participant(parent, payload):
    """Create a ``NewMemberOnList`` row linking a member to ``parent``.

    Any confirmed member may be added, whoever the caller may list: the admin
    inline's member select offered every member (``Member.objects``) since
    ``FilteredMemberFieldMixin`` was dropped from it. Unconfirmed and unknown
    members are a 404.
    """
    member = get_object_or_404(Member, pk=payload.member_id)
    content_type = ContentType.objects.get_for_model(type(parent))
    participant = NewMemberOnList(
        member=member,
        content_type=content_type,
        object_id=parent.pk,
        comments=payload.comments or "",
    )
    participant.full_clean()
    participant.save()
    return participant


# --- participant row edit / delete (shared, parent-typed) -----------------


@router.patch("/participants/{participant_id}", response=ExcursionParticipantOut)
def update_participant(request, participant_id: int, payload: ExcursionParticipantUpdate):
    """Edit a participant row's comment, gated on the parent's change permission."""
    participant = get_object_or_404(NewMemberOnList, pk=participant_id)
    parent = participant.memberlist
    _authorize_participant_parent(request, parent, write=True)
    data = payload.dict(exclude_unset=True)
    if "comments" in data:
        participant.comments = data["comments"]
        partial_clean(participant, ["comments"])
        participant.save()
    return _with_viewer_context(request, parent, [participant])[0]


@router.delete("/participants/{participant_id}", response={204: None})
def delete_participant(request, participant_id: int):
    """Remove a participant row, gated on the parent's change permission."""
    participant = get_object_or_404(NewMemberOnList, pk=participant_id)
    _authorize_participant_parent(request, participant.memberlist, write=True)
    participant.delete()
    return 204, None


# --- LJP proposal ---------------------------------------------------------


@router.get("/excursions/{excursion_id}/ljp-proposal", response=LJPProposalOut)
def retrieve_ljp_proposal(request, excursion_id: int):
    """Retrieve an excursion's LJP proposal (gated on ``view_obj_freizeit``)."""
    excursion = get_authorized(request, Freizeit, excursion_id, "members.view_obj_freizeit")
    proposal = LJPProposal.objects.filter(excursion=excursion).first()
    if proposal is None:
        raise Http404(_("This excursion has no LJP proposal."))
    return proposal


@router.post("/excursions/{excursion_id}/ljp-proposal", response={201: LJPProposalOut})
def create_ljp_proposal(request, excursion_id: int, payload: LJPProposalCreate):
    """Create the LJP proposal for an excursion (gated on ``change_obj_freizeit``).

    ``excursion`` is a one-to-one relation, so ``full_clean`` yields 422 if a
    proposal already exists for this excursion.
    """
    excursion = get_authorized(request, Freizeit, excursion_id, "members.change_obj_freizeit")
    proposal = LJPProposal(excursion=excursion, **payload.dict(exclude_unset=True))
    _validate_ljp_combination(proposal.goal, proposal.category)
    proposal.full_clean()
    proposal.save()
    return 201, proposal


@router.patch("/ljp-proposals/{proposal_id}", response=LJPProposalOut)
def update_ljp_proposal(request, proposal_id: int, payload: LJPProposalUpdate):
    """Update an LJP proposal, gated on its excursion's change permission."""
    proposal = get_authorized(request, LJPProposal, proposal_id, _change_ljp)
    data = payload.dict(exclude_unset=True)
    _validate_ljp_combination(
        data.get("goal", proposal.goal), data.get("category", proposal.category)
    )
    return save_payload(proposal, data)


@router.delete("/ljp-proposals/{proposal_id}", response={204: None})
def delete_ljp_proposal(request, proposal_id: int):
    """Delete an LJP proposal, gated on its excursion's change permission."""
    get_authorized(request, LJPProposal, proposal_id, _change_ljp).delete()
    return 204, None


# --- LJP interventions ----------------------------------------------------


@router.get("/ljp-proposals/{proposal_id}/interventions", response=list[LJPInterventionOut])
def list_interventions(request, proposal_id: int):
    """List an LJP proposal's interventions (gated on ``view_obj_freizeit``)."""
    proposal = get_authorized(request, LJPProposal, proposal_id, _view_ljp)
    return proposal.intervention_set.all()


@router.post("/ljp-proposals/{proposal_id}/interventions", response={201: LJPInterventionOut})
def add_intervention(request, proposal_id: int, payload: LJPInterventionCreate):
    """Add an intervention to an LJP proposal (gated on ``change_obj_freizeit``)."""
    proposal = get_authorized(request, LJPProposal, proposal_id, _change_ljp)
    intervention = Intervention(ljp_proposal=proposal, **payload.dict())
    intervention.full_clean()
    intervention.save()
    return 201, intervention


@router.patch("/interventions/{intervention_id}", response=LJPInterventionOut)
def update_intervention(request, intervention_id: int, payload: LJPInterventionUpdate):
    """Update an intervention, gated on its proposal's excursion change permission."""
    intervention = get_object_or_404(Intervention, pk=intervention_id)
    _authorize_ljp(request, intervention.ljp_proposal, write=True)
    return save_payload(intervention, payload.dict(exclude_unset=True))


@router.delete("/interventions/{intervention_id}", response={204: None})
def delete_intervention(request, intervention_id: int):
    """Delete an intervention, gated on its proposal's excursion change permission."""
    intervention = get_object_or_404(Intervention, pk=intervention_id)
    _authorize_ljp(request, intervention.ljp_proposal, write=True)
    intervention.delete()
    return 204, None
