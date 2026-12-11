"""Which objects a scoped capability reaches.

A scope is one of a fixed set of kinds, each computed from domain data (who
leads which group or excursion, who created what, who is in which group) at
the time of the check. Nothing derived from them is stored.

Scopes are not a chain. The only order between them is the one the escalation
check needs (:func:`covers`): ``all`` covers every scope, ``groups(A)`` covers
``groups(B)`` if ``A ⊇ B`` (the same for ``members``), and every other scope
covers only itself.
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
    MEMBERS = "members", _("selected members")


#: The scopes that name their objects in the grant (``groups(H)``, ``members(m)``).
PARAMETRISED = frozenset({Scope.GROUPS, Scope.MEMBERS})


@dataclass(frozen=True)
class ScopeGrant:
    """One grant's scope, with the groups or members it names."""

    scope: Scope
    group_ids: frozenset[int] = field(default_factory=frozenset)
    member_ids: frozenset[int] = field(default_factory=frozenset)

    def __str__(self):
        if self.scope == Scope.GROUPS:
            return "groups({})".format(",".join(map(str, sorted(self.group_ids))))
        if self.scope == Scope.MEMBERS:
            return "members({})".format(",".join(map(str, sorted(self.member_ids))))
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
    if held.scope == Scope.MEMBERS:
        return held.member_ids >= wanted.member_ids
    return True
