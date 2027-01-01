"""Writing the member access lists (``PermissionMember``, ``PermissionGroup``).

A level of an access list on a group grants the capabilities of
``access.importer.ACL_LEVELS`` on that group's members and registrations. As
in the permission-group editor (``logindata.rights.missing_permissions``), a
caller may add only what it holds itself: a group is added to a level only if
the caller holds each of the level's capabilities at a scope covering that
group (``all``, or ``groups(…)`` naming it; ``access.scopes.covers``). Taking
entries away needs no such right.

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

from .schemas import ACL_M2M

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
    grants = Grants.for_request(request)
    missing = []
    for level, names in ACL_LEVELS.items():
        ids = data.get(f"{level}_group_ids")
        if ids is None:
            continue
        added = set(ids)
        if row.pk is not None:
            added -= set(getattr(row, f"{level}_groups").values_list("pk", flat=True))
        for pk in sorted(added):
            wanted = ScopeGrant(Scope.GROUPS, frozenset({pk}))
            missing += [(name, pk) for name in names if not grants.covers(name, wanted)]
    if missing:
        groups = dict(
            Group.objects.filter(pk__in={pk for _n, pk in missing}).values_list("pk", "name")
        )
        raise Forbidden(
            NOT_HELD
            % {
                "rights": ", ".join(
                    _("%(capability)s on group %(group)s")
                    % {"capability": name, "group": groups.get(pk, pk)}
                    for name, pk in missing
                )
            }
        )
    if row.pk is None:
        row.full_clean()
        row.save()
    return set_relations(row, data, ACL_M2M)
