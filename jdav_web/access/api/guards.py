"""Who may read and edit roles, and hand them out.

Reading roles takes ``roles.view`` or ``roles.manage``. Every write takes
``roles.manage``, and holding, for each grant of the role, the same capability
at a scope covering the grant's (:meth:`access.policy.Grants.covers`, section
2.7 of the permission redesign): a caller may create, change, delete, assign
and unassign a role only if it could hold everything the role grants itself.
That is the rule the permission-group editor applies to codenames
(``logindata.rights.missing_permissions``) and the access lists to groups
(``members.api.acl``).

Two kinds of role stay out of the editor's reach:

* The roles the import made from the old tables (``origin`` set) are kept in
  step with them (:mod:`access.sync`): their grants and who holds them are
  edited where they come from, the permission groups, the member access lists
  and the finance roles. The import changes their grants and deletes them
  when their source goes, so they are not assigned by hand either: an
  assignment made here would change with an editor that doesn't show it, or
  vanish with the role. A finance role assigned here would also route no
  finance rule, which read the finance roles' own assignments.
* The base role and the role of the relations are held without an assignment
  (:data:`access.models.BASE_ROLE`, :data:`access.models.RELATIONS_ROLE`).

An assignment starts today or later (no backdating), and ends no later than
the caller covers the role's grants itself (:func:`access.escalation.covered_until`):
a holder of rights that end may not hand them out, to itself or another, for
longer. Names that the import gives its roles when a name is taken
(``… (Import)``, ``~…``) are not available to roles made here.

Nor may a role made here grant ``kompass.use``: Kompass access comes from the
account's "Kompass-Zugang" (``is_staff``) and the base role, and handing it out
by a role is a change of its own (section 2.10).
"""

import re

from contrib.api.perms import authorize
from contrib.api.perms import authorize_any
from contrib.api.perms import Forbidden
from django.core.exceptions import ValidationError
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from .. import capabilities
from .. import escalation
from ..models import BASE_ROLE
from ..models import RELATIONS_ROLE
from ..models import RoleAssignment
from ..policy import Grants
from ..policy import KOMPASS_USE
from ..scopes import Scope
from ..scopes import ScopeGrant

IMPLICIT = (BASE_ROLE, RELATIONS_ROLE)

#: The names the import gives its roles when the plain name is taken
#: (``access.importer._apply_roles``), and while renaming them.
RESERVED_NAME = re.compile(r"^~|\(Import( \d+)?\)$", re.IGNORECASE)

IMPORTED = gettext_lazy(
    "This role is kept in step with the permission groups, member access lists and finance "
    "roles it was imported from: change it there."
)
IMPLICIT_ROLE = gettext_lazy(
    "This role is held without an assignment: by every account with Kompass access, or by "
    "every account."
)
IMPORTED_ASSIGNMENT = gettext_lazy(
    "This role is kept in step with the permission groups, member access lists and finance "
    "roles it was imported from: assign it there."
)
NOT_MANUAL = gettext_lazy(
    "Only assignments made by hand can be changed here; the others follow where they come from."
)
KOMPASS_USE_REFUSED = gettext_lazy(
    "Kompass access is given on the account (“Kompass-Zugang”), not by a role."
)
RESERVED = gettext_lazy(
    "Names starting with “~” or ending in “(Import)” are kept for the roles the import makes."
)
BACKDATED = gettext_lazy("An assignment cannot start in the past.")
OUTLASTS = gettext_lazy(
    "You hold these rights only until %(date)s, so the assignment must end by then."
)

HOLDERS_OUTLAST = gettext_lazy(
    "You hold these rights only until %(date)s, and these assignments of the role last longer: "
    "%(assignments)s. End them by then first."
)


def guard_view_roles(request, *objects):
    authorize_any(request, "roles.view", "roles.manage")


def role_grants(role):
    return escalation.grants_of_roles([role.pk])


def check_covered(request, grants):
    """Refuse (403) unless the caller covers each of ``grants``
    (``(capability, ScopeGrant)`` pairs), naming those it does not."""
    missing = escalation.uncovered(Grants.for_request(request), grants)
    if missing:
        raise Forbidden(escalation.not_held(missing))


def guard_change_role(request, role):
    """Changing or deleting ``role``: a role made in Kompass, all of whose
    grants the caller covers."""
    authorize(request, "roles.manage")
    if role.origin:
        raise ValidationError(IMPORTED)
    check_covered(request, role_grants(role))


def guard_assign_role(request, role):
    """Assigning ``role``, or changing or ending one of its assignments: a
    role made in Kompass, all of whose grants the caller covers."""
    authorize(request, "roles.manage")
    if role.origin in IMPLICIT:
        raise ValidationError(IMPLICIT_ROLE)
    if role.origin:
        raise ValidationError(IMPORTED_ASSIGNMENT)
    check_covered(request, role_grants(role))


def guard_change_assignment(request, assignment):
    guard_assign_role(request, assignment.role)
    if assignment.source != RoleAssignment.MANUAL:
        raise ValidationError(NOT_MANUAL)


def wanted_grants(grants):
    """``(capability, ScopeGrant)`` pairs of a ``GrantIn`` list, validated
    against the registry (422 naming the row)."""
    errors = {}
    wanted = []
    seen = set()
    for index, grant in enumerate(grants):
        capability = capabilities.REGISTRY.get(grant.capability)
        key = f"grants.{index}"
        if capability is None:
            errors[key] = [_("Unknown capability.")]
            continue
        if grant.capability == KOMPASS_USE:
            errors[key] = [str(KOMPASS_USE_REFUSED)]
            continue
        scope = grant.scope or ""
        if not capability.scoped and scope:
            errors[key] = [_("This capability takes no scope.")]
            continue
        if capability.scoped and scope not in capability.scopes:
            errors[key] = [_("This capability can't be granted with this scope.")]
            continue
        groups = frozenset(grant.groups)
        if (scope == Scope.GROUPS) != bool(groups):
            errors[key] = [_("Name the groups for the scope “selected groups”, and only for it.")]
            continue
        if (grant.capability, scope) in seen:
            errors[key] = [_("This capability is granted twice with the same scope.")]
            continue
        seen.add((grant.capability, scope))
        wanted.append((grant.capability, ScopeGrant(Scope(scope or Scope.ALL), groups)))
    if errors:
        raise ValidationError(errors)
    return wanted


def check_name(name):
    if RESERVED_NAME.search(name.strip()):
        raise ValidationError({"name": [str(RESERVED)]})


def check_validity(request, role, valid_from, valid_to, old=None):
    """The dates of a new assignment of ``role``, or of ``old`` changed:
    the end not before the start; a start moved not into the past; and an
    end no later than the caller covers the role's grants
    (:func:`access.escalation.covered_until`), unless the change only
    brings the end forward."""
    if valid_to is not None and valid_to < valid_from:
        raise ValidationError({"valid_to": [_("The end must not be before the start.")]})
    today = timezone.localdate()
    if valid_from < today and (old is None or valid_from != old.valid_from):
        raise ValidationError({"valid_from": [str(BACKDATED)]})
    if (
        old is not None
        and valid_from >= old.valid_from
        and escalation.ends_by(valid_to, old.valid_to)
    ):
        return
    until = escalation.covered_until(request.user, role_grants(role))
    if not escalation.ends_by(valid_to, until):
        raise ValidationError({"valid_to": [OUTLASTS % {"date": until.strftime("%d.%m.%Y")}]})


def check_added_grants(request, role, wanted, subject):
    """Giving ``role`` the grants ``wanted``: each assignment of the role in
    force or starting later hands the grants ``wanted`` adds out anew, so it
    must end no later than the caller covers those, as a new assignment of
    them must (:func:`check_validity`). The grants the role keeps are not
    checked again: they were handed out already, and the caller may hold one
    of them for a while only and still add one it holds without an end.
    ``subject`` names the holder of an assignment in the refusal."""
    old = set(role_grants(role))
    added = [grant for grant in wanted if grant not in old]
    if not added:
        return
    assignments = RoleAssignment.objects.filter(escalation.not_ended(), role=role).select_related(
        "user", "group", "member"
    )
    outlasting = escalation.outlasting(request.user, assignments.order_by("pk"), added)
    if outlasting:
        until = outlasting[0][1]
        raise ValidationError(
            {
                "grants": [
                    HOLDERS_OUTLAST
                    % {
                        "date": until.strftime("%d.%m.%Y"),
                        "assignments": ", ".join(
                            f"{subject(a)} ({_end(a.valid_to)})" for a, _until in outlasting
                        ),
                    }
                ]
            }
        )


def _end(day):
    return _("until %(date)s") % {"date": day.strftime("%d.%m.%Y")} if day else _("without end")
