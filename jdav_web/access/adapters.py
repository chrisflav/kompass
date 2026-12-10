"""What an object belongs to, for the scopes.

Each scope reads one *relation* of an object:

============== ============== ============================================
Scope          Relation       Matches if the object's relation contains
============== ============== ============================================
led_groups     ``groups``     a group the member leads
groups(H)      ``groups``     a group in ``H``
led_excursions ``excursions`` an excursion the member leads (directly or
                              through one of its groups)
own            ``creator``    the member
self           ``members``    the member
members(m)     ``members``    a member in ``m``
============== ============== ============================================

An adapter names, per model, the field path of each relation it has
(``statement__created_by`` for a bill's creator). The same path answers the
object check, from the fields already loaded (a prefetched ``group`` costs no
query), and builds the queryset filter, as literal id lists. A model without a
relation has no objects in the scopes that read it.

An adapter may also admit only some of its model's objects, at every scope
including ``all``: the registrations are the unconfirmed members only.
"""

from django.apps import apps
from django.db.models import Q

from .scopes import Scope

#: The relation each scope reads, for the scopes other than ``all``.
RELATIONS = {
    Scope.LED_GROUPS: "groups",
    Scope.GROUPS: "groups",
    Scope.LED_EXCURSIONS: "excursions",
    Scope.OWN: "creator",
    Scope.SELF: "members",
    Scope.MEMBERS: "members",
}


class Adapter:
    #: The objects the adapter answers for at all, as a filter.
    admitted = Q()

    def __init__(self, model, groups="", excursions="", creator="", members=""):
        self.model = model
        self.paths = {
            "groups": groups,
            "excursions": excursions,
            "creator": creator,
            "members": members,
        }

    def model_class(self):
        return apps.get_model(self.model)

    def admits(self, obj):
        """Whether ``obj`` is one of the objects the adapter answers for."""
        return True

    def supports(self, scope):
        return scope == Scope.ALL or bool(self.paths[RELATIONS[scope]])

    def ids(self, obj, scope):
        """The ids ``obj`` has in the relation ``scope`` reads."""
        return _ids(obj, self.paths[RELATIONS[scope]].split("__"))

    def q(self, scope, ids):
        """A ``Q`` on the adapter's model for the objects with one of ``ids``
        in the relation ``scope`` reads."""
        path = self.paths[RELATIONS[scope]]
        ids = sorted(ids)
        if not _multivalued(self.model_class(), path):
            return Q(**{f"{path}__in": ids})
        # Through a subquery: a join lists an object once per matching row.
        matching = self.model_class()._base_manager.filter(**{f"{path}__in": ids})
        return Q(pk__in=matching.values("pk"))


class RegistrationAdapter(Adapter):
    """A member as a registration (``registrations.*``): only the unconfirmed
    ones are registrations; a confirmed member is no one's at any scope."""

    admitted = Q(confirmed=False)

    def __init__(self):
        super().__init__("members.member", groups="group", members="pk")

    def admits(self, obj):
        return not obj.confirmed


class NewStatementAdapter(Adapter):
    """The statement about to be created (``statements.create``): ``own`` is a
    statement of no excursion, ``led_excursions`` one for an excursion the
    member leads. Its creator is whoever creates it, so ``own`` asks for the
    missing excursion instead."""

    def __init__(self):
        super().__init__("finance.statement", excursions="excursion", creator="created_by")

    def ids(self, obj, scope):
        if scope == Scope.OWN:
            return {obj.created_by_id} if obj.excursion_id is None else set()
        return super().ids(obj, scope)

    def q(self, scope, ids):
        q = super().q(scope, ids)
        return q & Q(excursion__isnull=True) if scope == Scope.OWN else q


def _ids(obj, parts):
    head, rest = parts[0], parts[1:]
    if head == "pk":
        return {obj.pk}
    field = obj._meta.get_field(head)
    if field.many_to_many or field.one_to_many:
        accessor = field.name if field.concrete else field.get_accessor_name()
        related = getattr(obj, accessor).all()
    elif not rest:
        value = getattr(obj, field.attname)
        return set() if value is None else {value}
    else:
        value = getattr(obj, field.name)
        related = [] if value is None else [value]
    ids = set()
    for item in related:
        ids |= _ids(item, rest) if rest else {item.pk}
    return ids


def _multivalued(model, path):
    for part in path.split("__"):
        if part == "pk":
            return False
        field = model._meta.get_field(part)
        if field.many_to_many or field.one_to_many:
            return True
        model = field.related_model
    return False


ADAPTERS = {
    adapter.model: adapter
    for adapter in [
        Adapter("members.member", groups="group", members="pk"),
        Adapter("members.group", groups="pk"),
        Adapter("members.memberwaitinglist", groups="invitationtogroup__group"),
        Adapter("members.membertraining", members="member"),
        Adapter("members.emergencycontact", groups="member__group", members="member"),
        Adapter("members.freizeit", excursions="pk"),
        Adapter("members.ljpproposal", excursions="excursion"),
        Adapter("members.intervention", excursions="ljp_proposal__excursion"),
        Adapter("finance.statement", excursions="excursion", creator="created_by"),
        Adapter("finance.bill", excursions="statement__excursion", creator="statement__created_by"),
        Adapter(
            "finance.transaction",
            excursions="statement__excursion",
            creator="statement__created_by",
        ),
        Adapter("mailer.message", creator="created_by"),
        Adapter("mailer.attachment", creator="msg__created_by"),
    ]
}
ADAPTERS["members.member.registration"] = RegistrationAdapter()
ADAPTERS["finance.statement.new"] = NewStatementAdapter()


def for_model(model):
    """The adapter of ``model`` (a class or an instance; a proxy answers for its
    concrete model), or a ``LookupError``."""
    label = model._meta.concrete_model._meta.label_lower
    try:
        return ADAPTERS[label]
    except KeyError:
        raise LookupError(f"No access adapter for {label}") from None
