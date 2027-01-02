"""The import of today's grants into roles (section 3.1 of the permission redesign).

:func:`plan` reads the old tables and says which roles and role assignments
they become:

* every permission group (``auth.Group``) a role of the same name, assigned to
  its accounts; the one named "Standard" is assigned on sign-up;
* every account's own permissions (``user_permissions``) a personal role, or
  the role of a permission group with exactly the same grants;
* for every account that holds the codenames of a merged capability only
  across several of its permission groups and its own permissions, together
  but in none of them alone, a role "Combined rights" with that capability,
  assigned to the account (Django adds up an account's permissions, so today
  the account has the capability's rights);
* every member access list (``PermissionGroup``, ``PermissionMember``) a role
  assigned to the member group or the member it belongs to, with its levels
  as ``groups(…)`` grants on members and registrations;
* the base role "Kompass" (``kompass.use``), which every account with Kompass
  access (``is_staff``) holds without an assignment, and the role with the
  rights that come from the relations today (oneself, what one created, what
  one leads), which every account holds;
* every finance role (``finance.RoleAssignment.role``) a role with that
  ``key`` and no grants, with one assignment per row, dates included.

:func:`compare` then computes every account's rights twice, from the old
tables as today's code reads them and from the planned roles, and lists what
each account would lose and gain. :func:`run` writes the plan only if no
account loses anything and no codename the mapping doesn't know is granted;
otherwise it raises :class:`ImportRefused` with the comparison and writes
nothing. A right gained (a widening) is listed and doesn't stop the import.
A capability that merges several codenames is granted only to an account that
holds all of them, counting all its permission groups and its own permissions
together as Django does (:func:`translate`, :func:`combined`). Holding only part
of one is a loss, not a widening.

Every role and assignment the import writes has an ``origin`` naming what it
was made from, and the assignments ``source=migration``. A re-run updates
exactly those rows and leaves roles and assignments made in Kompass alone.
Nothing old is changed or deleted.

Rights are compared as strings:

* ``"members.view_global_member"``: a codename with an effect in the API,
  held directly or through a group. After the import, an account holds it if
  it holds every capability the codename maps to at its widest scope.
* ``"members.view@groups(17)"``: a member access list level on the members of
  group 17, as the capabilities it maps to.
* ``"members.view@members(4)"``: one on member 4. No scope names single members
  any more (decision D4), so such a right can only be lost.
* ``"statements.view@own"`` and the other relation rights of the base role,
  and ``"kompass.use"``: what ``is_staff`` gives today.

The finance roles are compared per row, by member and dates.
"""

import logging
import re
from collections import defaultdict
from dataclasses import dataclass
from dataclasses import field

from django.apps import apps as global_apps
from django.db import transaction
from django.db.models import Q
from django.utils import translation
from django.utils.translation import gettext as _
from logindata.models import SIGNUP_GROUP

from . import capabilities
from .mapping import classify
from .mapping import MAPPING
from .mapping import NO_EFFECT
from .models import BASE_ROLE
from .models import RELATIONS_ROLE
from .role_templates import BY_KEY
from .scopes import Scope

logger = logging.getLogger("kompass.access")

MIGRATION = "migration"

#: What each level of a member access list becomes (3.1, step 3): the member
#: rule decides about registrations too today, so each level counts twice.
ACL_LEVELS = {
    "list": ("members.list",),
    "view": ("members.view", "registrations.view"),
    "change": ("members.edit", "registrations.manage"),
    "delete": ("members.delete", "registrations.delete"),
}
ACL_FIELDS = [(level, target) for level in ACL_LEVELS for target in ("groups", "members")]

#: The rights of the relations: the template "Kompass" but ``kompass.use``,
#: and for parity ``members.delete`` on oneself, which today's rule allows (D9
#: takes it away later, as a role edit).
RELATION_GRANTS = tuple(g for g in BY_KEY["kompass"].grants if g[0] != "kompass.use") + (
    ("members.delete", Scope.SELF.value),
)


@dataclass(frozen=True, order=True)
class GrantSpec:
    capability: str
    scope: str = ""
    groups: frozenset = frozenset()

    def __str__(self):
        if self.scope == Scope.GROUPS:
            return "{}@groups({})".format(self.capability, ",".join(map(str, sorted(self.groups))))
        return f"{self.capability}@{self.scope}" if self.scope else self.capability


@dataclass
class RoleSpec:
    origin: str
    name: str
    grants: frozenset
    key: str | None = None
    assign_on_signup: bool = False
    description: str = ""


@dataclass(frozen=True)
class AssignmentSpec:
    origin: str
    role: str  # the role's origin
    user: int | None = None
    group: int | None = None
    member: int | None = None
    valid_from: object = None
    valid_to: object = None
    comment: str = ""


@dataclass
class Plan:
    roles: dict = field(default_factory=dict)  # origin -> RoleSpec
    assignments: dict = field(default_factory=dict)  # origin -> AssignmentSpec
    #: account id -> the grants of its role "Combined rights" (:func:`combined`)
    combined: dict = field(default_factory=dict)


class ImportRefused(Exception):
    """The import would take a right away or meets an unknown codename."""

    def __init__(self, comparison):
        super().__init__(comparison.text())
        self.comparison = comparison


def full_scope(name):
    """The grants of ``name`` at its widest: ``all``, or every scope it takes
    where it has no ``all`` (``statements.create``), or none for a capability
    without scopes."""
    capability = capabilities.get(name)
    if not capability.scoped:
        return {GrantSpec(name)}
    if Scope.ALL in capability.scopes:
        return {GrantSpec(name, Scope.ALL.value)}
    return {GrantSpec(name, scope.value) for scope in capability.scopes}


def _sources():
    """The codenames with an effect that feed each capability."""
    sources = defaultdict(set)
    for codename, names in MAPPING.items():
        if codename not in NO_EFFECT:
            for name in names:
                sources[name].add(codename)
    return sources


SOURCES = _sources()


def translate(codenames):
    """The grants ``codenames`` become. Codenames without an effect in the API
    (dropped, or mapped but :data:`NO_EFFECT`) and unknown ones become none.

    A capability fed by several codenames (a merge) is granted only to a
    holder of every one of them. A holder of part of one doesn't get it, and
    the comparison lists the codenames held as lost: the import refuses until
    the operator grants the rest or takes the part away.
    """
    held = {code for code in codenames if code not in NO_EFFECT}
    return frozenset(
        grant for name, sources in SOURCES.items() if sources <= held for grant in full_scope(name)
    )


def combined(snapshot, user_id):
    """The grants account ``user_id`` holds only by adding up its permission
    groups and its own permissions: a merged capability whose codenames no
    single one of them holds all of, but all of them together do. A set
    incomplete even together grants nothing (:func:`translate`)."""
    parts = [snapshot.group_perms[pk] for pk in snapshot.user_groups.get(user_id, ())]
    parts.append(snapshot.direct.get(user_id, set()))
    separately = frozenset().union(*(translate(perms) for perms in parts))
    return translate(snapshot.effective(user_id)) - separately


def _codename(app_label, name):
    return f"{app_label}.{name}"


class Snapshot:
    """The old tables, read once."""

    def __init__(self, apps=global_apps):
        User = apps.get_model("auth", "User")
        AuthGroup = apps.get_model("auth", "Group")
        Member = apps.get_model("members", "Member")
        self.users = {
            pk: {"username": username, "staff": staff}
            for pk, username, staff in User._base_manager.values_list("pk", "username", "is_staff")
        }
        self.group_names = dict(AuthGroup._base_manager.values_list("pk", "name"))
        # The database's own comparison, not Python's: on MariaDB it ignores case and
        # trailing spaces, as the sign-up lookup (``initial_user_setup``) does.
        self.signup_group_ids = set(
            AuthGroup._base_manager.filter(name=SIGNUP_GROUP).values_list("pk", flat=True)
        )
        self.group_perms = {pk: set() for pk in self.group_names}
        for group_id, app, name in AuthGroup.permissions.through.objects.values_list(
            "group_id", "permission__content_type__app_label", "permission__codename"
        ):
            self.group_perms[group_id].add(_codename(app, name))
        self.direct = defaultdict(set)
        for user_id, app, name in User.user_permissions.through.objects.values_list(
            "user_id", "permission__content_type__app_label", "permission__codename"
        ):
            self.direct[user_id].add(_codename(app, name))
        self.user_groups = defaultdict(set)
        for user_id, group_id in User.groups.through.objects.values_list("user_id", "group_id"):
            self.user_groups[user_id].add(group_id)
        self.member_of_user = {
            user_id: pk
            for pk, user_id in Member._base_manager.filter(user__isnull=False).values_list(
                "pk", "user_id"
            )
        }
        self.member_groups = defaultdict(set)
        for member_id, group_id in Member.group.through.objects.values_list(
            "member_id", "group_id"
        ):
            self.member_groups[member_id].add(group_id)
        self.member_group_names = dict(
            apps.get_model("members", "Group")._base_manager.values_list("pk", "name")
        )
        self.acl_group = self._acl(apps.get_model("members", "PermissionGroup"), "group_id")
        self.acl_member = self._acl(apps.get_model("members", "PermissionMember"), "member_id")
        RoleAssignment = apps.get_model("finance", "RoleAssignment")
        self.finance_roles = list(
            RoleAssignment._base_manager.order_by("role", "valid_from", "pk").values_list(
                "pk", "role", "member_id", "valid_from", "valid_to", "comment"
            )
        )

    @staticmethod
    def _acl(model, owner):
        """``{row id: (owner id, {(level, target): {ids}})}``."""
        rows = {
            pk: (owner_id, defaultdict(set))
            for pk, owner_id in model._base_manager.values_list("pk", owner)
        }
        for level, target in ACL_FIELDS:
            name = f"{level}_{target}"
            through = getattr(model, name).through
            source = f"{model._meta.model_name}_id"
            column = "member_id" if target == "members" else "group_id"
            for row_id, target_id in through.objects.values_list(source, column):
                rows[row_id][1][(level, target)].add(target_id)
        return rows

    def effective(self, user_id):
        perms = set(self.direct.get(user_id, ()))
        for group_id in self.user_groups.get(user_id, ()):
            perms |= self.group_perms[group_id]
        return perms


def plan(snapshot):
    """The roles and assignments ``snapshot`` becomes."""
    result = Plan()
    with translation.override(_language()):
        _plan(snapshot, result)
    return result


def _language():
    from django.conf import settings

    return settings.LANGUAGE_CODE


def _plan(snapshot, result):
    roles, assignments = result.roles, result.assignments

    def role(spec):
        roles[spec.origin] = spec
        return spec.origin

    def assignment(spec):
        assignments[spec.origin] = spec

    by_grants = {}
    for group_id, name in sorted(snapshot.group_names.items()):
        grants = translate(snapshot.group_perms[group_id])
        origin = role(
            RoleSpec(
                f"auth.group:{group_id}",
                name,
                grants,
                assign_on_signup=group_id in snapshot.signup_group_ids,
                description=_("Made from the permission group of the same name."),
            )
        )
        by_grants.setdefault(grants, origin)
    for user_id, group_ids in sorted(snapshot.user_groups.items()):
        for group_id in sorted(group_ids):
            assignment(
                AssignmentSpec(
                    f"auth.group:{group_id}:user:{user_id}", f"auth.group:{group_id}", user=user_id
                )
            )

    for user_id, perms in sorted(snapshot.direct.items()):
        grants = translate(perms)
        if not grants:
            continue
        origin = by_grants.get(grants)
        if origin is None:
            origin = role(
                RoleSpec(
                    f"auth.user:{user_id}",
                    _("Individual rights of {user}").format(
                        user=snapshot.users[user_id]["username"]
                    ),
                    grants,
                    description=_("Made from the permissions given to this account directly."),
                )
            )
        assignment(AssignmentSpec(f"auth.user:{user_id}", origin, user=user_id))

    for user_id in sorted(set(snapshot.user_groups) | set(snapshot.direct)):
        grants = combined(snapshot, user_id)
        if not grants:
            continue
        result.combined[user_id] = grants
        origin = role(
            RoleSpec(
                f"auth.user:{user_id}:combined",
                _("Combined rights of {user}").format(user=snapshot.users[user_id]["username"]),
                grants,
                description=_(
                    "Made from permissions this account holds only across several permission "
                    "groups and its own permissions together."
                ),
            )
        )
        assignment(AssignmentSpec(origin, origin, user=user_id))

    for row_id, (group_id, fields) in sorted(snapshot.acl_group.items()):
        grants = _acl_grants(fields)
        if grants:
            origin = role(
                RoleSpec(
                    f"members.permissiongroup:{row_id}",
                    _("Access list of the group {group}").format(
                        group=snapshot.member_group_names[group_id]
                    ),
                    grants,
                    description=_("Made from the access list of a member group."),
                )
            )
            assignment(AssignmentSpec(origin, origin, group=group_id))
    for row_id, (member_id, fields) in sorted(snapshot.acl_member.items()):
        grants = _acl_grants(fields)
        if grants:
            origin = role(
                RoleSpec(
                    f"members.permissionmember:{row_id}",
                    _("Access list of member {member}").format(member=member_id),
                    grants,
                    description=_("Made from the access list of a member."),
                )
            )
            # To the member: a member without an account holds it once one is
            # linked, as the access list does today.
            assignment(AssignmentSpec(origin, origin, member=member_id))

    role(
        RoleSpec(
            BASE_ROLE,
            _("Kompass"),
            frozenset({GrantSpec("kompass.use")}),
            description=_("Using Kompass. Held by every account with Kompass access."),
        )
    )
    role(
        RoleSpec(
            RELATIONS_ROLE,
            _("Own and led records"),
            frozenset(GrantSpec(name, scope) for name, scope in RELATION_GRANTS),
            description=_(
                "One's own record, and what one created or leads. Held by every account."
            ),
        )
    )
    for row_id, key, member_id, valid_from, valid_to, comment in snapshot.finance_roles:
        origin = f"finance.role:{key}"
        if origin not in roles:
            role(
                RoleSpec(
                    origin,
                    _("Finance role {key}").format(key=key),
                    frozenset(),
                    key=key,
                    description=_("The finance rules route by the holders of this role."),
                )
            )
        assignment(
            AssignmentSpec(
                f"finance.roleassignment:{row_id}",
                origin,
                member=member_id,
                valid_from=valid_from,
                valid_to=valid_to,
                comment=comment,
            )
        )


def _acl_grants(fields):
    grants = set()
    for (level, target), ids in fields.items():
        if target == "groups" and ids:
            grants |= {
                GrantSpec(name, Scope.GROUPS.value, frozenset(ids)) for name in ACL_LEVELS[level]
            }
    return frozenset(grants)


# --- the comparison -----------------------------------------------------------


def _implied(grants):
    """``grants`` and the grants they imply (``view`` implies ``list``)."""
    result = set(grants)
    for capability in capabilities.CAPABILITIES:
        for grant in grants:
            if grant.capability in capability.implied_by:
                result.add(GrantSpec(capability.name, grant.scope, grant.groups))
    return result


def _scoped_rights(grants):
    """The rights strings of ``grants`` at the scopes that aren't ``all``: one
    per named group, so that two lists naming different groups compare."""
    rights = set()
    for grant in grants:
        if grant.scope == Scope.GROUPS:
            rights |= {f"{grant.capability}@groups({pk})" for pk in grant.groups}
        elif grant.scope and grant.scope != Scope.ALL:
            if grant not in full_scope(grant.capability):
                rights.add(str(grant))
    return rights


def _codename_rights(grants):
    held = {grant for grant in grants if not grant.groups}
    return {
        codename
        for codename, names in MAPPING.items()
        if codename not in NO_EFFECT and all(full_scope(name) <= held for name in names)
    }


def before(snapshot, user_id):
    """The rights of account ``user_id`` as today's code reads them."""
    rights = set()
    codenames = snapshot.effective(user_id)
    rights |= {
        code for code in codenames if code not in NO_EFFECT and classify(code)[0] == "mapped"
    }
    member_id = snapshot.member_of_user.get(user_id)
    if member_id is not None:
        rows = [fields for owner, fields in snapshot.acl_member.values() if owner == member_id]
        groups = snapshot.member_groups.get(member_id, set())
        rows += [fields for owner, fields in snapshot.acl_group.values() if owner in groups]
        for fields in rows:
            for (level, target), ids in fields.items():
                for name in ACL_LEVELS[level]:
                    rights |= {f"{name}@{target}({pk})" for pk in ids}
    relations = {GrantSpec(name, scope) for name, scope in RELATION_GRANTS}
    rights |= _scoped_rights(_implied(relations))
    if snapshot.users[user_id]["staff"]:
        rights.add("kompass.use")
    return rights


def held_grants(the_plan, snapshot, user_id):
    """The grants account ``user_id`` holds through the planned assignments in
    force today (the finance roles grant nothing)."""
    member_id = snapshot.member_of_user.get(user_id)
    groups = snapshot.member_groups.get(member_id, set()) if member_id is not None else set()
    grants = set(the_plan.roles[RELATIONS_ROLE].grants)
    if snapshot.users[user_id]["staff"]:
        grants |= the_plan.roles[BASE_ROLE].grants
    for spec in the_plan.assignments.values():
        if spec.valid_to is not None:
            continue
        if (
            spec.user == user_id
            or (member_id is not None and spec.member == member_id)
            or (spec.group is not None and spec.group in groups)
        ):
            grants |= the_plan.roles[spec.role].grants
    return _implied(grants)


def after(the_plan, snapshot, user_id):
    """The rights of account ``user_id`` from the planned roles."""
    grants = held_grants(the_plan, snapshot, user_id)
    rights = _codename_rights(grants) | _scoped_rights(grants)
    if GrantSpec("kompass.use") in grants:
        rights.add("kompass.use")
    return rights


@dataclass
class Comparison:
    accounts: dict  # user id -> (before, after)
    unknown: dict  # codename -> [holders]
    dropped: dict  # codename -> [holders]
    finance_lost: list
    finance_gained: list
    usernames: dict = field(default_factory=dict)
    #: account id -> rights today's code derives in a way the comparison
    #: doesn't model, which the import doesn't carry over (see :func:`unchecked`)
    unchecked: dict = field(default_factory=dict)
    #: account id -> the grants of its role "Combined rights" (:func:`combined`)
    combined: dict = field(default_factory=dict)

    def lost(self):
        return {pk: sorted(old - new) for pk, (old, new) in self.accounts.items() if old - new}

    def gained(self):
        return {pk: sorted(new - old) for pk, (old, new) in self.accounts.items() if new - old}

    @property
    def refused(self):
        return bool(self.lost() or self.unknown or self.finance_lost)

    def text(self, names=False):
        def account(pk):
            name = f" ({self.usernames.get(pk)})" if names else ""
            return f"account {pk}{name}"

        lines = ["== Access import: rights before and after =="]
        lost, gained = self.lost(), self.gained()
        lines.append(
            "accounts: {}, losing a right: {}, gaining a right: {}".format(
                len(self.accounts), len(lost), len(gained)
            )
        )
        for pk, (old, new) in sorted(self.accounts.items()):
            if old or new:
                lines.append(f"  {account(pk)}: {len(old)} right(s) today, {len(new)} after")
        lines.append("")
        lines.append("== Lost (the import refuses while any remain) ==")
        for pk, rights in sorted(lost.items()):
            lines.append(f"  {account(pk)}: " + ", ".join(rights))
        for row in self.finance_lost:
            lines.append(f"  finance role {row}")
        if not lost and not self.finance_lost:
            lines.append("  none")
        lines.append("")
        lines.append("== Unknown codenames in use (the import refuses while any remain) ==")
        for code, holders in sorted(self.unknown.items()):
            lines.append(f"  {code}: " + ", ".join(holders))
        if not self.unknown:
            lines.append("  none")
        lines.append("")
        lines.append("== Combined across permission groups (imported as a role for the account) ==")
        for pk, grants in sorted(self.combined.items()):
            lines.append(f"  {account(pk)}: " + ", ".join(sorted(map(str, grants))))
        if not self.combined:
            lines.append("  none")
        lines.append("")
        lines.append("== Gained (widenings, imported) ==")
        for pk, rights in sorted(gained.items()):
            lines.append(f"  {account(pk)}: " + ", ".join(rights))
        for row in self.finance_gained:
            lines.append(f"  finance role {row}")
        if not gained and not self.finance_gained:
            lines.append("  none")
        lines.append("")
        lines.append("== Not compared: relation rights (not imported, not refused) ==")
        lines.append(
            "  The comparison covers codenames, the member access lists' rights on members"
        )
        lines.append(
            "  and registrations, and the relation rights (oneself, what one created or leads)"
        )
        lines.append(
            "  as one role for every account. It doesn't see what today's lists derive from"
        )
        lines.append("  those. Known: the training list no longer follows the member access lists;")
        lines.append(
            "  these accounts no longer list the trainings of the members of these groups:"
        )
        for pk, rights in sorted(self.unchecked.items()):
            lines.append(f"  {account(pk)}: " + ", ".join(rights))
        if not self.unchecked:
            lines.append("  none")
        lines.append("")
        lines.append("== Dropped codenames in use (no effect in the API, not imported) ==")
        for code, holders in sorted(self.dropped.items()):
            lines.append(f"  {code}: " + ", ".join(holders))
        if not self.dropped:
            lines.append("  none")
        lines.append("")
        lines.append("Result: " + ("REFUSED, nothing written" if self.refused else "ok"))
        return "\n".join(lines)


def unchecked(snapshot, user_id):
    """What account ``user_id`` loses that :func:`before` doesn't model: the
    training list follows the member list today, access lists included
    (``scope_queryset`` on ``member_acl_q("list")``), and ``trainings.list``
    has no access-list scope (intended difference X1). As
    ``trainings.list@groups(…)``, for an account without
    ``list_global_membertraining``."""
    if "members.list_global_membertraining" in snapshot.effective(user_id):
        return []
    member_id = snapshot.member_of_user.get(user_id)
    if member_id is None:
        return []
    groups = snapshot.member_groups.get(member_id, set())
    rows = [fields for owner, fields in snapshot.acl_member.values() if owner == member_id]
    rows += [fields for owner, fields in snapshot.acl_group.values() if owner in groups]
    listed = set()
    for fields in rows:
        listed |= fields.get(("list", "groups"), set())
    return [f"trainings.list@groups({pk})" for pk in sorted(listed)]


def compare(snapshot, the_plan):
    accounts = {
        pk: (before(snapshot, pk), after(the_plan, snapshot, pk)) for pk in sorted(snapshot.users)
    }
    unknown, dropped = defaultdict(list), defaultdict(list)
    holders = [
        (f'permission group {pk} "{snapshot.group_names[pk]}"', perms)
        for pk, perms in sorted(snapshot.group_perms.items())
    ]
    holders += [(f"account {pk}", perms) for pk, perms in sorted(snapshot.direct.items())]
    for holder, perms in holders:
        for code in sorted(perms):
            status = classify(code)[0]
            if status == "unknown":
                unknown[code].append(holder)
            elif status == "dropped":
                dropped[code].append(holder)
    old_rows = {
        (key, member, valid_from, valid_to)
        for _pk, key, member, valid_from, valid_to, _comment in snapshot.finance_roles
    }
    new_rows = {
        (the_plan.roles[spec.role].key, spec.member, spec.valid_from, spec.valid_to)
        for spec in the_plan.assignments.values()
        if the_plan.roles[spec.role].key
    }

    def rows(found):
        return [
            f"{key}: member {member}, {start} to {end or 'open'}"
            for key, member, start, end in sorted(found, key=str)
        ]

    return Comparison(
        accounts,
        dict(unknown),
        dict(dropped),
        rows(old_rows - new_rows),
        rows(new_rows - old_rows),
        usernames={pk: user["username"] for pk, user in snapshot.users.items()},
        unchecked={
            pk: rights for pk in sorted(snapshot.users) if (rights := unchecked(snapshot, pk))
        },
        combined=dict(the_plan.combined),
    )


# --- writing -----------------------------------------------------------------


def apply(the_plan, apps=global_apps):
    """Make the roles and assignments with an origin exactly ``the_plan``."""
    Role = apps.get_model("access", "Role")
    Grant = apps.get_model("access", "Grant")
    RoleAssignment = apps.get_model("access", "RoleAssignment")
    with transaction.atomic():
        existing = {role.origin: role for role in Role.objects.exclude(origin="")}
        Role.objects.filter(origin__in=set(existing) - set(the_plan.roles)).delete()
        roles = _apply_roles(Role, Grant, the_plan.roles, existing)
        current = {row.origin: row for row in RoleAssignment.objects.filter(source=MIGRATION)}
        RoleAssignment.objects.filter(
            source=MIGRATION, origin__in=set(current) - set(the_plan.assignments)
        ).delete()
        for origin, spec in the_plan.assignments.items():
            values = {
                "role_id": roles[spec.role].pk,
                "user_id": spec.user,
                "group_id": spec.group,
                "member_id": spec.member,
                "valid_to": spec.valid_to,
                "comment": spec.comment,
            }
            if spec.valid_from is not None:
                values["valid_from"] = spec.valid_from
            row = current.get(origin)
            if row is None:
                RoleAssignment.objects.create(origin=origin, source=MIGRATION, **values)
            elif any(getattr(row, k) != v for k, v in values.items()):
                for k, v in values.items():
                    setattr(row, k, v)
                row.save()


def _apply_roles(Role, Grant, specs, existing):
    """Make the roles of ``specs`` (``existing``: the imported roles by
    origin), each named its own name, unless a role made in Kompass or
    another role of the plan has it, and then the first free of
    "name (Import)", "name (Import 2)", ….

    Whether a name is free is asked of the database, which compares names
    with the column's collation (on MariaDB regardless of case, accents and
    trailing spaces): two names that differ in Python may still be the same
    name there. So the roles are saved one by one, those keeping their own
    name first, and an imported role not yet saved that has the name taken
    moves out of the way (``~origin``) until its turn. The role editor keeps
    the fallback names and ``~…`` for the import
    (``access.api.guards.RESERVED_NAME``), but a role made before may have
    one, so none of them is assumed free.

    A name longer than the column takes is cut to fit (:func:`_fit`), the
    fallback's suffix kept whole; two names cut to the same one are told
    apart like any other names that clash.

    A role that already holds its name keeps it: those are saved before the
    others, so a newcomer with the same name (a new permission group called
    like the base role) is the one that falls back. So does a role that holds
    one of its fallback names while its own name is still taken: a newcomer
    named like that fallback falls back instead of renaming it."""
    saved, roles = set(), {}
    limit = Role._meta.get_field("name").max_length
    own = {origin: _fit(spec.name, limit) for origin, spec in specs.items()}

    def taken(name, role):
        others = Role.objects.filter(name=name).exclude(pk=getattr(role, "pk", None))
        return others.filter(Q(origin="") | Q(pk__in=saved)).exists()

    def save(origin, name):
        spec, role = specs[origin], existing.get(origin)
        blocking = Role.objects.filter(name=name).exclude(origin="").exclude(origin=origin)
        for other in blocking.exclude(pk__in=saved):
            other.name = _fit(f"~{other.origin}", limit)
            other.save(update_fields=["name"])
            if other.origin in existing:
                existing[other.origin].name = other.name
        values = {
            "name": name,
            "key": spec.key,
            "assign_on_signup": spec.assign_on_signup,
            "description": spec.description,
        }
        if role is None:
            role = Role.objects.create(origin=origin, **values)
        elif any(getattr(role, k) != v for k, v in values.items()):
            for k, v in values.items():
                setattr(role, k, v)
            role.save()
        saved.add(role.pk)
        roles[origin] = role
        _set_grants(Grant, role, spec.grants)

    def fallback(origin, count):
        suffix = " (Import)" if count == 1 else f" (Import {count})"
        return _fit(specs[origin].name, limit, suffix)

    def held_fallback(origin):
        """The fallback name the role of ``origin`` holds, or ``None``."""
        role = existing.get(origin)
        found = role and _FALLBACK.search(role.name)
        if not found:
            return None
        count = int(found.group(1) or 1)
        return role.name if role.name == fallback(origin, count) else None

    def holds_its_name(origin):
        role = existing.get(origin)
        return role is not None and role.name == own[origin]

    def save_own(origins):
        for origin in origins:
            if taken(own[origin], existing.get(origin)):
                clashing.append(origin)
            else:
                save(origin, own[origin])

    holding = sorted(o for o in specs if holds_its_name(o))
    keeping = sorted(o for o in specs if o not in holding and held_fallback(o))
    clashing, rest = [], sorted(set(specs) - set(holding) - set(keeping))
    save_own(holding)
    for origin in keeping:
        role, kept = existing.get(origin), held_fallback(origin)
        if taken(own[origin], role) and not taken(kept, role):
            save(origin, kept)
        else:
            rest.append(origin)
    save_own(sorted(rest))
    for origin in clashing:
        role, count = existing.get(origin), 1
        while taken(fallback(origin, count), role):
            count += 1
        save(origin, fallback(origin, count))
    return roles


#: The suffix of a fallback name: "(Import)", "(Import 2)", ….
_FALLBACK = re.compile(r" \(Import(?: ([2-9]|[1-9][0-9]+))?\)$")


def _fit(name, limit, suffix=""):
    """``name`` and ``suffix``, at most ``limit`` characters: a name too long
    is cut, and ends in "…" before the suffix."""
    if len(name) + len(suffix) <= limit:
        return name + suffix
    return name[: limit - len(suffix) - 1].rstrip() + "…" + suffix


def _set_grants(Grant, role, wanted):
    rows = list(Grant.objects.filter(role=role).prefetch_related("groups"))
    have = {
        GrantSpec(row.capability, row.scope, frozenset(g.pk for g in row.groups.all())): row
        for row in rows
    }
    for spec, row in have.items():
        if spec not in wanted:
            row.delete()
    for spec in sorted(wanted - set(have)):
        row = Grant.objects.create(role=role, capability=spec.capability, scope=spec.scope)
        if spec.groups:
            row.groups.set(sorted(spec.groups))


def run(apps=global_apps, dry_run=False, strict=True):
    """Compare, and unless ``dry_run``, write. Strict: refuse (and write
    nothing) if an account would lose a right or an unknown codename is
    granted. Returns the :class:`Comparison`.

    A run that writes reads and writes in one transaction, and first locks
    the base role's row: two edits of the old tables at the same time
    (:mod:`access.sync`) import one after the other, the second from a
    snapshot that includes the first, instead of the later write putting back
    a plan made before the other edit. Before the first import there is no
    row to lock; that import is the migration's, which runs alone."""
    if dry_run:
        snapshot = Snapshot(apps)
        return compare(snapshot, plan(snapshot))
    with transaction.atomic():
        Role = apps.get_model("access", "Role")
        list(Role.objects.select_for_update().filter(origin=BASE_ROLE).values_list("pk"))
        snapshot = Snapshot(apps)
        the_plan = plan(snapshot)
        comparison = compare(snapshot, the_plan)
        if comparison.refused:
            if strict:
                raise ImportRefused(comparison)
            logger.warning("access import: rights lost or unknown codenames\n%s", comparison.text())
        apply(the_plan, apps)
    return comparison
