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
  step with them (:mod:`access.sync`): their grants and the assignments the
  import made are edited where they come from, the permission groups, the
  member access lists and the finance roles. Such a role can still be assigned
  by hand.
* The base role and the role of the relations are held without an assignment
  (:data:`access.models.BASE_ROLE`, :data:`access.models.RELATIONS_ROLE`).

Nor may a role made here grant ``kompass.use``: Kompass access comes from the
account's "Kompass-Zugang" (``is_staff``) and the base role, and handing it out
by a role is a change of its own (section 2.10).
"""

from contrib.api.perms import authorize
from contrib.api.perms import authorize_any
from contrib.api.perms import Forbidden
from django.core.exceptions import ValidationError
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from .. import capabilities
from ..models import BASE_ROLE
from ..models import RELATIONS_ROLE
from ..models import RoleAssignment
from ..policy import Grants
from ..policy import KOMPASS_USE
from ..scopes import Scope
from ..scopes import ScopeGrant

IMPLICIT = (BASE_ROLE, RELATIONS_ROLE)

IMPORTED = gettext_lazy(
    "This role is kept in step with the permission groups, member access lists and finance "
    "roles it was imported from: change it there."
)
IMPLICIT_ROLE = gettext_lazy(
    "This role is held without an assignment: by every account with Kompass access, or by "
    "every account."
)
NOT_MANUAL = gettext_lazy(
    "Only assignments made by hand can be changed here; the others follow where they come from."
)
KOMPASS_USE_REFUSED = gettext_lazy(
    "Kompass access is given on the account (“Kompass-Zugang”), not by a role."
)
NOT_HELD = gettext_lazy("You cannot grant rights you do not hold yourself: %(rights)s")


def guard_view_roles(request, *objects):
    authorize_any(request, "roles.view", "roles.manage")


def _grant_of(row):
    """The ``(capability, ScopeGrant)`` a ``Grant`` row stands for."""
    scope = Scope(row.scope) if row.scope else Scope.ALL
    return row.capability, ScopeGrant(scope, frozenset(g.pk for g in row.groups.all()))


def role_grants(role):
    return [_grant_of(row) for row in role.grants.prefetch_related("groups")]


def describe(name, grant):
    """``label (scope)`` of a grant, for a refusal the user reads."""
    capability = capabilities.REGISTRY.get(name)
    label = str(capability.label) if capability else name
    if capability is None or not capability.scoped:
        return label
    if grant.scope == Scope.GROUPS:
        from members.models import Group

        names = Group.objects.filter(pk__in=grant.group_ids).order_by("name")
        where = ", ".join(names.values_list("name", flat=True))
        return f"{label} ({grant.scope.label}: {where})"
    return f"{label} ({grant.scope.label})"


def check_covered(request, grants):
    """Refuse (403) unless the caller covers each of ``grants``
    (``(capability, ScopeGrant)`` pairs), naming those it does not."""
    held = Grants.for_request(request)
    missing = [describe(name, grant) for name, grant in grants if not held.covers(name, grant)]
    if missing:
        raise Forbidden(NOT_HELD % {"rights": ", ".join(sorted(set(missing)))})


def guard_change_role(request, role):
    """Changing or deleting ``role``: a role made in Kompass, all of whose
    grants the caller covers."""
    authorize(request, "roles.manage")
    if role.origin:
        raise ValidationError(IMPORTED)
    check_covered(request, role_grants(role))


def guard_assign_role(request, role):
    """Assigning ``role``, or changing or ending one of its assignments: any
    role but the implicit ones, all of whose grants the caller covers."""
    authorize(request, "roles.manage")
    if role.origin in IMPLICIT:
        raise ValidationError(IMPLICIT_ROLE)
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
