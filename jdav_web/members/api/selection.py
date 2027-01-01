"""Put a selection of members on a note list, excursion or message.

The API side of ``MemberAdmin.create_object_from``, the member list's action
that offered, for the selected members, to create a new note list, excursion,
message or crisis intervention list, or to add them to an existing note list,
excursion or message.

Creating is done through the objects' own create routes (``POST
/members/note-lists`` then :func:`add_to_target`, ``POST /members/excursions``
with ``participant_ids``, ``POST /mailer/messages`` with ``to_members``); this
module serves the "add to existing" half:

* :func:`selection_targets` lists, per kind, the entries the members could be
  added to -- the admin's choice list and its "existing entry" dropdowns.
* :func:`add_to_target` adds the members to one of them.

Permissions are the admin's: a kind is offered with its create permission
(``add_global_<model>``; for the note list, a plain Django model, the default
``add_membernotelist`` that ``POST /members/note-lists`` requires, as the
``add_global_membernotelist`` the admin asked for does not exist), and the
entries are those ``filter_queryset_by_change_permissions`` keeps (messages:
unsent ones only). The members must be ones the caller may list: the admin
action ran on the selection of the scoped changelist, so the members came from
the caller's own list. (The participants of a new excursion, ``POST
/members/excursions``, may be any confirmed members, as the admin's
participant inline offered every one.)
"""

from typing import Literal

from access.policy import can_all
from contrib.api.perms import authorize
from contrib.permissions import scope_queryset
from django.core.exceptions import ValidationError
from django.http import Http404
from django.utils.translation import gettext_lazy as _
from mailer.models import Message
from members.models import Freizeit
from members.models import Member
from members.models import MemberNoteList
from ninja import Router
from ninja import Schema

router = Router()

SelectionKind = Literal["note_list", "excursion", "message"]

# kind -> (model, permission offering the kind, ordering of its entries)
TARGETS = {
    "note_list": (MemberNoteList, "notelists.manage", "-date"),
    "excursion": (Freizeit, "excursions.create", "-date"),
    "message": (Message, "messages.create", "-pk"),
}


class SelectionEntryOut(Schema):
    """An existing object the selection can be added to."""

    id: int
    display: str


class SelectionTargetOut(Schema):
    """A kind of object the caller may put members on, with its existing entries."""

    kind: SelectionKind
    entries: list[SelectionEntryOut]


class SelectionAddIn(Schema):
    kind: SelectionKind
    target_id: int
    member_ids: list[int]


class SelectionAddOut(Schema):
    kind: SelectionKind
    target_id: int
    count: int


def selected_members(request, member_ids, field="member_ids"):
    """The members ``member_ids`` names, refusing any the caller may not list.

    ``field`` names the payload field in the validation error.
    """
    requested = set(member_ids)
    if not requested:
        raise ValidationError({field: [_("Select at least one member.")]})
    members = scope_queryset(request.user, Member.objects.filter(pk__in=requested), model=Member)
    refused = requested - set(members.values_list("pk", flat=True))
    if refused:
        raise ValidationError(
            {
                field: [
                    _("You may not select these members: %(ids)s")
                    % {"ids": ", ".join(str(pk) for pk in sorted(refused))}
                ]
            }
        )
    return Member.objects.filter(pk__in=requested)


@router.get("/selection/targets", response=list[SelectionTargetOut])
def selection_targets(request):
    """The kinds the caller may put members on, each with its existing entries.

    Mirrors the choices of ``MemberAdmin.create_object_from``: a kind is listed
    with its create permission, its entries are the objects the caller may
    change, ordered as in the admin's dropdown.
    """
    targets = []
    for kind, (model, permission, ordering) in TARGETS.items():
        if not can_all(request.user, permission):
            continue
        entries = model.filter_queryset_by_change_permissions(request.user).order_by(ordering)
        targets.append(
            {
                "kind": kind,
                "entries": [{"id": e.pk, "display": e.get_dropdown_display()} for e in entries],
            }
        )
    return targets


@router.post("/selection/add", response=SelectionAddOut)
def add_to_target(request, payload: SelectionAddIn):
    """Add the selected members to an existing note list, excursion or message.

    ``MemberAdmin.create_object_from``'s "add to existing": refused without the
    kind's create permission, 404 for an entry the caller may not change (a
    sent message included). Members already on it stay as they are.
    """
    model, permission, _ordering = TARGETS[payload.kind]
    authorize(request, permission)
    target = (
        model.filter_queryset_by_change_permissions(request.user)
        .filter(pk=payload.target_id)
        .first()
    )
    if target is None:
        raise Http404
    members = selected_members(request, payload.member_ids)
    target.add_members(members)
    return {"kind": payload.kind, "target_id": target.pk, "count": members.count()}
