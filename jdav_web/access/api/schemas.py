"""What the API says about the caller's own grants (``GET /members/me``)."""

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
    "scopes it holds it at, e.g. ``{\"members.view\": [{\"scope\": \"led_groups\", "
    "\"groups\": []}, {\"scope\": \"groups\", \"groups\": [17]}]}``. A capability "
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
