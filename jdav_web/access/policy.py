"""The evaluator: what an account may do, from its roles.

.. code-block:: python

   grants = Grants.for_request(request)    # once per request
   grants.can("members.view")              # with any scope at all
   grants.can("members.view", member)      # this object
   grants.check("members.edit", member)    # or PermissionDenied("members.edit")
   grants.q("members.view")                # a Q on the capability's model
   grants.scopes("members.view")           # {Scope.LED_GROUPS, Scope.SELF}

An account holds the grants of every role assigned, on the day asked about,
to the account, to its member, or to a member group its member is in.
Loading them is one query (and one for the account's member, unless it is
loaded already), plus one each for the groups and the members named by
``groups(…)``/``members(…)`` grants, where there are any. The groups and
excursions the member leads are one query each, made the first time a check
needs them. Everything after that is set logic on the object's loaded fields
(:mod:`access.adapters`), and ``q`` builds filters from literal id lists.

Inactive and anonymous accounts hold nothing. A superuser holds every
capability at scope ``all``, except ``kompass.use``: that one comes from a
role like for everyone else, as today a superuser without ``is_staff`` may
not use Kompass (``contrib/api/auth.py``).

Stage locks (a submitted statement, a sent message) are not checked here:
they stay in the guards, which raise a validation error after the capability.
"""

from functools import cached_property

from django.core.exceptions import PermissionDenied
from django.db.models import Q

from . import adapters
from . import capabilities
from .scopes import PARAMETRISED
from .scopes import Scope
from .scopes import ScopeGrant

KOMPASS_USE = "kompass.use"

#: What a capability without scopes is held as, and a grant at scope ``all``:
#: it reaches every object.
EVERYTHING = ScopeGrant(Scope.ALL)

#: A ``Q`` no row matches.
NOTHING = Q(pk__in=[])


class Grants:
    """The grants an account holds.

    ``day`` (today by default) selects the role assignments in force; it
    applies to them only. The groups and excursions the member leads are
    always today's: ``led_groups`` and ``led_excursions`` read the current
    leaders, whatever ``day`` is.
    """

    def __init__(self, user, day=None):
        self.user = user
        self.day = day
        self.active = bool(user is not None and user.is_authenticated and user.is_active)
        self.superuser = self.active and user.is_superuser
        self.member = getattr(user, "member", None) if self.active else None
        self._held = self._load() if self.active else {}

    @classmethod
    def for_user(cls, user, day=None):
        """The grants ``user`` holds through the role assignments in force on
        ``day`` (today by default); the led groups and excursions are today's."""
        return cls(user, day)

    @classmethod
    def for_request(cls, request):
        """The grants of the request's user, computed once per request."""
        grants = getattr(request, "_access_grants", None)
        if grants is None or grants.user is not request.user:
            grants = request._access_grants = cls(request.user)
        return grants

    def _load(self):
        from .models import Grant
        from .models import RoleAssignment

        subjects = Q(user=self.user)
        if self.member is not None:
            subjects |= Q(member=self.member) | Q(group__in=self.member.group.all())
        roles = RoleAssignment.objects.valid_at(self.day).filter(subjects).values("role_id")
        rows = list(Grant.objects.filter(role__in=roles).values_list("pk", "capability", "scope"))
        named = [pk for pk, _capability, scope in rows if scope in PARAMETRISED]
        group_ids = _links(Grant.groups.through, "group_id", named)
        member_ids = _links(Grant.members.through, "member_id", named)
        held = {}
        for pk, name, scope in rows:
            grant = _scope_grant(name, scope, group_ids.get(pk, ()), member_ids.get(pk, ()))
            if grant is not None:
                held.setdefault(name, set()).add(grant)
        return held

    @cached_property
    def led_group_ids(self):
        if self.member is None:
            return frozenset()
        return frozenset(self.member.leited_groups.values_list("pk", flat=True))

    @cached_property
    def led_excursion_ids(self):
        """Excursions the member leads: as a youth leader, or by leading one of
        its groups (``members.rules._is_leader``)."""
        from members.models import Freizeit

        if self.member is None:
            return frozenset()
        led = Freizeit.objects.filter(Q(jugendleiter=self.member) | Q(groups__leiters=self.member))
        return frozenset(led.values_list("pk", flat=True))

    def _grants(self, name):
        capability = capabilities.get(name)
        if self.superuser and name != KOMPASS_USE:
            return capability, {EVERYTHING}
        held = set(self._held.get(name, ()))
        for other in capability.implied_by:
            held |= self._held.get(other, set())
        return capability, held

    def _targets(self, grant):
        """The ids a grant's scope matches in its relation."""
        scope = grant.scope
        if scope == Scope.LED_GROUPS:
            return self.led_group_ids
        if scope == Scope.GROUPS:
            return grant.group_ids
        if scope == Scope.LED_EXCURSIONS:
            return self.led_excursion_ids
        if scope == Scope.MEMBERS:
            return grant.member_ids
        # own, self
        return frozenset() if self.member is None else frozenset({self.member.pk})

    def scopes(self, name):
        """The scopes ``name`` is held with (``{Scope.ALL}`` for a held
        capability without scopes)."""
        return {grant.scope for grant in self._grants(name)[1]}

    def can(self, name, obj=None):
        """Whether the account may ``name``: on ``obj``, or without one, at
        any scope."""
        capability, held = self._grants(name)
        if obj is None or not capability.scoped or not held:
            return bool(held)
        adapter = _adapter(capability, type(obj))
        if not adapter.admits(obj):
            return False
        if EVERYTHING in held:
            return True
        ids = {}  # by relation: several grants may read the same one
        for grant in held:
            targets = self._targets(grant)
            if not targets or not adapter.supports(grant.scope):
                continue
            relation = adapters.RELATIONS[grant.scope]
            if relation not in ids:
                ids[relation] = adapter.ids(obj, grant.scope)
            if ids[relation] & targets:
                return True
        return False

    def check(self, name, obj=None):
        """:meth:`can`, or ``PermissionDenied`` naming the capability."""
        if not self.can(name, obj):
            raise PermissionDenied(name)

    def q(self, name, model=None):
        """A ``Q`` on ``model`` (the capability's own by default) matching
        the objects :meth:`can` allows."""
        capability, held = self._grants(name)
        if not held:
            return NOTHING
        if not capability.scoped:
            return Q()
        adapter = _adapter(capability, model)
        if EVERYTHING in held:
            return adapter.admitted
        q = NOTHING
        for grant in held:
            targets = self._targets(grant)
            if targets and adapter.supports(grant.scope):
                q |= adapter.q(grant.scope, targets)
        return adapter.admitted & q


def _links(through, column, grant_ids):
    """``{grant_id: {column value, …}}`` for ``grant_ids`` (no query for none)."""
    links = {}
    if grant_ids:
        rows = through.objects.filter(grant_id__in=grant_ids).values_list("grant_id", column)
        for grant_id, value in rows:
            links.setdefault(grant_id, set()).add(value)
    return links


def _scope_grant(name, scope, group_ids, member_ids):
    """The grant a row stands for, or ``None`` for a row that doesn't fit the
    registry (an unknown capability, a scope it doesn't take): those grant
    nothing."""
    capability = capabilities.REGISTRY.get(name)
    if capability is None:
        return None
    if not capability.scoped:
        return None if scope else EVERYTHING
    if scope not in capability.scopes:
        return None
    return ScopeGrant(Scope(scope), frozenset(group_ids), frozenset(member_ids))


def _adapter(capability, model):
    """The adapter answering for ``capability`` on ``model`` (its own model if
    ``None``): the capability's own adapter for its own model, the model's
    otherwise (a bill answers ``statements.view`` through its statement)."""
    if model is None or model._meta.concrete_model._meta.label_lower == capability.model:
        return adapters.ADAPTERS[capability.adapter or capability.model]
    return adapters.for_model(model)


def can(user, name, obj=None):
    return Grants.for_user(user).can(name, obj)


def check(user, name, obj=None):
    Grants.for_user(user).check(name, obj)


def q(user, name, model=None):
    return Grants.for_user(user).q(name, model)
