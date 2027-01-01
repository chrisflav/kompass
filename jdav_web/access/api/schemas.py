"""What the API says about the caller's own grants (``GET /members/me``)."""

from datetime import date as Date
from enum import StrEnum

from ninja import Schema

from .. import capabilities
from ..scopes import Scope

#: Every capability's name, as an enum: the client's checks are typed by it.
CapabilityName = StrEnum("CapabilityName", {name: name for name in capabilities.REGISTRY})


class ScopeOut(Schema):
    """One scope a capability is held at. ``groups`` lists the member groups
    a ``groups`` scope names, and is empty for every other scope."""

    scope: Scope
    groups: list[int] = []


class LeadsOut(Schema):
    """The groups and excursions the caller's member leads today: what the
    scopes ``led_groups`` and ``led_excursions`` reach. Empty without a member."""

    groups: list[int] = []
    excursions: list[int] = []


#: Every capability the caller holds, with its scopes. A capability without
#: scopes is held at ``all``; one the caller does not hold is absent.
GrantsOut = dict[CapabilityName, list[ScopeOut]]

GRANTS_DESCRIPTION = (
    "Every capability the caller holds (``access/capabilities.py``), with the "
    'scopes it holds it at, e.g. ``{"members.view": [{"scope": "led_groups", '
    '"groups": []}, {"scope": "groups", "groups": [17]}]}``. A capability '
    "without scopes is held at ``all``; ``list`` includes what ``view`` grants. "
    "A superuser holds every capability at ``all`` except ``kompass.use``."
)


def grants_out(grants):
    """``Grants.held()`` as :data:`GrantsOut`, in a fixed order."""
    return {
        name: [
            {"scope": grant.scope, "groups": sorted(grant.group_ids)}
            for grant in sorted(held, key=lambda g: (g.scope.value, sorted(g.group_ids)))
        ]
        for name, held in grants.held().items()
    }


def leads_out(grants):
    return {
        "groups": sorted(grants.led_group_ids),
        "excursions": sorted(grants.led_excursion_ids),
    }


# --- the role editor ---------------------------------------------------------


class ScopeChoice(Schema):
    scope: Scope
    label: str


class CapabilityOut(Schema):
    """One capability of the registry, as the role editor shows it. ``scopes``
    is empty for a capability without scopes."""

    name: CapabilityName
    label: str
    section: str
    scopes: list[Scope]


class CapabilitySection(Schema):
    key: str
    label: str


class TemplateOut(Schema):
    """A built-in role (``access/role_templates.py``) a role can start from."""

    key: str
    name: str
    description: str
    grants: list["GrantIn"]


class RegistryOut(Schema):
    """What the editor offers: the capabilities, the scopes, the templates,
    and every member group, which a ``groups`` scope may name."""

    capabilities: list[CapabilityOut]
    sections: list[CapabilitySection]
    scopes: list[ScopeChoice]
    templates: list[TemplateOut]
    groups: list["GroupRef"]


class GrantIn(Schema):
    """A capability with its scope (empty for one without scopes) and, for
    ``groups``, the groups it names."""

    capability: str
    scope: Scope | None = None
    groups: list[int] = []


class GroupRef(Schema):
    id: int
    name: str


TemplateOut.model_rebuild()
RegistryOut.model_rebuild()


class GrantOut(Schema):
    capability: str
    scope: Scope | None = None
    groups: list[GroupRef] = []


class SubjectOut(Schema):
    """Who holds an assignment: an account, a member or a member group."""

    kind: str  # "user", "member" or "group"
    id: int
    name: str


class AssignmentPermissions(Schema):
    change: bool = False
    delete: bool = False


class AssignmentOut(Schema):
    id: int
    subject: SubjectOut
    valid_from: Date
    valid_to: Date | None = None
    #: In force today.
    active: bool
    source: str
    comment: str
    permissions: AssignmentPermissions


class RolePermissions(Schema):
    """What the caller may do with the role: ``change`` and ``delete`` it
    (made in Kompass, every grant covered), ``assign`` it."""

    change: bool = False
    delete: bool = False
    assign: bool = False


class RoleBrief(Schema):
    id: int
    name: str
    description: str
    #: Made by the import from the old tables, and kept in step with them.
    imported: bool
    #: ``"staff"`` for the base role (every account with Kompass access),
    #: ``"everyone"`` for the role of the relations, otherwise null.
    held_by: str | None = None
    key: str | None = None
    assign_on_signup: bool
    oidc_groups: list[str]
    grant_count: int
    #: The assignments in force today.
    holder_count: int


class RoleOut(RoleBrief):
    grants: list[GrantOut]
    assignments: list[AssignmentOut]
    permissions: RolePermissions


class RoleIn(Schema):
    name: str
    description: str = ""
    grants: list[GrantIn] = []


class RolePatch(Schema):
    name: str | None = None
    description: str | None = None
    grants: list[GrantIn] | None = None


class AssignmentIn(Schema):
    """Exactly one of ``user_id``, ``member_id`` and ``group_id``. From today
    and without an end unless given."""

    user_id: int | None = None
    member_id: int | None = None
    group_id: int | None = None
    valid_from: Date | None = None
    valid_to: Date | None = None
    comment: str = ""


class AssignmentPatch(Schema):
    valid_from: Date | None = None
    valid_to: Date | None = None
    comment: str | None = None


class SubjectsOut(Schema):
    """The accounts, members and member groups a role can be assigned to."""

    users: list[SubjectOut]
    members: list[SubjectOut]
    groups: list[SubjectOut]
