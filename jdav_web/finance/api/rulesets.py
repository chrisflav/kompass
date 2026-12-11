"""The finance store's API: role assignments, ruleset versions and the dry run.

What the admin's ``finance/admin_rulesets.py`` (removed in 3.0) offered a
treasurer, with its permissions:

* **Role assignments** (``RoleAssignmentAdmin``) are a plain
  :class:`admin.ModelAdmin`, so each operation takes the matching default
  model permission, and reading admits ``view`` or ``change`` like the admin's
  view gate. The member is picked from the confirmed members, which is what
  the admin's select offered (``Member``'s default manager), and is named by
  :class:`MemberRef` only.
* **Ruleset versions** (``RuleSetAdmin``) are read-only. The list and a
  version are the admin's changelist, which admits ``view_ruleset`` or
  ``change_ruleset``. "Import from configuration" stores and activates a
  version, so it takes ``change_ruleset``, as the admin's button does; it runs
  the code the container start runs, so nothing here can change a stored
  version.
* **The dry run** takes ``view_ruleset``, the permission the admin's button
  asks for — and, unlike the admin, which evaluated any statement by its
  number, the statement's own ``view_obj_statement`` as well: what a version
  makes of a statement shows its bills and the people it pays.
"""

from datetime import date
from datetime import datetime
from typing import Any

from contrib.api.perms import authorize
from contrib.api.perms import authorize_any
from contrib.api.perms import get_authorized
from contrib.api.perms import partial_clean
from contrib.api.resolvers import display
from django.core.exceptions import ValidationError
from django.db.models import Count
from django.shortcuts import get_object_or_404
from django.utils.translation import gettext as _
from finance.engine import configured_directory
from finance.engine import evaluate_statement
from finance.engine import import_from_directory
from finance.engine import no_queries
from finance.engine import ruleset_from_sources
from finance.engine import RulesetInvalid
from finance.engine import RulesetRejected
from finance.engine import statement_context
from finance.models import Statement
from finance.store import RoleAssignment
from finance.store import RuleSet
from members.api.schemas import MemberRef
from members.models import Member
from ninja import Router
from ninja import Schema

from .schemas import CheckOut
from .schemas import InputDeclarationOut
from .schemas import TransferOut

router = Router()


# --- role assignments -------------------------------------------------------


class RoleAssignmentOut(Schema):
    id: int
    role: str
    member: MemberRef
    valid_from: date
    valid_to: date | None = None
    comment: str = ""


class RoleAssignmentCreate(Schema):
    role: str
    member_id: int
    # Left out, today — the model's default, and the admin's initial value.
    valid_from: date | None = None
    valid_to: date | None = None
    comment: str = ""


class RoleAssignmentUpdate(Schema):
    """PATCH semantics: only the supplied fields are applied."""

    role: str | None = None
    member_id: int | None = None
    valid_from: date | None = None
    valid_to: date | None = None
    comment: str | None = None


def _assignments():
    return RoleAssignment.objects.select_related("member")


def _assignable_member(member_id):
    """The member ``member_id`` names, if the admin's select offered them."""
    member = Member.objects.filter(pk=member_id).first()
    if member is None:
        raise ValidationError(
            {
                "member_id": _(
                    "Select a valid choice. That choice is not one of the available choices."
                )
            }
        )
    return member


@router.get("/roles", response=list[RoleAssignmentOut])
def list_role_assignments(request):
    """Who holds which section role, with dates (``view`` or ``change``)."""
    authorize_any(request, "finance.view_roleassignment", "finance.change_roleassignment")
    return _assignments()


@router.get("/roles/member-options", response=list[MemberRef])
def role_member_options(request):
    """The members a role may be given to: the admin's member select.

    For whoever may add or change an assignment, which is who saw that select.
    """
    authorize_any(request, "finance.add_roleassignment", "finance.change_roleassignment")
    return Member.objects.order_by("lastname", "prename")


@router.post("/roles", response=RoleAssignmentOut)
def create_role_assignment(request, payload: RoleAssignmentCreate):
    """Assign a role (``add_roleassignment``)."""
    authorize(request, "finance.add_roleassignment")
    data = payload.dict()
    assignment = RoleAssignment(
        role=data["role"],
        member=_assignable_member(data["member_id"]),
        valid_to=data["valid_to"],
        comment=data["comment"],
    )
    if data["valid_from"] is not None:
        assignment.valid_from = data["valid_from"]
    assignment.full_clean()
    assignment.save()
    return assignment


@router.get("/roles/{assignment_id}", response=RoleAssignmentOut)
def retrieve_role_assignment(request, assignment_id: int):
    """One assignment (``view`` or ``change``)."""
    authorize_any(request, "finance.view_roleassignment", "finance.change_roleassignment")
    return get_object_or_404(_assignments(), pk=assignment_id)


@router.patch("/roles/{assignment_id}", response=RoleAssignmentOut)
def update_role_assignment(request, assignment_id: int, payload: RoleAssignmentUpdate):
    """Change an assignment (``change_roleassignment``)."""
    authorize(request, "finance.change_roleassignment")
    assignment = get_object_or_404(_assignments(), pk=assignment_id)
    data = payload.dict(exclude_unset=True)
    changed = []
    if "member_id" in data:
        assignment.member = _assignable_member(data.pop("member_id"))
        changed.append("member")
    for field, value in data.items():
        # ``null`` clears the end date; for the other fields it is no value at
        # all, and the column would refuse it.
        if value is None and field != "valid_to":
            continue
        setattr(assignment, field, value)
        changed.append(field)
    partial_clean(assignment, changed)
    assignment.save()
    return assignment


@router.delete("/roles/{assignment_id}", response={204: None})
def delete_role_assignment(request, assignment_id: int):
    """Remove an assignment (``delete_roleassignment``)."""
    authorize(request, "finance.delete_roleassignment")
    get_object_or_404(RoleAssignment, pk=assignment_id).delete()
    return 204, None


# --- ruleset versions -------------------------------------------------------


def _authorize_rulesets(request):
    """The admin's changelist gate: ``view_ruleset`` or ``change_ruleset``."""
    authorize_any(request, "finance.view_ruleset", "finance.change_ruleset")


class RuleSetListOut(Schema):
    id: int
    name: str
    hash: str
    short_hash: str
    state: int
    state_display: str
    valid_from: datetime
    valid_to: datetime | None = None
    cases_passed_at: datetime | None = None
    statement_count: int

    resolve_state_display = display("state")


class RuleSetRef(Schema):
    id: int
    name: str
    short_hash: str


class RuleSetOut(RuleSetListOut):
    """A stored version as the admin's read-only page shows it.

    The sources are not part of it, as they were not on that page.
    """

    context_version: int
    revision: str = ""
    engine_version: str = ""
    imported_at: datetime
    activated_at: datetime | None = None
    retired_at: datetime | None = None
    supersedes: RuleSetRef | None = None
    params: dict[str, Any] = {}
    manifest: dict[str, Any] = {}
    problems: list[str] = []


class RuleSetConfigurationOut(Schema):
    """Where the section's rules are imported from."""

    directory: str
    exists: bool


class RuleSetImportOut(Schema):
    """What an import stored, and whether it is the active version now.

    ``problems`` are why it was stored as a draft instead.
    """

    ruleset: RuleSetListOut
    active: bool
    message: str
    problems: list[str] = []


def _versions():
    return RuleSet.objects.select_related("supersedes").annotate(
        statement_count=Count("statements")
    )


@router.get("/rulesets", response=list[RuleSetListOut])
def list_rulesets(request):
    """The stored versions of the section's rules."""
    _authorize_rulesets(request)
    return _versions()


@router.get("/rulesets/configuration", response=RuleSetConfigurationOut)
def ruleset_configuration(request):
    """The directory an import reads, which the admin's list named."""
    _authorize_rulesets(request)
    directory = configured_directory()
    return {"directory": str(directory), "exists": directory.is_dir()}


@router.post("/rulesets/import", response=RuleSetImportOut)
def import_ruleset(request):
    """Import from the configuration: what the container start runs.

    An unchanged package hashes to the version that is already stored, so
    importing it again changes nothing. It stores and activates a version, so
    reading the list is not enough: it takes ``change_ruleset``.
    """
    authorize(request, "finance.change_ruleset")
    directory = configured_directory()
    if not directory.is_dir():
        raise ValidationError(_("There is no ruleset at %(path)s.") % {"path": str(directory)})
    row, problems = import_from_directory(directory)
    if problems:
        message = _("%(name)s was stored as a draft and is not active.") % {"name": str(row)}
    else:
        message = _("%(name)s is now active.") % {"name": str(row)}
    return {
        "ruleset": _versions().get(pk=row.pk),
        "active": not problems,
        "message": message,
        "problems": [str(problem) for problem in problems],
    }


@router.get("/rulesets/{ruleset_id}", response=RuleSetOut)
def retrieve_ruleset(request, ruleset_id: int):
    """One stored version, read-only."""
    _authorize_rulesets(request)
    return get_object_or_404(_versions(), pk=ruleset_id)


# --- the dry run ------------------------------------------------------------


class DryRunConstraintOut(Schema):
    """A signature the version would ask for, as the rules declared it."""

    name: str
    description: str = ""
    applicable: bool
    required: int


class DryRunOut(Schema):
    """What a version would make of a statement. Nothing of it is stored."""

    ruleset_id: int
    statement_id: int
    transfers: list[TransferOut] = []
    errors: list[str] = []
    inputs: list[InputDeclarationOut] = []
    checks: list[CheckOut] = []
    constraints: list[DryRunConstraintOut] = []


@router.get("/rulesets/{ruleset_id}/dry-run", response=DryRunOut)
def dry_run(request, ruleset_id: int, statement_id: int):
    """Resolve a statement against this version, changing nothing.

    The statement keeps its own version and its own payout; this is how a
    rule change is tried against a real trip before anybody activates it.
    """
    authorize(request, "finance.view_ruleset")
    row = get_object_or_404(RuleSet, pk=ruleset_id)
    statement = get_authorized(request, Statement, statement_id, "finance.view_obj_statement")
    try:
        loaded = ruleset_from_sources(row.sources)
    except (RulesetInvalid, RulesetRejected) as refused:
        raise ValidationError(str(refused)) from refused
    result = evaluate_statement(statement, ruleset=loaded)
    context = statement_context(statement, loaded, actors=True)
    # The guard the real evaluation runs under: a dry run of a section's rules
    # must not be the one place they may query.
    with no_queries():
        declarations = tuple(loaded.inputs(context))
        constraints = loaded.approval(context, list(result.transfers))[0]
    return {
        "ruleset_id": row.pk,
        "statement_id": statement.pk,
        "transfers": statement.transfer_payload(result),
        "errors": [str(error) for error in result.errors],
        "inputs": [
            {
                "key": declaration.key,
                "label": str(declaration.label),
                "type": declaration.type,
                "required": declaration.required,
                "help": str(declaration.help),
                "max": declaration.max,
            }
            for declaration in declarations
        ],
        "checks": [{"ok": check.ok, "message": str(check.message)} for check in result.checks],
        "constraints": [
            {
                "name": constraint.name,
                "description": str(constraint.description),
                "applicable": constraint.applicable,
                "required": constraint.required,
            }
            for constraint in constraints
        ],
    }
