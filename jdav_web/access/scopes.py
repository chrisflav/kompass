"""Which objects a scoped capability reaches.

A scope is one of a fixed set of kinds, each computed from domain data (who
leads which group or excursion, who created what, who is in which group) at
the time of the check. Nothing derived from them is stored.

Scopes are not a chain. The only order between them is the one the escalation
check needs (:func:`covers`): ``all`` covers every scope, ``groups(A)`` covers
``groups(B)`` if ``A ⊇ B``, and every other scope covers only itself.

There is no scope naming single members: the member access lists'
``*_members`` fields it would have replaced were not used on the production
databases (decision D4), so it was dropped.
"""

from dataclasses import dataclass
from dataclasses import field

from django.db import models
from django.utils.translation import gettext_lazy as _


class Scope(models.TextChoices):
    ALL = "all", _("all")
    LED_GROUPS = "led_groups", _("groups I lead")
    LED_EXCURSIONS = "led_excursions", _("excursions I lead")
    OWN = "own", _("created by me")
    SELF = "self", _("only myself")
    GROUPS = "groups", _("selected groups")


#: The scopes that name their objects in the grant (``groups(H)``).
PARAMETRISED = frozenset({Scope.GROUPS})


@dataclass(frozen=True)
class ScopeGrant:
    """One grant's scope, with the groups it names."""

    scope: Scope
    group_ids: frozenset[int] = field(default_factory=frozenset)

    def __str__(self):
        if self.scope == Scope.GROUPS:
            return "groups({})".format(",".join(map(str, sorted(self.group_ids))))
        return str(self.scope.value)


def covers(held, wanted):
    """Whether the scope ``held`` reaches at least everything ``wanted`` does (2.7).

    Independent of who holds them: ``led_groups`` does not cover ``groups(H)``
    even for a leader of ``H``, because leadership changes.
    """
    if held.scope == Scope.ALL:
        return True
    if held.scope != wanted.scope:
        return False
    if held.scope == Scope.GROUPS:
        return held.group_ids >= wanted.group_ids
    return True
