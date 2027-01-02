"""The role editor: roles, their grants and who holds them.

Reading takes ``roles.view`` or ``roles.manage``; every write takes
``roles.manage`` and covering the role's grants (:mod:`access.api.guards`).
Imported roles are shown, but their grants and who holds them are edited in
the old editors they are kept in step with (:mod:`access.sync`).

The holders and the subject picker name an account only to who may view
accounts (``accounts.view`` or ``accounts.manage``), and a member only to who
may list that member (``members.list``); member groups are named to everyone
here, as the registry lists them for the ``groups`` scope.

Ending an assignment sets its end (``valid_to``) and keeps the row, so the
history stays; deleting one is for an assignment made by mistake.
"""

from contrib.api.flags import allowed
from contrib.api.perms import authorize
from contrib.api.perms import get_authorized
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import pgettext
from members.models import Group
from members.models import Member
from ninja import Router

from .. import capabilities
from .. import role_templates
from ..models import BASE_ROLE
from ..models import Grant
from ..models import RELATIONS_ROLE
from ..models import Role
from ..models import RoleAssignment
from ..policy import Grants
from ..policy import KOMPASS_USE
from ..scopes import Scope
from . import guards
from . import schemas

router = Router()

#: The most subjects of each kind one ``GET /subjects`` search returns.
SUBJECT_LIMIT = 20

_HELD_BY = {BASE_ROLE: "staff", RELATIONS_ROLE: "everyone"}


@router.get("/capabilities", response=schemas.RegistryOut)
def registry(request):
    """Every capability with its label, section and scopes, the built-in role
    templates and the member groups, for the editor: it names no capability
    itself."""
    guards.guard_view_roles(request)
    return {
        "capabilities": [
            {
                "name": capability.name,
                "label": str(capability.label),
                "section": capabilities.section(capability),
                "scopes": list(capability.scopes),
            }
            for capability in capabilities.CAPABILITIES
        ],
        "sections": [{"key": key, "label": str(label)} for key, label, _a in capabilities.SECTIONS],
        "scopes": [{"scope": scope, "label": str(scope.label)} for scope in Scope],
        "templates": [
            {
                "key": template.key,
                "name": str(template.name),
                "description": str(template.description),
                "grants": [
                    {"capability": name, "scope": scope or None}
                    for name, scope in template.grants
                    if name != KOMPASS_USE
                ],
            }
            for template in role_templates.TEMPLATES
        ],
        "groups": list(Group.objects.order_by("name").values("id", "name")),
    }


def _roles():
    today = timezone.localdate()
    in_force = Q(assignments__valid_from__lte=today) & (
        Q(assignments__valid_to__isnull=True) | Q(assignments__valid_to__gte=today)
    )
    return Role.objects.annotate(
        grant_count=Count("grants", distinct=True),
        holder_count=Count("assignments", filter=in_force, distinct=True),
    )


def _brief(role):
    return {
        "id": role.pk,
        "name": role.name,
        "description": role.description,
        "imported": bool(role.origin),
        "held_by": _HELD_BY.get(role.origin),
        "key": role.key,
        "assign_on_signup": role.assign_on_signup,
        "oidc_groups": list(role.oidc_groups or []),
        "grant_count": role.grant_count,
        "holder_count": role.holder_count,
    }


def _sees_accounts(request):
    grants = Grants.for_request(request)
    return grants.can("accounts.view") or grants.can("accounts.manage")


def _listed_members(request, members):
    return members.filter(Grants.for_request(request).q("members.list", Member))


class _Names:
    """Who of the holders the caller may name (the module docstring)."""

    def __init__(self, request, assignments):
        self.accounts = _sees_accounts(request)
        ids = [a.member_id for a in assignments if a.member_id]
        self.members = set(
            _listed_members(request, Member._base_manager.filter(pk__in=ids)).values_list(
                "pk", flat=True
            )
        )

    def subject(self, assignment):
        if assignment.user_id:
            name = assignment.user.username if self.accounts else None
            return {"kind": "user", "id": assignment.user_id, "name": name}
        if assignment.group_id:
            return {"kind": "group", "id": assignment.group_id, "name": assignment.group.name}
        name = assignment.member.name if assignment.member_id in self.members else None
        return {"kind": "member", "id": assignment.member_id, "name": name}

    def label(self, assignment):
        """The holder for a message: its name, or what it is and its id."""
        subject = self.subject(assignment)
        kinds = {
            "user": pgettext("role holder", "account"),
            "member": pgettext("role holder", "member"),
            "group": pgettext("role holder", "member group"),
        }
        return subject["name"] or f"{kinds[subject['kind']]} {subject['id']}"


def _assignment(assignment, names, may_assign, today):
    """``may_assign``: whether the caller may assign the role, which changing
    or deleting a manual assignment of it takes (``guard_change_assignment``)."""
    may = may_assign and assignment.source == RoleAssignment.MANUAL
    return {
        "id": assignment.pk,
        "subject": names.subject(assignment),
        "valid_from": assignment.valid_from,
        "valid_to": assignment.valid_to,
        "active": assignment.valid_from <= today
        and (assignment.valid_to is None or assignment.valid_to >= today),
        "source": assignment.source,
        "comment": assignment.comment,
        "permissions": {"change": may, "delete": may},
    }


def _detail(request, pk):
    role = get_object_or_404(_roles(), pk=pk)
    grants = role.grants.prefetch_related("groups").order_by("capability", "scope")
    assignments = list(
        RoleAssignment.objects.filter(role=role)
        .select_related("user", "group", "member")
        .order_by("-valid_from", "pk")
    )
    names = _Names(request, assignments)
    today = timezone.localdate()
    may_change = allowed(guards.guard_change_role, request, role)
    may_assign = allowed(guards.guard_assign_role, request, role)
    return {
        **_brief(role),
        "grants": [
            {
                "capability": grant.capability,
                "scope": grant.scope or None,
                "groups": [{"id": g.pk, "name": g.name} for g in grant.groups.order_by("name")],
            }
            for grant in grants
        ],
        "assignments": [_assignment(a, names, may_assign, today) for a in assignments],
        "permissions": {
            "change": may_change,
            "delete": may_change,
            "assign": may_assign,
        },
    }


def _locked(request):
    """The roles, their rows locked until the transaction ends: the writes
    that check a role's grants against its assignments (:func:`update_role`,
    :func:`assign_role`, :func:`update_assignment`) lock the role first, so
    that two at once run one after the other, the second checking what the
    first wrote, instead of each passing on the state before the other.
    Only who may change roles (``roles.manage``) gets to lock one.

    The lock is on the role written to only: the caller's own cover through
    its other roles is read as it stands, so one of those ending at the same
    time, in another request, is not waited for."""
    authorize(request, "roles.manage")
    return Role.objects.select_for_update()


@router.get("/roles", response=list[schemas.RoleBrief])
def list_roles(request):
    guards.guard_view_roles(request)
    return [_brief(role) for role in _roles().order_by("name")]


@router.get("/roles/{role_id}", response=schemas.RoleOut)
def retrieve_role(request, role_id: int):
    guards.guard_view_roles(request)
    return _detail(request, role_id)


def _check_groups(wanted):
    named = set().union(*(grant.group_ids for _name, grant in wanted))
    found = set(Group.objects.filter(pk__in=named).values_list("pk", flat=True))
    if named - found:
        raise ValidationError({"grants": [_("Unknown group.")]})


def _set_grants(role, wanted):
    role.grants.all().delete()
    for name, grant in wanted:
        capability = capabilities.get(name)
        row = Grant.objects.create(
            role=role, capability=name, scope=grant.scope if capability.scoped else ""
        )
        if grant.group_ids:
            row.groups.set(sorted(grant.group_ids))


@router.post("/roles", response={201: schemas.RoleOut})
def create_role(request, payload: schemas.RoleIn):
    """A new role with ``grants``, each of which the caller must cover;
    ``template``, the key of the built-in role it starts from, is recorded."""
    authorize(request, "roles.manage")
    guards.check_name(payload.name)
    if payload.template and payload.template not in role_templates.BY_KEY:
        raise ValidationError({"template": [_("Unknown template.")]})
    wanted = guards.wanted_grants(payload.grants)
    _check_groups(wanted)
    guards.check_covered(request, wanted)
    with transaction.atomic():
        role = Role(name=payload.name, description=payload.description, template=payload.template)
        role.full_clean()
        role.save()
        _set_grants(role, wanted)
    return 201, _detail(request, role.pk)


@router.patch("/roles/{role_id}", response=schemas.RoleOut)
def update_role(request, role_id: int, payload: schemas.RolePatch):
    """Rename, describe, or replace the grants: the caller must cover the
    grants the role has and those it is given, and grants added must not
    reach the holders for longer than the caller holds them
    (:func:`guards.check_added_grants`)."""
    data = payload.dict(exclude_unset=True)
    with transaction.atomic():
        role = get_authorized(request, _locked(request), role_id, guards.guard_change_role)
        if data.get("name") is not None:
            guards.check_name(data["name"])
        wanted = None
        if data.get("grants") is not None:
            wanted = guards.wanted_grants(payload.grants)
            _check_groups(wanted)
            guards.check_covered(request, wanted)
            assignments = RoleAssignment.objects.filter(role=role).select_related("member")
            guards.check_added_grants(request, role, wanted, _Names(request, assignments).label)
        for field in ("name", "description"):
            if data.get(field) is not None:
                setattr(role, field, data[field])
        role.full_clean()
        role.save()
        if wanted is not None:
            _set_grants(role, wanted)
    return _detail(request, role.pk)


@router.delete("/roles/{role_id}", response={204: None})
def delete_role(request, role_id: int):
    """Delete a role made in Kompass, with its assignments."""
    get_authorized(request, Role, role_id, guards.guard_change_role).delete()
    return 204, None


@router.post("/roles/{role_id}/assignments", response={201: schemas.RoleOut})
def assign_role(request, role_id: int, payload: schemas.AssignmentIn):
    """Give the role to an account, a (confirmed) member or a member group,
    from today or later, and no longer than the caller covers its grants
    (:func:`guards.check_validity`)."""
    with transaction.atomic():
        role = get_authorized(request, _locked(request), role_id, guards.guard_assign_role)
        _assign(request, role, payload)
    return 201, _detail(request, role.pk)


def _assign(request, role, payload):
    subjects = {
        "user": (payload.user_id, User.objects),
        "member": (payload.member_id, Member.objects),
        "group": (payload.group_id, Group.objects),
    }
    given = {kind: pk for kind, (pk, _q) in subjects.items() if pk is not None}
    if len(given) != 1:
        raise ValidationError({"subject": [_("Name exactly one account, member or member group.")]})
    ((kind, pk),) = given.items()
    if not subjects[kind][1].filter(pk=pk).exists():
        raise ValidationError({f"{kind}_id": [_("Unknown account, member or member group.")]})
    valid_from = payload.valid_from or timezone.localdate()
    guards.check_validity(request, role, valid_from, payload.valid_to)
    RoleAssignment.objects.create(
        role=role,
        valid_from=valid_from,
        valid_to=payload.valid_to,
        comment=payload.comment,
        source=RoleAssignment.MANUAL,
        **{f"{kind}_id": pk},
    )


def _assignment_of(request, role_id, assignment_id):
    """The assignment, its role locked (:func:`_locked`): to be called in a transaction."""
    get_object_or_404(_locked(request), pk=role_id)
    assignment = get_object_or_404(
        RoleAssignment.objects.select_related("role"), pk=assignment_id, role_id=role_id
    )
    guards.guard_change_assignment(request, assignment)
    return assignment


@router.patch("/roles/{role_id}/assignments/{assignment_id}", response=schemas.RoleOut)
def update_assignment(request, role_id: int, assignment_id: int, payload: schemas.AssignmentPatch):
    """Change the validity or the comment of an assignment made by hand;
    ending one sets ``valid_to``. Moving the start or the end out is checked
    as a new assignment is (:func:`guards.check_validity`)."""
    data = payload.dict(exclude_unset=True)
    with transaction.atomic():
        assignment = _assignment_of(request, role_id, assignment_id)
        valid_from, valid_to = assignment.valid_from, assignment.valid_to
        if "valid_from" in data:
            valid_from = data["valid_from"] or timezone.localdate()
        if "valid_to" in data:
            valid_to = data["valid_to"]
        guards.check_validity(request, assignment.role, valid_from, valid_to, old=assignment)
        assignment.valid_from, assignment.valid_to = valid_from, valid_to
        if data.get("comment") is not None:
            assignment.comment = data["comment"]
        assignment.save()
    return _detail(request, role_id)


@router.delete("/roles/{role_id}/assignments/{assignment_id}", response=schemas.RoleOut)
def delete_assignment(request, role_id: int, assignment_id: int):
    """Delete an assignment made by hand, e.g. by mistake; ending it keeps the history."""
    with transaction.atomic():
        _assignment_of(request, role_id, assignment_id).delete()
    return _detail(request, role_id)


@router.get("/subjects", response=schemas.SubjectsOut)
def search_subjects(request, q: str = ""):
    """Accounts, members and member groups whose name contains every word of
    ``q``, for picking whom to assign a role to: the accounts and members
    the caller may name (the module docstring)."""
    authorize(request, "roles.manage")
    words = q.split()[:5]
    users = User.objects.all() if _sees_accounts(request) else User.objects.none()
    members = _listed_members(request, Member.objects.all())
    groups = Group.objects.all()
    for word in words:
        users = users.filter(username__icontains=word)
        members = members.filter(Q(prename__icontains=word) | Q(lastname__icontains=word))
        groups = groups.filter(name__icontains=word)
    return {
        "users": [
            {"kind": "user", "id": u.pk, "name": u.username}
            for u in users.order_by("username")[:SUBJECT_LIMIT]
        ],
        "members": [
            {"kind": "member", "id": m.pk, "name": m.name}
            for m in members.order_by("lastname", "prename")[:SUBJECT_LIMIT]
        ],
        "groups": [
            {"kind": "group", "id": g.pk, "name": g.name}
            for g in groups.order_by("name")[:SUBJECT_LIMIT]
        ],
    }
