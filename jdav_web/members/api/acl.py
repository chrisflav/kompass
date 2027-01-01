"""Writing the member access lists (``PermissionMember``, ``PermissionGroup``).

A level of an access list on a group grants the capabilities of
``access.importer.ACL_LEVELS`` on that group's members and registrations. As
in the permission-group editor (``logindata.rights.missing_permissions``), a
caller may add only what it holds itself: a group is added to a level only if
the caller holds each of the level's capabilities at a scope covering that
group (``all``, or ``groups(…)`` naming it; ``access.scopes.covers``). Taking
entries away needs no such right. Adding a member to a group hands it the
rights of the group's access list, so that is checked by the same rule
(:func:`missing_rights`, used by ``guards.check_rights_groups``).

The lists can no longer name single members (``*_member_ids``, decision D4):
a payload adding one is refused (422).
"""

from access.importer import ACL_LEVELS
from access.policy import Grants
from access.scopes import Scope
from access.scopes import ScopeGrant
from contrib.api.perms import Forbidden
from contrib.api.perms import set_relations
from django.core.exceptions import ValidationError
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from members.models import Group
from members.models import PermissionGroup

#: The payload keys of an ACL row's grantee sets, with their M2M accessors.
ACL_M2M = {
    f"{verb}_{kind}_ids": f"{verb}_{kind}s"
    for kind in ("member", "group")
    for verb in ("list", "view", "change", "delete")
}

MEMBERS_REFUSED = gettext_lazy(
    "Access lists can no longer name single members; name a group with the member instead."
)
NOT_HELD = gettext_lazy("You cannot grant rights you do not hold yourself: %(rights)s")


def set_acl(request, row, data):
    """Check ``data`` (an ``AclGrantsIn`` payload) against the caller's rights,
    then save ``row`` if it is new and set the lists ``data`` supplies."""
    named = {}
    for key, accessor in ACL_M2M.items():
        if key.endswith("_member_ids") and data.get(key):
            stored = set()
            if row.pk is not None:
                stored = set(getattr(row, accessor).values_list("pk", flat=True))
            # Sending back what a row of an older version stores changes nothing.
            if set(data[key]) - stored:
                named[key] = [str(MEMBERS_REFUSED)]
    if named:
        raise ValidationError(named)
    targets = {}
    for level in ACL_LEVELS:
        ids = data.get(f"{level}_group_ids")
        if ids is None:
            continue
        targets[level] = set(ids)
        if row.pk is not None:
            targets[level] -= set(getattr(row, f"{level}_groups").values_list("pk", flat=True))
    missing = missing_rights(Grants.for_request(request), targets)
    if missing:
        raise Forbidden(not_held(missing))
    if row.pk is None:
        row.full_clean()
        row.save()
    return set_relations(row, data, ACL_M2M)


def granted_targets(groups):
    """``{level: group ids}``: the groups on whose members the access lists
    of ``groups`` grant each level of ``ACL_LEVELS``."""
    rows = PermissionGroup.objects.filter(group__in=groups)
    return {
        level: set(
            rows.filter(**{f"{level}_groups__isnull": False}).values_list(
                f"{level}_groups", flat=True
            )
        )
        for level in ACL_LEVELS
    }


def missing_rights(grants, targets):
    """The ``(capability, group id)`` pairs that ``grants`` may not hand out
    when granting each level of ``targets`` (``{level: group ids}``) on its
    groups: those of the level's capabilities not held at a scope covering the
    group."""
    missing = []
    for level, ids in targets.items():
        for pk in sorted(ids):
            wanted = ScopeGrant(Scope.GROUPS, frozenset({pk}))
            missing += [(name, pk) for name in ACL_LEVELS[level] if not grants.covers(name, wanted)]
    return missing


def not_held(missing):
    """The refusal naming the rights of ``missing`` (:func:`missing_rights`)."""
    groups = dict(Group.objects.filter(pk__in={pk for _n, pk in missing}).values_list("pk", "name"))
    return NOT_HELD % {
        "rights": ", ".join(
            _("%(capability)s on group %(group)s")
            % {"capability": name, "group": groups.get(pk, pk)}
            for name, pk in missing
        )
    }
