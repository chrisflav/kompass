"""The escalation check (section 2.7 of the permission redesign).

An account may hand out a grant only if it holds the same capability at a
scope covering the grant's (:meth:`access.policy.Grants.covers`). Everything
that hands out the grants of a role goes through :func:`uncovered`: the role
editor (``access.api.guards``), assigning, changing and ending a role's
assignments, and adding a member to a member group, which gives the member
every role assigned to the group (``members.api.guards.check_rights_groups``).

Validity dates count too: an assignment handed out may not outlast the
caller's own cover (:func:`covered_until`), or a holder whose rights end could
make them permanent, for itself or for another account. The same goes for
whatever gives the grants of an assignment to a further holder, or further
grants to its holders: joining a member group the role is assigned to, and
adding grants to a role that is assigned (:func:`outlasting`), and linking
an account to a member, which gives it the roles of the member and of its
groups (:func:`member_assignments`, ``logindata.rights.role_refusal``).

Deciding who signs in as an account hands out its grants as well: changing
how it signs in (its password, second factors, login key, or the address
its reset mails go to) needs covering the grants of its roles for as long
as it holds them (:func:`account_assignments`,
``logindata.rights.account_refusal``).
"""

import datetime

from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext_lazy

from . import capabilities
from .models import Grant
from .models import RoleAssignment
from .policy import Grants
from .scopes import Scope
from .scopes import ScopeGrant

NOT_HELD = gettext_lazy("You cannot grant rights you do not hold yourself: %(rights)s")


def not_ended(day=None):
    """The assignments in force on ``day`` (today by default) or starting later."""
    day = timezone.localdate() if day is None else day
    return Q(valid_to__isnull=True) | Q(valid_to__gte=day)


def grants_of_roles(roles):
    """The ``(capability, ScopeGrant)`` pairs the ``Grant`` rows of ``roles``
    (a queryset or ids) stand for."""
    rows = Grant.objects.filter(role__in=roles).prefetch_related("groups")
    return [
        (
            row.capability,
            ScopeGrant(
                Scope(row.scope) if row.scope else Scope.ALL,
                frozenset(g.pk for g in row.groups.all()),
            ),
        )
        for row in rows
    ]


def group_grants(groups):
    """What joining ``groups`` (ids) gives: the grants of every role assigned
    to one of them by an assignment in force or starting later, whatever made
    it (the import of the access lists, the role editor)."""
    assigned = RoleAssignment.objects.filter(not_ended(), group__in=groups).values("role_id")
    return grants_of_roles(assigned)


def member_assignments(member):
    """The assignments that give the account linked to ``member`` the
    grants of their role: to the member or to one of its groups, in force or
    starting later, of a role with grants."""
    return _assignments(Q(member=member) | Q(group__in=member.group.all()))


def account_assignments(user):
    """The assignments that give ``user`` the grants of their role, as
    :meth:`Grants.for_user` reads them: to the account, to its member or to
    one of the member's groups, in force or starting later, of a role with
    grants. Also for an inactive account, which holds them again once it is
    reactivated."""
    subjects = Q(user=user)
    member = getattr(user, "member", None)
    if member is not None:
        subjects |= Q(member=member) | Q(group__in=member.group.all())
    return _assignments(subjects)


def account_assignments_for(users):
    """:func:`account_assignments` for every one of ``users`` at once: the
    assignments that give any of them their role's grants, in one query.

    Lets a caller checking many accounts (``logindata.rights.group_exemption_refusal``)
    avoid one round of queries per account."""
    from members.models import Member

    users = list(users)
    member_ids = [
        member.pk for member in (getattr(u, "member", None) for u in users) if member is not None
    ]
    subjects = Q(user__in=users)
    if member_ids:
        groups = Member.group.through.objects.filter(member_id__in=member_ids).values("group_id")
        subjects |= Q(member_id__in=member_ids) | Q(group_id__in=groups)
    return _assignments(subjects)


def _assignments(subjects):
    return RoleAssignment.objects.filter(
        not_ended(), subjects, role__grants__isnull=False
    ).distinct()


def uncovered(held, grants):
    """The pairs of ``grants`` that ``held`` (:class:`Grants`) does not cover."""
    return [(name, grant) for name, grant in grants if not held.covers(name, grant)]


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


def not_held_rights(missing):
    """The grants of ``missing`` (:func:`uncovered`) for a refusal, sorted."""
    return ", ".join(sorted({describe(name, grant) for name, grant in missing}))


def not_held(missing):
    """The refusal naming the grants of ``missing`` (:func:`uncovered`)."""
    return NOT_HELD % {"rights": not_held_rights(missing)}


def covered_until(user, grants, held=None, cache=None):
    """The last day ``user`` covers every one of ``grants``, by the role
    assignments in force today and those starting later; ``None`` if it
    covers them without an end. Only the day after an assignment ends can
    take cover away, so those are the days checked, in order.

    ``held`` is ``user``'s ``Grants`` of today, if the caller already has it
    (:meth:`Grants.for_user`); computed here otherwise. ``cache``, a ``dict``
    the caller keeps across calls, remembers the ``Grants`` of a day once
    computed for it, since a caller checking several roles or several
    accounts of the same actor runs into the same days again."""
    held = held if held is not None else Grants.for_user(user)
    if held.superuser:
        return None
    subjects = Q(user=user)
    member = held.member
    if member is not None:
        subjects |= Q(member=member) | Q(group__in=member.group.all())
    ends = (
        RoleAssignment.objects.filter(subjects, valid_to__gte=timezone.localdate())
        .order_by("valid_to")
        .values_list("valid_to", flat=True)
        .distinct()
    )
    for end in ends:
        after = end + datetime.timedelta(days=1)
        if cache is not None:
            if after not in cache:
                cache[after] = Grants.for_user(user, after)
            after_grants = cache[after]
        else:
            after_grants = Grants.for_user(user, after)
        if uncovered(after_grants, grants):
            return end
    return None


def ends_by(end, until):
    """Whether an assignment ending ``end`` ends no later than ``until``
    (``None``: without an end)."""
    return until is None or (end is not None and end <= until)


def outlasting(user, assignments, grants=None, held=None, cache=None):
    """``(assignment, until)`` for each of ``assignments`` that ends later
    than ``user`` covers the grants of its role, or ``grants`` if given
    (:func:`covered_until`), as a new assignment of them may not.

    ``held`` and ``cache`` are passed on to :func:`covered_until`, on top of
    the deduplication by role id this already does."""
    found, untils = [], {}
    for assignment in assignments:
        if assignment.role_id not in untils:
            wanted = grants if grants is not None else grants_of_roles([assignment.role_id])
            untils[assignment.role_id] = covered_until(user, wanted, held=held, cache=cache)
        until = untils[assignment.role_id]
        if not ends_by(assignment.valid_to, until):
            found.append((assignment, until))
    return found
