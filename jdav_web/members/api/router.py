"""Members API routes."""

import datetime

from contrib.api.perms import authorize
from contrib.api.perms import authorize_any
from contrib.api.perms import Forbidden
from contrib.api.perms import get_authorized
from contrib.api.perms import save_payload
from contrib.api.perms import set_scalar_fields
from contrib.api.validation import check_url_name
from contrib.permissions import scope_queryset
from django.conf import settings
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Prefetch
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from logindata.rights import member_change_refusal
from members import dav
from members.field_config import excluded_fields
from members.field_config import MODELS as FIELD_CONFIG_MODELS
from members.models import ActivityCategory
from members.models import annotate_activity_score
from members.models import Freizeit
from members.models import Group
from members.models import InvitationToGroup
from members.models import Klettertreff
from members.models import KlettertreffAttendee
from members.models import Member
from members.models import MemberNoteList
from members.models import MemberTraining
from members.models import MemberUnconfirmedProxy
from members.models import MemberWaitingList
from members.models import NewMemberOnList
from members.models import TrainingCategory
from members.models.group import YouthLeaderGroupProtected
from ninja import Query
from ninja import Router

from . import guards
from . import schemas
from .capabilities import capabilities
from .choices import activity_choice_options
from .choices import member_choice_options
from .inlines_excursion import _authorize_participant_parent
from .validation import check_iban
from .validation import check_youth_leaders
from .validation import confirmed_members

router = Router()


def _apply_member_update(request, member, payload, validate_iban=False):
    """Apply a ``MemberUpdate`` payload with the admin's per-field permissions.

    Shared by the member and the unconfirmed-registration change endpoints;
    the caller has already resolved and authorized the object. ``validate_iban``
    adds ``MemberAdminForm``'s IBAN check, which ``MemberUnconfirmedAdmin``
    (plain model form) never ran.
    """
    data = payload.dict(exclude_unset=True)
    if validate_iban and "iban" in data:
        check_iban(data["iban"])
    if "group_ids" in data:
        authorize(request, "members.may_change_member_group")
        guards.check_rights_groups(
            request, "group_ids", data["group_ids"], member.group.values_list("pk", flat=True)
        )
    if "user_id" in data:
        authorize(request, "members.may_set_auth_user")
    if any(field in data for field in schemas.MEMBER_ORGANIZATIONAL_FIELDS):
        authorize(request, "members.may_change_organizationals")
    changes = {key: data[key] for key in ("email", "alternative_email") if key in data}
    if data.get("user_id") is not None:
        # An unknown id is left to ``partial_clean`` below (422).
        user = User.objects.filter(pk=data["user_id"]).first()
        if user is not None:
            changes["user"] = user
    elif "user_id" in data:
        changes["user"] = None
    refusal = member_change_refusal(request.user, member, changes)
    if refusal:
        raise Forbidden(refusal)
    if "dav_badge_no" in data:
        data["dav_badge_no"] = dav.clean_number(
            data["dav_badge_no"],
            member.dav_badge_no,
            data.get("dav_other_section", member.dav_other_section),
        )
    return save_payload(member, data, fks=("user",), m2m={"group_ids": "group"})


# --- groups ---------------------------------------------------------------


def _groups():
    """Groups with the relations ``GroupOut`` resolves loaded in bulk."""
    return Group.objects.select_related("contact_email").prefetch_related(
        "leiters", "registrationpassword_set"
    )


@router.get("/groups", response=list[schemas.GroupOut])
def list_groups(request):
    """Groups the user may view, scoped like ``list_registrations``.

    Holders of ``members.view_group`` see every group. Everyone else sees the
    groups they lead (``member.leited_groups``): a Jugendleiter needs their own
    groups without holding the site-wide permission, since the dashboard's
    "Meine Gruppen" panel and the group pickers are built from this list. A
    plain 403 here surfaced as "Du leitest aktuell keine Gruppe." rather than as
    an error. Callers without a linked member see nothing.
    """
    return guards.visible_groups(request.user, _groups().order_by("name"))


GROUP_RELATIONS = {"fks": ("contact_email",), "m2m": {"leiter_ids": "leiters"}}


def _check_group_name(name):
    check_url_name(
        name,
        "name",
        _("The group name may only consist of letters, numerals, _, -, :, * and spaces."),
    )


@router.post("/groups", response={201: schemas.GroupOut})
def create_group(request, payload: schemas.GroupCreate):
    """Create a group (``members.add_group``; matches ``GroupAdmin``).

    As in ``GroupAdminForm``, the name must match ``STARTPAGE_URL_NAME_PATTERN``
    and the leaders must be youth leaders (422 otherwise).
    """
    guards.guard_create_group(request)
    data = payload.dict(exclude_unset=True)
    _check_group_name(data.get("name"))
    check_youth_leaders(data.get("leiter_ids", []), "leiters")
    return 201, save_payload(Group(), data, **GROUP_RELATIONS)


@router.get("/groups/{group_id}", response=schemas.GroupOut)
def retrieve_group(request, group_id: int):
    """Full group detail (plain Django ``members.view_group`` perm).

    ``GroupAdmin`` is a plain ``admin.ModelAdmin``, so it uses the default
    Django ``view_group`` permission checked globally.
    """
    guards.guard_view_group(request)
    return get_object_or_404(_groups(), pk=group_id)


@router.patch("/groups/{group_id}", response=schemas.GroupOut)
def update_group(request, group_id: int, payload: schemas.GroupUpdate):
    """Update the editable change-view fields of a group (``members.change_group``).

    Scalar fields are validated with ``full_clean`` (→ 422 on error). ``leiters``
    (M2M) and ``contact_email`` (FK) are applied by id. The name and newly added
    leaders are checked as on create.
    """
    guards.guard_change_group(request)
    group = get_object_or_404(Group, pk=group_id)
    data = payload.dict(exclude_unset=True)
    if "name" in data:
        _check_group_name(data["name"])
    if data.get("leiter_ids") is not None:
        check_youth_leaders(
            data["leiter_ids"], "leiters", group.leiters.values_list("pk", flat=True)
        )
    return save_payload(group, data, **GROUP_RELATIONS)


@router.delete("/groups/{group_id}", response={204: None, 409: schemas.ConflictOut})
def delete_group(request, group_id: int):
    """Delete a group (``members.delete_group``; matches ``GroupAdmin``).

    The youth leader group (``settings.YOUTH_LEADER_GROUP``) is refused with 409.
    """
    guards.guard_delete_group(request)
    group = get_object_or_404(Group, pk=group_id)
    try:
        group.delete()
    except YouthLeaderGroupProtected as exc:
        return 409, {"detail": str(exc.args[0])}
    return 204, None


# --- excursions -----------------------------------------------------------


@router.get("/excursions", response=list[schemas.ExcursionBrief])
def list_excursions(request, mine: bool = False, upcoming: bool = False):
    """Excursions the user may list (led groups / own leadership).

    Both filters only narrow that list (the start page uses them):

    * ``mine``: excursions the user is a youth leader (``jugendleiter``) of.
      Excursions of groups they lead don't count unless they lead the
      excursion too.
    * ``upcoming``: excursions that haven't ended before today, soonest first.
    """
    # Prefetch the relations the Brief resolves (groups + participants) so the
    # list doesn't fan out into per-row queries for the filter data.
    qs = (
        Freizeit.objects.all()
        .order_by("-date")
        .prefetch_related("groups", schemas.prefetch_excursion_leaders(), "membersonlist")
    )
    qs = scope_queryset(request.user, qs, model=Freizeit)
    if mine:
        member = getattr(request.user, "member", None)
        led = Freizeit.objects.filter(jugendleiter=member) if member else Freizeit.objects.none()
        qs = qs.filter(pk__in=led.values("pk"))
    if upcoming:
        # An excursion whose end was never set keeps the default (its creation
        # time), so its start counts as well.
        today = timezone.make_aware(
            datetime.datetime.combine(timezone.localdate(), datetime.time.min)
        )
        qs = qs.filter(Q(end__gte=today) | Q(date__gte=today)).order_by("date")
    return qs


EXCURSION_M2M = {
    "group_ids": "groups",
    "jugendleiter_ids": "jugendleiter",
    "activity_ids": "activity",
}


@router.post("/excursions", response={201: schemas.ExcursionOut})
def create_excursion(request, payload: schemas.ExcursionCreate):
    """Create an excursion (``members.add_global_freizeit``; matches ``FreizeitAdmin``).

    ``participant_ids`` may be any confirmed members, as the admin's
    participant inline offered every one, not only those the caller may list.
    ``jugendleiter_ids`` must be youth leaders, as in ``FreizeitAdminForm``.

    Approval fields are not settable here (they mirror the admin's
    permission-gated Approval fieldset, edited afterwards).
    """
    guards.guard_create_excursion(request)
    data = payload.dict(exclude_unset=True)
    participant_ids = data.pop("participant_ids", [])
    check_youth_leaders(data.get("jugendleiter_ids", []), "jugendleiter")
    # Checked before anything is saved, so a refused member creates nothing.
    participants = (
        confirmed_members(participant_ids, "participant_ids") if participant_ids else None
    )
    # One transaction: ``excursion.created`` is sent on commit, so its
    # recipients are filtered against the finished excursion, with its leaders,
    # groups and participants, and an error leaves no half of one.
    with transaction.atomic():
        excursion = save_payload(Freizeit(), data, m2m=EXCURSION_M2M)
        if participants is not None:
            excursion.add_members(participants)
    return 201, excursion


@router.get("/excursions/{excursion_id}", response=schemas.ExcursionOut)
def retrieve_excursion(request, excursion_id: int):
    """Full excursion detail with computed figures, authorized per object."""
    return get_authorized(
        request, schemas.excursion_detail(), excursion_id, "members.view_obj_freizeit"
    )


@router.patch("/excursions/{excursion_id}", response=schemas.ExcursionOut)
def update_excursion(request, excursion_id: int, payload: schemas.ExcursionUpdate):
    """Update the editable change-view fields of an excursion, authorized per object.

    The base fields are gated on ``members.change_obj_freizeit`` (leader / global).
    ``approved`` and ``approval_comments`` are additionally gated on
    ``members.manage_approval_excursion`` and ``members.view_approval_excursion``,
    as the admin made them read-only without the first and hid them without the
    second; supplying either without both raises 403.
    ``approved_extra_youth_leader_count`` shares their fieldset but, as in the
    admin, needs no permission beyond changing the excursion. Scalars are
    validated with ``full_clean``; newly added leaders must be youth leaders.
    """
    excursion = get_authorized(request, Freizeit, excursion_id, guards.guard_change_excursion)
    data = payload.dict(exclude_unset=True)
    if data.get("jugendleiter_ids") is not None:
        check_youth_leaders(
            data["jugendleiter_ids"],
            "jugendleiter",
            excursion.jugendleiter.values_list("pk", flat=True),
        )
    if any(field in data for field in schemas.EXCURSION_APPROVAL_FIELDS):
        authorize(request, "members.manage_approval_excursion")
        authorize(request, "members.view_approval_excursion")
    return save_payload(excursion, data, m2m=EXCURSION_M2M)


@router.delete("/excursions/{excursion_id}", response={204: None})
def delete_excursion(request, excursion_id: int):
    """Delete an excursion, authorized per object (``delete_obj_freizeit``)."""
    get_authorized(request, Freizeit, excursion_id, guards.guard_delete_excursion).delete()
    return 204, None


# --- members --------------------------------------------------------------


@router.get("/", response=list[schemas.MemberBrief])
def list_members(request):
    """Members the user may list, scoped by the shared permission filter.

    Returns the brief identity representation only; full detail is available
    via the retrieve endpoint, which is gated on ``view_obj_member``. The
    queryset is annotated with ``_activity_score`` so the brief can expose the
    admin's activity column value.
    """
    queryset = Member.objects.prefetch_related("group").order_by("lastname")
    queryset = annotate_activity_score(queryset)
    return scope_queryset(request.user, queryset, model=Member)


@router.post("/", response={201: schemas.MemberOut})
def create_member(request, payload: schemas.MemberCreate):
    """Create a member (``members.add_global_member``; matches ``MemberAdmin``).

    Collects the admin add form's required subset (name, gender, email, groups);
    the remaining fields default per the model and are edited afterwards.
    Non-empty ``group_ids`` also need ``members.may_change_member_group``: the
    admin's add form shows the groups read-only without it. A group whose
    access list grants rights needs ``members.change_permissiongroup`` as well
    (:func:`guards.check_rights_groups`, 422).
    """
    guards.guard_create_member(request)
    data = payload.dict(exclude_unset=True)
    if data.get("group_ids"):
        authorize(request, "members.may_change_member_group")
        guards.check_rights_groups(request, "group_ids", data["group_ids"])
    return 201, save_payload(Member(), data, m2m={"group_ids": "group"})


@router.get("/registrations", response=list[schemas.RegistrationBrief])
def list_registrations(request):
    """Unconfirmed registrations, scoped exactly like ``MemberUnconfirmedAdmin``.

    Holders of ``members.may_manage_all_registrations`` see every registration;
    otherwise the list is restricted to registrations in the caller's led
    groups (``member.leited_groups``), and callers without a linked member see
    nothing. This replaces the SPA's previous client-side ``confirmed === false``
    filter over ``GET /api/members/`` (which bypassed server-side scoping).
    """
    # The brief lists each registration's groups.
    queryset = MemberUnconfirmedProxy.objects.prefetch_related("group").order_by("lastname")
    if request.user.has_perm("members.may_manage_all_registrations"):
        return queryset
    member = getattr(request.user, "member", None)
    if member is None:
        return MemberUnconfirmedProxy.objects.none()
    return queryset.filter(group__in=member.leited_groups.all()).distinct()


@router.get("/registrations/{registration_id}", response=schemas.MemberOut)
def retrieve_registration(request, registration_id: int):
    """Full detail of an unconfirmed registration, authorized per object.

    Fetched via ``MemberUnconfirmedProxy`` (which the default ``Member.objects``
    manager excludes, since it filters ``confirmed=True``) so clicking an
    unconfirmed registration no longer 404s. Gated on the proxy's view rule
    (``view_obj_memberunconfirmedproxy`` = may_view | may_manage_all_registrations).
    """
    return get_authorized(
        request,
        MemberUnconfirmedProxy,
        registration_id,
        "members.view_obj_memberunconfirmedproxy",
    )


@router.patch("/registrations/{registration_id}", response=schemas.MemberOut)
def update_registration(request, registration_id: int, payload: schemas.MemberUpdate):
    """Update an unconfirmed registration (``MemberUnconfirmedAdmin``'s change form).

    Same field handling as :func:`update_member`, but resolved through
    ``MemberUnconfirmedProxy`` (the default manager filters ``confirmed=True``)
    and gated on the proxy's ``change_obj`` rule.
    """
    registration = get_authorized(
        request, MemberUnconfirmedProxy, registration_id, guards.guard_change_registration
    )
    return _apply_member_update(request, registration, payload)


@router.delete("/registrations/{registration_id}", response={204: None})
def delete_registration(request, registration_id: int):
    """Delete an unconfirmed registration, authorized per object.

    Like :func:`delete_member` this is a takeover check (see
    :func:`~members.api.guards.guard_delete_registration`).
    """
    get_authorized(
        request, MemberUnconfirmedProxy, registration_id, guards.guard_delete_registration
    ).delete()
    return 204, None


@router.get("/me", response=schemas.MeOut)
def retrieve_me(request):
    """The authenticated user's own identity (name + linked member, if any).

    Any authenticated user may read their own identity — no object permission is
    involved. Declared before the greedy single-segment ``/{member_id}`` route so
    it is matched first. ``member_id`` is null when the account has no linked
    ``Member`` (e.g. a pure administrator login).
    """
    user = request.user
    member = getattr(user, "member", None)
    return {
        "user_id": user.pk,
        "username": user.get_username(),
        "name": member.name if member is not None else user.get_username(),
        "member_id": member.pk if member is not None else None,
        "is_staff": bool(getattr(user, "is_staff", False)),
        "is_superuser": bool(getattr(user, "is_superuser", False)),
        # A superuser holds every permission, so sending the full list would be
        # ~300 strings the client would never consult — `is_superuser` already
        # short-circuits its checks.
        "permissions": [] if user.is_superuser else sorted(user.get_all_permissions()),
        "capabilities": capabilities(request),
        "hidden_fields": {key: excluded_fields(key) for key in FIELD_CONFIG_MODELS},
    }


# --- member search for the participant pickers ----------------------------

#: The most members one ``GET /members/refs`` search returns.
MEMBER_REF_LIMIT = 20
#: The most words of ``q`` one search filters on; the rest are ignored.
MEMBER_REF_MAX_WORDS = 5


@router.get("/refs", response=list[schemas.MemberRef])
def member_refs(
    request, q: str = "", excursion_id: int | None = None, notelist_id: int | None = None
):
    """Search every confirmed member by name, for the participant pickers.

    Declared before the greedy single-segment ``/{member_id}`` routes (see the
    note below), like :func:`retrieve_me`.

    The admin's participant inline offered every confirmed member, not only
    those the editor may list, so this searches them all. Each word of ``q``
    must occur in the first or last name. Only names are returned
    (:class:`MemberRef`), at most ``MEMBER_REF_LIMIT``.

    Gated like adding the member: ``excursion_id`` on changing that excursion
    (``change_obj_freizeit``), ``notelist_id`` on ``change_membernotelist``,
    and neither, for the form of a new excursion, on ``add_global_freizeit``.
    """
    if excursion_id is not None:
        parent = get_object_or_404(Freizeit, pk=excursion_id)
        _authorize_participant_parent(request, parent, write=True)
    elif notelist_id is not None:
        parent = get_object_or_404(MemberNoteList, pk=notelist_id)
        _authorize_participant_parent(request, parent, write=True)
    else:
        guards.guard_create_excursion(request)
    members = Member.objects.all()
    for word in q.split()[:MEMBER_REF_MAX_WORDS]:
        word = word[:100]
        members = members.filter(Q(prename__icontains=word) | Q(lastname__icontains=word))
    return members.order_by("prename", "lastname", "pk")[:MEMBER_REF_LIMIT]


# NOTE: the single-segment ``/{member_id}`` GET/PATCH routes are declared at the
# END of this module. django-ninja resolves ``{member_id}`` with a string
# converter (validating the ``int`` via pydantic), so it greedily captures any
# single path segment — declaring it here would shadow the static single-segment
# routes below (``/trainings``, ``/waiters``, ``/klettertreff``, ``/note-lists``)
# and make them return 422. Static routes must be registered first.


# --- trainings ------------------------------------------------------------


@router.get("/trainings", response=list[schemas.TrainingBrief])
def list_trainings(request, member: int | None = None):
    """Trainings the user may list, scoped by the shared permission filter.

    ``?member=<id>`` narrows the list to one member's trainings (the member
    detail page), on top of — never instead of — the permission scope.
    """
    queryset = (
        MemberTraining.objects.select_related("member", "category")
        .prefetch_related("activity")
        .order_by("-date")
    )
    if member is not None:
        queryset = queryset.filter(member_id=member)
    user = request.user
    rows = list(scope_queryset(user, queryset, model=MemberTraining))
    # A training may be listed without its certificate being served to the
    # caller (``jdav_web.views.OWNED_MEDIA``: the training's or the member's
    # ``view_obj``), so the link is left out. Decided in one query, from the
    # same grants those rules check.
    if not any(
        user.has_perm(p)
        for p in ("members.view_global_membertraining", "members.view_global_member")
    ):
        member = getattr(user, "member", None)
        viewable = set()
        if member is not None:
            viewable = set(
                Member._base_manager.filter(member.member_acl_q("view")).values_list(
                    "pk", flat=True
                )
            )
        manages_registrations = user.has_perm("members.may_manage_all_registrations")
        for training in rows:
            training.hide_certificate = training.member_id not in viewable and not (
                manages_registrations and not training.member.confirmed
            )
    return rows


# The success status of a training. The admin's ``TrainingOnMemberInline`` made
# these read-only without ``members.manage_success_trainings``
# (``field_change_permissions``), so a member cannot mark their own training as
# attended or passed through the object permission alone. The standalone
# training admin has no field restrictions, so the global add/change
# permission also grants them, as for the stock training group.
TRAINING_SUCCESS_FIELDS = ("participated", "passed")
TRAINING_RELATIONS = {"fks": ("member", "category"), "m2m": {"activity_ids": "activity"}}


def _authorize_training_success(request, data, global_perm):
    if any(field in data for field in TRAINING_SUCCESS_FIELDS):
        authorize_any(request, "members.manage_success_trainings", global_perm)


@router.post("/trainings", response={201: schemas.TrainingOut})
def create_training(request, payload: schemas.MemberTrainingCreate):
    """Create a training record (``members.add_global_membertraining``).

    That permission also covers ``participated``/``passed``, as in the
    standalone training admin.
    """
    guards.guard_create_training(request)
    data = payload.dict(exclude_unset=True)
    _authorize_training_success(request, data, "members.add_global_membertraining")
    return 201, save_payload(MemberTraining(), data, **TRAINING_RELATIONS)


@router.get("/trainings/{training_id}", response=schemas.TrainingOut)
def retrieve_training(request, training_id: int):
    """Full training detail, authorized per object.

    ``MemberTraining``'s rules_permissions are evaluated against the owning
    ``Member`` (the model is used as an admin inline, so the parent member — not
    the training — is passed to the predicate), so authorize against
    ``training.member``.
    """
    training = get_authorized(request, MemberTraining, training_id, guards.guard_view_training)
    return training


@router.patch("/trainings/{training_id}", response=schemas.TrainingOut)
def update_training(request, training_id: int, payload: schemas.MemberTrainingUpdate):
    """Update the editable subset of a training, authorized per owning member.

    Like :func:`retrieve_training`, ``MemberTraining``'s rules_permissions are
    evaluated against the owning ``Member``, so authorize ``change`` against
    ``training.member`` — and, when ``member_id`` moves the training to someone
    else, against that member too. ``participated``/``passed`` additionally need
    ``members.manage_success_trainings`` or ``members.change_global_membertraining``
    (the standalone training admin has no field restrictions).
    """
    training = get_authorized(request, MemberTraining, training_id, guards.guard_change_training)
    data = payload.dict(exclude_unset=True)
    _authorize_training_success(request, data, "members.change_global_membertraining")
    if data.get("member_id") not in (None, training.member_id):
        # An unknown id is left to ``partial_clean`` below (422).
        target = Member.all_objects.filter(pk=data["member_id"]).first()
        if target is not None:
            authorize(request, "members.change_obj_membertraining", target)
    return save_payload(training, data, **TRAINING_RELATIONS)


@router.delete("/trainings/{training_id}", response={204: None})
def delete_training(request, training_id: int):
    """Delete a training, authorized against its owning member.

    Like retrieve/update, ``MemberTraining``'s rules_permissions are evaluated
    against the parent ``Member`` (the model is used as an admin inline).
    """
    get_authorized(request, MemberTraining, training_id, guards.guard_delete_training).delete()
    return 204, None


# --- klettertreff ---------------------------------------------------------


KLETTERTREFF_RELATIONS = {"fks": ("group",), "m2m": {"jugendleiter_ids": "jugendleiter"}}


def _klettertreff_detail():
    """Klettertreffs with what :class:`KlettertreffOut` reads, loaded in bulk.

    The youth leaders and attendees are loaded in one query each, so the query
    count does not grow with the number of people.
    """
    return Klettertreff.objects.select_related("group").prefetch_related(
        schemas.prefetch_klettertreff_leaders(),
        Prefetch("klettertreffattendee_set", queryset=schemas.klettertreff_attendees()),
    )


@router.get("/klettertreff", response=list[schemas.KlettertreffBrief])
def list_klettertreff(request):
    """Klettertreff events the user may view.

    ``KlettertreffAdmin`` is a plain ``admin.ModelAdmin``, so it uses the
    default Django ``view_klettertreff`` permission checked globally.
    """
    guards.guard_view_klettertreff(request)
    return (
        Klettertreff.objects.select_related("group")
        .prefetch_related(schemas.prefetch_klettertreff_leaders())
        .order_by("-date")
    )


@router.post("/klettertreff", response={201: schemas.KlettertreffOut})
def create_klettertreff(request, payload: schemas.KlettertreffCreate):
    """Create a Klettertreff event (``members.add_klettertreff``).

    The leaders must be youth leaders, as in ``KlettertreffAdminForm``. The
    group must be one the caller may pick (:func:`guards.check_group_choices`,
    422 otherwise): every group with ``members.view_group``, else a led one.
    """
    guards.guard_create_klettertreff(request)
    data = payload.dict(exclude_unset=True)
    guards.check_group_choices(request, "group_id", [data["group_id"]])
    check_youth_leaders(data.get("jugendleiter_ids", []), "jugendleiter")
    return 201, save_payload(Klettertreff(), data, **KLETTERTREFF_RELATIONS)


@router.get("/klettertreff/overview", response=schemas.KlettertreffOverviewOut)
def klettertreff_overview(request, ids: list[int] = Query(...), group_id: int | None = None):
    """Who led and who attended the selected Klettertreffs (``KlettertreffAdmin.overview``).

    The admin action (``admin/klettertreff_overview.html``) needs only the
    list's ``members.view_klettertreff``. Its rows are every youth leader and
    the members of the group the list was filtered by (``group_id``), or every
    member without a filter, each marked on the dates they led or attended.
    People are named only (:class:`MemberRef`). Unknown ids are skipped.
    """
    guards.guard_view_klettertreff(request)
    klettertreffs = list(
        Klettertreff.objects.filter(pk__in=ids)
        .select_related("group")
        .prefetch_related(schemas.prefetch_klettertreff_leaders())
        .order_by("date", "pk")
    )
    led = {}
    for klettertreff in klettertreffs:
        for leader in klettertreff.jugendleiter.all():
            led.setdefault(leader.pk, set()).add(klettertreff.pk)
    attended = {}
    for member_id, klettertreff_id in KlettertreffAttendee.objects.filter(
        klettertreff__in=klettertreffs
    ).values_list("member_id", "klettertreff_id"):
        attended.setdefault(member_id, set()).add(klettertreff_id)

    def rows(people, marks):
        return [
            {
                "member": person,
                "klettertreff_ids": [
                    k.pk for k in klettertreffs if k.pk in marks.get(person.pk, ())
                ],
            }
            for person in people.only("pk", "prename", "lastname").order_by("lastname", "prename")
        ]

    members = Member.objects.all()
    if group_id is not None:
        members = members.filter(group=group_id)
    youth_leaders = Member.objects.filter(group__name=settings.YOUTH_LEADER_GROUP).distinct()
    return {
        "klettertreffs": klettertreffs,
        "youth_leaders": rows(youth_leaders, led),
        "members": rows(members, attended),
    }


@router.get("/klettertreff/{klettertreff_id}", response=schemas.KlettertreffOut)
def retrieve_klettertreff(request, klettertreff_id: int):
    """Full Klettertreff detail (plain Django ``members.view_klettertreff`` perm)."""
    guards.guard_view_klettertreff(request)
    return get_object_or_404(_klettertreff_detail(), pk=klettertreff_id)


@router.patch("/klettertreff/{klettertreff_id}", response=schemas.KlettertreffOut)
def update_klettertreff(request, klettertreff_id: int, payload: schemas.KlettertreffUpdate):
    """Update the editable Klettertreff fields (plain ``members.change_klettertreff``).

    ``group`` (FK) and ``jugendleiter`` (M2M) are applied by id; scalars are
    validated with ``full_clean`` (→ 422 on error); newly added leaders must be
    youth leaders. Moving it to another group needs a group the caller may
    pick, as on create; its current group stays valid.
    """
    guards.guard_change_klettertreff(request)
    klettertreff = get_object_or_404(Klettertreff, pk=klettertreff_id)
    data = payload.dict(exclude_unset=True)
    if data.get("group_id") is not None:
        guards.check_group_choices(request, "group_id", [data["group_id"]], [klettertreff.group_id])
    if data.get("jugendleiter_ids") is not None:
        check_youth_leaders(
            data["jugendleiter_ids"],
            "jugendleiter",
            klettertreff.jugendleiter.values_list("pk", flat=True),
        )
    save_payload(klettertreff, data, **KLETTERTREFF_RELATIONS)
    return _klettertreff_detail().get(pk=klettertreff.pk)


@router.delete("/klettertreff/{klettertreff_id}", response={204: None})
def delete_klettertreff(request, klettertreff_id: int):
    """Delete a Klettertreff (``members.delete_klettertreff``)."""
    guards.guard_delete_klettertreff(request)
    get_object_or_404(Klettertreff, pk=klettertreff_id).delete()
    return 204, None


# --- note lists -----------------------------------------------------------


@router.get("/note-lists", response=list[schemas.MemberNoteListBrief])
def list_note_lists(request):
    """Member note lists the user may view.

    ``MemberNoteListAdmin`` is a plain ``admin.ModelAdmin``, so it uses the
    default Django ``view_membernotelist`` permission checked globally.
    """
    guards.guard_view_note_lists(request)
    return MemberNoteList.objects.all().order_by("-date")


@router.post("/note-lists", response={201: schemas.MemberNoteListOut})
def create_note_list(request, payload: schemas.MemberNoteListCreate):
    """Create a member note list (``members.add_membernotelist``)."""
    guards.guard_create_note_list(request)
    return 201, save_payload(MemberNoteList(), payload.dict(exclude_unset=True))


@router.get("/note-lists/{notelist_id}", response=schemas.MemberNoteListOut)
def retrieve_note_list(request, notelist_id: int):
    """Full member note-list detail (plain ``members.view_membernotelist`` perm)."""
    guards.guard_view_note_lists(request)
    return get_object_or_404(_note_list_detail(), pk=notelist_id)


def _note_list_detail():
    """Note lists with the members ``MemberNoteListOut`` names, in one query."""
    return MemberNoteList.objects.prefetch_related(
        Prefetch("membersonlist", queryset=NewMemberOnList.objects.select_related("member"))
    )


@router.patch("/note-lists/{notelist_id}", response=schemas.MemberNoteListOut)
def update_note_list(request, notelist_id: int, payload: schemas.MemberNoteListUpdate):
    """Update a member note list's title/date (plain ``members.change_membernotelist``)."""
    guards.guard_change_note_list(request)
    notelist = get_object_or_404(_note_list_detail(), pk=notelist_id)
    return save_payload(notelist, payload.dict(exclude_unset=True))


@router.delete("/note-lists/{notelist_id}", response={204: None})
def delete_note_list(request, notelist_id: int):
    """Delete a note list (``members.delete_membernotelist``)."""
    guards.guard_delete_note_list(request)
    get_object_or_404(MemberNoteList, pk=notelist_id).delete()
    return 204, None


# --- waiting list ---------------------------------------------------------


@router.get("/waiters", response=list[schemas.WaiterBrief])
def list_waiters(request):
    """Waiting-list applicants the user may list (leader of a relevant invitation)."""
    return scope_queryset(
        request.user,
        schemas.waiters().order_by("application_date"),
        model=MemberWaitingList,
    )


@router.get("/waiters/{waiter_id}", response=schemas.WaiterOut)
def retrieve_waiter(request, waiter_id: int):
    """Full waiting-list applicant detail, authorized per object."""
    return get_authorized(
        request, schemas.waiters(), waiter_id, "members.view_obj_memberwaitinglist"
    )


@router.patch("/waiters/{waiter_id}", response=schemas.WaiterOut)
def update_waiter(request, waiter_id: int, payload: schemas.WaiterUpdate):
    """Update the editable fields of a waiting-list applicant, authorized per object.

    ``MemberWaitingList``'s ``change_obj`` resolves to the global
    ``members.change_global_memberwaitinglist`` permission. Fields are validated
    with ``full_clean`` (→ 422 on error).
    """
    waiter = get_authorized(request, MemberWaitingList, waiter_id, guards.guard_change_waiter)
    return save_payload(waiter, payload.dict(exclude_unset=True))


@router.patch("/waiters/{waiter_id}/invitations/{invitation_id}", response=schemas.InvitationBrief)
def update_waiter_invitation(
    request, waiter_id: int, invitation_id: int, payload: schemas.InvitationUpdate
):
    """Update the note of a waiter's group invitation, e.g. why it was declined (taxis #684).

    ``InvitationToGroup``'s ``change_obj`` resolves to the global
    ``members.change_global_memberwaitinglist`` permission, like the waiter's.
    """
    invitation = get_authorized(
        request,
        InvitationToGroup.objects.select_related("group").filter(waiter_id=waiter_id),
        invitation_id,
        guards.guard_change_invitation,
    )
    return save_payload(invitation, payload.dict(exclude_unset=True))


@router.post("/waiters/{waiter_id}/invite", response=schemas.WaiterOut)
def invite_waiter_to_group(request, waiter_id: int, payload: schemas.WaiterInviteIn):
    """Invite a waiting-list applicant to a group.

    Mirrors ``MemberWaitingListAdmin.invite_view`` (the "Invite to group" extra
    button): gated on the global ``members.change_global_memberwaitinglist``
    permission, and delegates
    to the authoritative ``MemberWaitingList.invite_to_group`` model method
    (which creates the ``InvitationToGroup`` and sends the invitation mail using
    the group's default text template).

    Like the admin's two-step form, an optional ``text`` overrides the group's
    default invitation template (``group.get_invitation_text_template()``, which
    is what the SPA prefills the editable text with); when omitted, the model
    falls back to that default.

    A group without a contact email is refused with a 422 on
    ``confirm_without_contact_email`` (the SPA shows the same text, from
    ``GroupOut.missing_contact_email_warning``, as a warning to acknowledge);
    with the flag set the invitation goes out without CC.

    The registration that follows puts the applicant into the group, so a
    group whose access list grants rights needs what adding a member to it
    needs (:func:`guards.check_rights_groups`, 422).
    """
    guards.guard_invite_waiter(request)
    waiter = get_object_or_404(MemberWaitingList, pk=waiter_id)
    group = get_object_or_404(Group, pk=payload.group_id)
    guards.check_rights_groups(request, "group_id", [group.pk])
    warning = group.missing_contact_email_warning()
    if warning and not payload.confirm_without_contact_email:
        raise ValidationError({"confirm_without_contact_email": warning})
    creator = request.user.member if hasattr(request.user, "member") else None
    waiter.invite_to_group(group, text_template=payload.text or None, creator=creator)
    return waiter


@router.post("/waiters/{waiter_id}/promote", response={201: schemas.MemberOut})
def promote_waiter(request, waiter_id: int, payload: schemas.WaiterPromoteIn):
    """Turn a waiting-list applicant directly into an unconfirmed registration.

    The counterpart of :func:`demote_to_waiter` (#265): the applicant skips the
    invitation and the registration form, and no mail is sent. The registration
    carries the waiter's data (see ``Member.create_from_waiter``) and lacks what
    the waiting list does not collect, such as the address and the signed
    registration form; it is completed and confirmed through the registration
    endpoints. The waiter is removed, so this needs both inviting and deleting
    the entry (:func:`~members.api.guards.guard_promote_waiter`), and a group
    whose access list grants rights needs what adding a member to it needs
    (:func:`guards.check_rights_groups`, 422).
    """
    waiter = get_authorized(request, MemberWaitingList, waiter_id, guards.guard_promote_waiter)
    group = get_object_or_404(Group, pk=payload.group_id)
    guards.check_rights_groups(request, "group_id", [group.pk])
    with transaction.atomic():
        member = Member.create_from_waiter(waiter, group)
    return 201, MemberUnconfirmedProxy.objects.get(pk=member.pk)


@router.post("/waiters/{waiter_id}/request-wait-confirmation", response=schemas.WaiterOut)
def request_wait_confirmation(request, waiter_id: int):
    """Ask an applicant to confirm they still want to wait.

    Mirrors ``MemberWaitingListAdmin.ask_for_wait_confirmation``: generates a
    fresh confirmation key and sends the reminder mail (which also carries the
    "leave the waiting list" link).
    """
    guards.guard_invite_waiter(request)
    waiter = get_object_or_404(MemberWaitingList, pk=waiter_id)
    waiter.generate_wait_confirmation_key()
    waiter.ask_for_wait_confirmation()
    waiter.refresh_from_db()
    return waiter


@router.post("/waiters/{waiter_id}/request-mail-confirmation", response=schemas.WaiterOut)
def request_waiter_mail_confirmation(request, waiter_id: int, rerequest: bool = True):
    """Ask an applicant to confirm their e-mail address.

    Mirrors ``MemberWaitingListAdmin.request_mail_confirmation`` (``rerequest``
    true) and ``request_required_mail_confirmation`` (``rerequest`` false, which
    only mails addresses that are still unconfirmed).
    """
    guards.guard_invite_waiter(request)
    waiter = get_object_or_404(MemberWaitingList, pk=waiter_id)
    waiter.request_mail_confirmation(rerequest=rerequest)
    waiter.refresh_from_db()
    return waiter


@router.delete("/waiters/{waiter_id}", response={204: None})
def delete_waiter(request, waiter_id: int):
    """Remove an applicant from the waiting list, authorized per object."""
    get_authorized(request, MemberWaitingList, waiter_id, guards.guard_delete_waiter).delete()
    return 204, None


# --- member workflow actions ---------------------------------------------
#
# These mirror the custom admin actions (removed in 3.0). Each reuses the
# authoritative model method and the same object-level permission the admin
# enforces, so the API cannot bypass any workflow guard. Actions on *confirmed*
# members are gated on ``change_obj_member``; actions that manage *unconfirmed*
# registrations are gated on ``change_obj_memberunconfirmedproxy`` (the proxy
# permission the admin's registration views use, which additionally admits
# holders of ``may_manage_all_registrations``).


@router.post("/{member_id}/request-echo", response=schemas.MemberOut)
def request_echo(request, member_id: int):
    """Send an echo (address-confirmation) request to the member.

    Mirrors ``MemberAdmin.request_echo``: the member must have a birth date
    (mandatory for the echo mail). The newsletter opt-out does not apply: the
    echo is an operational mail, like an invite or a password reset.
    """
    member = get_authorized(request, Member, member_id, guards.guard_change_member)
    if not member.birth_date:
        raise ValidationError(
            _("Member has no birth date set, which is mandatory for echo requests.")
        )
    member.request_echo()
    return member


@router.post("/{member_id}/invite-as-user", response={204: None})
def invite_as_user(request, member_id: int):
    """Invite the member to create Kompass login data.

    Gated on the global ``may_invite_as_user`` permission (the admin action's
    ``allowed_permissions``) and on viewing the member, as the admin only offers
    the action on members the caller can open. Fails if the member has no
    internal email address or already has a linked account. Answers 204: the
    caller refetches the member through the detail route.
    """
    authorize(request, "members.may_invite_as_user")
    member = get_authorized(request, Member, member_id, guards.guard_invite_as_user)
    if not member.invite_as_user(request.user):
        raise ValidationError(_("Member has no internal email address or is already registered."))
    return 204, None


@router.post("/{member_id}/request-password-reset", response={204: None})
def request_password_reset(request, member_id: int):
    """Send a password-reset mail to a member who already has login data.

    Authorized like :func:`invite_as_user`; answers 204.
    """
    authorize(request, "members.may_invite_as_user")
    member = get_authorized(request, Member, member_id, guards.guard_request_password_reset)
    if not member.request_password_reset(request.user):
        raise ValidationError(_("Member has no linked account or no internal email address."))
    return 204, None


@router.post("/{member_id}/unconfirm", response=schemas.MemberOut)
def unconfirm(request, member_id: int):
    """Revoke a member's confirmed status."""
    member = get_authorized(request, Member, member_id, guards.guard_change_member)
    member.unconfirm()
    return member


@router.post("/{member_id}/dav-confirmation", response=schemas.MemberOut)
def confirm_dav_membership(request, member_id: int):
    """Confirm that the member's DAV membership number is one of the section's.

    What the office's link does (``members.dav``), for the holders of
    ``members.confirm_dav_membership``, and never on one's own membership (the
    four-eyes rule, see :func:`guards.guard_confirm_dav_membership`).
    Confirming a confirmed number changes nothing.
    """
    member = get_authorized(request, Member, member_id, guards.guard_confirm_dav_membership)
    if not member.dav_badge_no:
        raise ValidationError(_("The member has no DAV membership number."))
    dav.confirm(member)
    return member


@router.delete("/{member_id}/dav-confirmation", response=schemas.MemberOut)
def unconfirm_dav_membership(request, member_id: int):
    """Take the confirmation of the member's DAV membership number back.

    Authorized like :func:`confirm_dav_membership`. The office is not asked
    again; changing the number does that, and takes the confirmation back too.
    """
    member = get_authorized(request, Member, member_id, guards.guard_confirm_dav_membership)
    dav.unconfirm(member)
    return member


@router.post("/{member_id}/confirm", response=schemas.MemberOut)
def confirm(request, member_id: int):
    """Confirm an unconfirmed registration.

    Fails while any of the member's email addresses is still unconfirmed, just
    like ``MemberUnconfirmedAdmin.confirm``.
    """
    member = get_authorized(
        request, MemberUnconfirmedProxy, member_id, guards.guard_change_registration
    )
    if not member.confirm():
        raise ValidationError(_("Member has unconfirmed email addresses."))
    return member


@router.post("/{member_id}/force-confirm", response=schemas.MemberOut)
def force_confirm(request, member_id: int, payload: schemas.ForceConfirmIn):
    """Confirm a registration whose alternative email cannot be confirmed.

    Marks the alternative email as confirmed and confirms the registration; the
    primary email must still be confirmed. Authorized exactly like
    :func:`confirm` (no account guard either: confirming changes no address and
    no login), and only with ``acknowledge: true`` in the payload. Offered only
    while the alternative email is set and unconfirmed; otherwise the plain
    confirmation applies.
    """
    member = get_authorized(
        request, MemberUnconfirmedProxy, member_id, guards.guard_change_registration
    )
    if not payload.acknowledge:
        raise ValidationError(
            {
                "acknowledge": _(
                    "Please confirm that you want to override the missing confirmation "
                    "of the alternative email address."
                )
            }
        )
    if not member.alternative_email or member.confirmed_alternative_mail:
        raise ValidationError(_("Member has no unconfirmed alternative email address."))
    if not member.force_confirm():
        raise ValidationError(_("Member has an unconfirmed primary email address."))
    return member


@router.post("/{member_id}/request-mail-confirmation", response=schemas.MemberOut)
def request_mail_confirmation(request, member_id: int, rerequest: bool = True):
    """Ask an unconfirmed registration to confirm its email address(es).

    With ``rerequest=false`` only addresses that were never asked are contacted
    (the admin's "re-request missing confirmations" variant).
    """
    member = get_authorized(
        request, MemberUnconfirmedProxy, member_id, guards.guard_change_registration
    )
    member.request_mail_confirmation(rerequest=rerequest)
    return member


@router.post("/{member_id}/request-registration-form", response=schemas.MemberOut)
def request_registration_form(request, member_id: int):
    """Ask a member to (re-)upload their signed registration form.

    Mirrors ``MemberUnconfirmedAdmin.request_registration_form_view``: generates
    the upload key and mails the person the link to the upload page. Works on
    an unconfirmed registration, authorized like the admin's button, and on a
    confirmed member, authorized like any change to that member.
    """
    confirmed = Member.all_objects.filter(pk=member_id, confirmed=True).exists()
    if confirmed:
        member = get_authorized(request, Member, member_id, guards.guard_change_member)
    else:
        member = get_authorized(
            request, MemberUnconfirmedProxy, member_id, guards.guard_change_registration
        )
    member.request_registration_form()
    member.refresh_from_db()
    return member


@router.post("/{member_id}/demote-to-waiter", response={204: None})
def demote_to_waiter(request, member_id: int):
    """Demote an unconfirmed registration back to a waiting-list applicant.

    The member record is replaced by a ``MemberWaitingList`` entry carrying over
    its data, so there is no member resource left to return. Since that deletes
    the record, it is refused under the same takeover check as
    :func:`delete_registration`.
    """
    member = get_authorized(
        request, MemberUnconfirmedProxy, member_id, guards.guard_demote_to_waiter
    )
    member.demote_to_waiter()
    return 204, None


# --- selector categories (ActivityCategory / TrainingCategory) ------------
#
# Simple CRUD so the SPA can populate the FK/M2M selects used by trainings
# (category / activity) and excursions (activity). Both admins are plain
# ``admin.ModelAdmin`` → default Django model permissions apply. These static
# single-segment list routes are declared BEFORE the ``/{member_id}`` route
# (which greedily captures any single segment) so they are not shadowed.


@router.get("/activity-categories", response=list[schemas.ActivityCategoryOut])
def list_activity_categories(request):
    """Activity categories (``members.view_activitycategory``)."""
    guards.guard_view_activity_categories(request)
    return ActivityCategory.objects.all().order_by("name")


@router.post("/activity-categories", response={201: schemas.ActivityCategoryOut})
def create_activity_category(request, payload: schemas.ActivityCategoryUpdate):
    """Create an activity category (``members.add_activitycategory``)."""
    authorize(request, "members.add_activitycategory")
    category = ActivityCategory(**payload.dict(exclude_unset=True))
    category.full_clean()
    category.save()
    return 201, category


@router.get("/activity-categories/{category_id}", response=schemas.ActivityCategoryOut)
def retrieve_activity_category(request, category_id: int):
    """Activity category detail (``members.view_activitycategory``)."""
    guards.guard_view_activity_categories(request)
    return get_object_or_404(ActivityCategory, pk=category_id)


@router.patch("/activity-categories/{category_id}", response=schemas.ActivityCategoryOut)
def update_activity_category(request, category_id: int, payload: schemas.ActivityCategoryUpdate):
    """Update an activity category (``members.change_activitycategory``)."""
    authorize(request, "members.change_activitycategory")
    category = get_object_or_404(ActivityCategory, pk=category_id)
    data = payload.dict(exclude_unset=True)
    set_scalar_fields(category, data, list(data.keys()))
    category.full_clean()
    category.save()
    return category


@router.delete("/activity-categories/{category_id}", response={204: None})
def delete_activity_category(request, category_id: int):
    """Delete an activity category (``members.delete_activitycategory``)."""
    authorize(request, "members.delete_activitycategory")
    get_object_or_404(ActivityCategory, pk=category_id).delete()
    return 204, None


@router.get("/training-categories", response=list[schemas.TrainingCategoryOut])
def list_training_categories(request):
    """Training categories (``members.view_trainingcategory``)."""
    guards.guard_view_training_categories(request)
    return TrainingCategory.objects.all().order_by("name")


@router.post("/training-categories", response={201: schemas.TrainingCategoryOut})
def create_training_category(request, payload: schemas.TrainingCategoryUpdate):
    """Create a training category (``members.add_trainingcategory``)."""
    authorize(request, "members.add_trainingcategory")
    category = TrainingCategory(**payload.dict(exclude_unset=True))
    category.full_clean()
    category.save()
    return 201, category


@router.get("/training-categories/{category_id}", response=schemas.TrainingCategoryOut)
def retrieve_training_category(request, category_id: int):
    """Training category detail (``members.view_trainingcategory``)."""
    guards.guard_view_training_categories(request)
    return get_object_or_404(TrainingCategory, pk=category_id)


@router.patch("/training-categories/{category_id}", response=schemas.TrainingCategoryOut)
def update_training_category(request, category_id: int, payload: schemas.TrainingCategoryUpdate):
    """Update a training category (``members.change_trainingcategory``)."""
    authorize(request, "members.change_trainingcategory")
    category = get_object_or_404(TrainingCategory, pk=category_id)
    data = payload.dict(exclude_unset=True)
    set_scalar_fields(category, data, list(data.keys()))
    category.full_clean()
    category.save()
    return category


@router.delete("/training-categories/{category_id}", response={204: None})
def delete_training_category(request, category_id: int):
    """Delete a training category (``members.delete_trainingcategory``)."""
    authorize(request, "members.delete_trainingcategory")
    get_object_or_404(TrainingCategory, pk=category_id).delete()
    return 204, None


# --- choice enums ---------------------------------------------------------


@router.get("/enums", response=dict[str, list[schemas.EnumChoice]])
def member_enums(request):
    """The choice fields of the ``Member`` model as ``{field: [{value, label, default}]}``.

    Lets the SPA render labelled ``<select>``s for member choice fields (e.g.
    ``gender``). Any authenticated user may read this static metadata.
    """
    return member_choice_options()


@router.get("/activities/enums", response=dict[str, list[schemas.EnumChoice]])
def activity_enums(request):
    """Choice fields of Group/Freizeit/ActivityCategory/LJPProposal.

    Lets the SPA render labelled ``<select>``s (weekday, difficulty, tour
    type/approach, LJP category/goal/reason) without mirroring
    ``members.models`` in TypeScript. Any authenticated user may read this
    static metadata, like ``/enums`` above.
    """
    return activity_choice_options()


# --- login accounts (options for the member's "Nutzer" field) -------------


@router.get("/auth-users", response=list[schemas.AuthUserBrief])
def list_auth_users(request):
    """Login accounts offered by the member change view's ``Nutzer`` picker.

    Gated on ``members.may_set_auth_user`` — the same permission
    :func:`update_member` enforces for ``user_id`` — rather than on
    ``logindata.view_logindatum``, which it does not imply: in the admin the select is
    rendered for exactly the users who may change the field.

    That permission covers *writing* the link and nothing else, so no member is
    named here — an account already spoken for is reported as ``taken``, no more.
    Naming its member would disclose an identity that ``Member.may_view``, and
    with it both :func:`list_members` and :func:`retrieve_member`, refuses this
    caller; the admin's select shows usernames only for the same reason. See
    ``GET /api/logindata/users`` for the account administration surface proper,
    which does carry ``member_name`` — behind ``logindata.view_logindatum``.
    """
    authorize(request, "members.may_set_auth_user")
    # ``all_objects``: an unconfirmed registration holds an account just as
    # firmly as a confirmed member does, so leaving those out would report a
    # taken account free. Only the ids are read — names must not travel.
    taken = set(Member.all_objects.exclude(user=None).values_list("user_id", flat=True))
    return [
        {"id": user.pk, "username": user.username, "taken": user.pk in taken}
        for user in User.objects.all().only("username").order_by("username")
    ]


# --- member detail (single-segment {member_id}) ---------------------------
#
# Declared LAST so the static single-segment routes above are matched first
# (see the note near ``list_members``). The two-segment ``/{member_id}/...``
# workflow-action routes above are unaffected by ordering (different arity).


@router.get("/{member_id}", response=schemas.MemberOut)
def retrieve_member(request, member_id: int):
    """Full member detail, authorized per object."""
    return get_authorized(request, Member, member_id, "members.view_obj_member")


@router.patch("/{member_id}", response=schemas.MemberOut)
def update_member(request, member_id: int, payload: schemas.MemberUpdate):
    """Update the editable change-view fields of a member, authorized per object.

    In addition to the object-level ``change_obj_member`` gate, the admin's
    per-field permissions are enforced: supplying ``group_ids`` requires
    ``members.may_change_member_group``, and joining a group whose access
    list grants rights ``members.change_permissiongroup`` as well (422,
    :func:`guards.check_rights_groups`); ``user_id`` requires
    ``members.may_set_auth_user``; and the organizational fields
    (``good_conduct_certificate_presented_date``, ``has_key``,
    ``has_free_ticket_gym``) require ``members.may_change_organizationals``.
    Supplying a gated field without its permission raises 403. Scalars are
    validated with ``full_clean`` (→ 422 on error).
    """
    member = get_authorized(request, Member, member_id, guards.guard_change_member)
    return _apply_member_update(request, member, payload, validate_iban=True)


@router.delete("/{member_id}", response={204: None})
def delete_member(request, member_id: int):
    """Delete a member, authorized per object (``delete_obj_member``)."""
    get_authorized(request, Member, member_id, guards.guard_delete_member).delete()
    return 204, None
