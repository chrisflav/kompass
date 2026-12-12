"""The registry of triggers: the events a notification rule can be about.

A trigger is declared here, in code, with the model it is about, the
capability a recipient needs to view such an object, the recipient sets
relative to the object it offers and the text it sends (decision D-N1). A
rule (``NotificationRule``) only picks among those.

``view=None`` declares a *duty trigger*: it reaches exactly the people the
object names (its dynamic sets), with or without an account, and its rules
take no static recipients. Every other trigger is *configurable*: a recipient
gets the mail only if their account may view the object (D-N2).

A trigger fires from ``notify.emit`` or, with ``on="create"``, whenever a row
of its model is created.
"""

from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from dataclasses import field

from django.core.exceptions import FieldDoesNotExist
from django.db.models.signals import post_save
from django.utils.translation import gettext_lazy as _
from finance.models import Statement
from mailer.mailutils import kompass_link
from members.models import ExcursionInvitation
from members.models import Freizeit
from members.models import Group
from members.models import InvitationToGroup
from members.models import Member

CREATE = "create"


@dataclass(frozen=True)
class Trigger:
    #: the key rules store, for example ``"statement.submitted"``
    name: str
    #: the model of the objects it is about
    model: type
    label: str
    #: the subject, with the placeholders of ``context``
    subject: str
    #: the name of the setting (from ``texts.toml``) with the default text
    default_text: str
    #: the capability a recipient needs on the object; ``None`` for a duty trigger
    view: str | None
    #: the names of the dynamic sets (``DYNAMIC_SETS``) rules may pick
    dynamic: tuple = ()
    #: the placeholder values for an object, a dict of strings
    context: Callable = field(default=lambda obj: {})
    #: more values for each recipient, a dict of strings; they win over the
    #: recipient's own placeholders (``prename``, ``name``)
    recipient: Callable = field(default=lambda member: {})
    #: ``"create"`` to fire whenever a row of ``model`` is created
    on: str | None = None
    #: the object ``view`` is asked on, for an object whose capability is
    #: that of another (the excursion of an invitation)
    viewed: Callable = field(default=lambda obj: obj)

    @property
    def duty(self):
        return self.view is None


@dataclass(frozen=True)
class DynamicSet:
    """Recipients relative to the object: ``members(obj)`` yields ``(member, reason)``.

    The reason completes "You get this mail …" in the footer of a mail that
    cannot be unsubscribed from.
    """

    name: str
    label: str
    members: Callable
    #: whether it makes sense for a model
    offered_for: Callable


def _leaders(obj):
    if isinstance(obj, Statement):
        # The leaders of the excursion it settles; one without has none.
        if obj.excursion is None:
            return []
        obj = obj.excursion
    elif isinstance(obj, ExcursionInvitation):
        obj = obj.excursion
    if isinstance(obj, Freizeit):
        reason = _("as a youth leader of the excursion %(name)s") % {"name": obj.name}
        return [(leader, reason) for leader in obj.jugendleiter.all()]
    groups = obj.group.all() if isinstance(obj, Member) else [obj.group]
    return [
        (leader, _("as a youth leader of the group %(name)s") % {"name": group.name})
        for group in groups
        for leader in group.leiters.all()
    ]


def _has_groups(model):
    if issubclass(model, (Freizeit, Statement, ExcursionInvitation)):
        return True
    try:
        group = model._meta.get_field("group")
    except FieldDoesNotExist:
        return False
    return group.related_model is Group


def _creator(obj):
    if obj.created_by is None:
        return []
    return [(obj.created_by, _("as the person who created it"))]


def _has_creator(model):
    return any(f.name == "created_by" for f in model._meta.get_fields())


DYNAMIC_SETS = {
    dynamic.name: dynamic
    for dynamic in [
        DynamicSet("leaders_of_object", _("Youth leaders of the object"), _leaders, _has_groups),
        DynamicSet("creator_of_object", _("Creator of the object"), _creator, _has_creator),
    ]
}


def _registration(member):
    return {
        "group": ", ".join(group.name for group in member.group.all()),
        "link": kompass_link(f"/registrations/{member.pk}"),
    }


def _invitation(invitation):
    return {"waiter": str(invitation.waiter), "group": str(invitation.group)}


def _statement(statement):
    # A label and a link, no amounts (3.5).
    return {
        "statement": str(statement),
        "link": kompass_link(f"/finance/statements/{statement.pk}"),
    }


def _excursion(excursion):
    return {"excursion": excursion.name, "link": kompass_link(f"/excursions/{excursion.pk}")}


def _excursion_answer(invitation):
    # A label and a link: who answered and how, not the answer itself.
    return {
        "excursion": invitation.excursion.name,
        "participant": str(invitation.member),
        "status": str(invitation.get_status_display()),
        "link": kompass_link(f"/excursions/{invitation.excursion_id}"),
    }


def _greeting(member):
    # The texts in ``texts.toml`` greet with ``{name}``, the prename.
    return {"name": member.prename}


def _duty(name, model, label, subject, default_text, dynamic, context):
    return Trigger(
        name,
        model,
        label,
        subject,
        default_text,
        view=None,
        dynamic=dynamic,
        context=context,
        recipient=_greeting,
    )


_INVITATION_RECIPIENTS = ("leaders_of_object", "creator_of_object")

#: The triggers. The four duty triggers are the notifications Kompass sent on
#: its own before rules existed; ``0004_seed_duty_rules`` gives each its rule.
#: The configurable ones reach only those who may view the object, and only
#: once someone sets up a rule. ``training.created`` waits until someone asks
#: for it (D-N4).
TRIGGERS = [
    _duty(
        "registration.ready",
        Member,
        _("New registration ready for confirmation"),
        _("New unconfirmed registration for group {group}"),
        "NEW_UNCONFIRMED_REGISTRATION",
        ("leaders_of_object",),
        _registration,
    ),
    _duty(
        "invitation.confirmed",
        InvitationToGroup,
        _("Group invitation confirmed"),
        _("Group invitation confirmed by {waiter}"),
        "GROUP_INVITATION_CONFIRMED_TEXT",
        _INVITATION_RECIPIENTS,
        _invitation,
    ),
    _duty(
        "invitation.rejected",
        InvitationToGroup,
        _("Group invitation rejected"),
        _("Group invitation rejected by {waiter}"),
        "GROUP_INVITATION_REJECTED",
        _INVITATION_RECIPIENTS,
        _invitation,
    ),
    _duty(
        "invitation.left_waitinglist",
        InvitationToGroup,
        _("Invited waiter left the waiting list"),
        _("{waiter} left the waiting list"),
        "GROUP_INVITATION_LEFT_WAITINGLIST",
        _INVITATION_RECIPIENTS,
        _invitation,
    ),
    Trigger(
        "statement.submitted",
        Statement,
        _("Statement submitted"),
        _("Statement submitted: {statement}"),
        "STATEMENT_SUBMITTED_NOTIFICATION",
        view="statements.view",
        dynamic=("leaders_of_object", "creator_of_object"),
        context=_statement,
    ),
    # Freizeit declares no ``created_by``, so there is no creator to offer,
    # and the leaders of a new excursion are the ones who created it.
    Trigger(
        "excursion.created",
        Freizeit,
        _("Excursion created"),
        _("New excursion: {excursion}"),
        "EXCURSION_CREATED_NOTIFICATION",
        view="excursions.view",
        context=_excursion,
        on=CREATE,
    ),
    # Configurable (#120): a member registered, declined or withdrew through
    # their link. ``0005_seed_excursion_registrations`` gives the leaders a
    # daily digest of them.
    Trigger(
        "excursion.participant_registered",
        ExcursionInvitation,
        _("Answer to an excursion invitation"),
        _("{excursion}: {participant} – {status}"),
        "EXCURSION_PARTICIPANT_REGISTERED",
        view="excursions.view",
        dynamic=("leaders_of_object",),
        context=_excursion_answer,
        viewed=lambda invitation: invitation.excursion,
    ),
]

REGISTRY = {}


def register(trigger):
    """Add ``trigger`` to the registry; an inconsistent declaration is an error."""
    from access import capabilities

    if trigger.name in REGISTRY:
        raise ValueError(f"trigger {trigger.name!r} is declared twice")
    if len(trigger.name) > 64:
        raise ValueError(f"trigger name {trigger.name!r} is longer than 64 characters")
    for name in trigger.dynamic:
        if name not in DYNAMIC_SETS:
            raise ValueError(f"{trigger.name!r}: unknown dynamic set {name!r}")
        if not DYNAMIC_SETS[name].offered_for(trigger.model):
            raise ValueError(f"{trigger.name!r}: {name!r} makes no sense for this model")
    if trigger.view is not None:
        capabilities.get(trigger.view)
    if trigger.on not in (None, CREATE):
        raise ValueError(f"{trigger.name!r}: unknown source {trigger.on!r}")
    REGISTRY[trigger.name] = trigger
    if trigger.on == CREATE:
        post_save.connect(_on_create, sender=trigger.model, dispatch_uid=_uid(trigger.model))
    return trigger


def unregister(name):
    trigger = REGISTRY.pop(name)
    if trigger.on == CREATE and not _creates(trigger.model):
        post_save.disconnect(sender=trigger.model, dispatch_uid=_uid(trigger.model))


@contextmanager
def registered(*triggers):
    """Declare ``triggers`` for the duration of a test."""
    for trigger in triggers:
        register(trigger)
    try:
        yield
    finally:
        for trigger in triggers:
            unregister(trigger.name)


def get(name):
    """The trigger ``name``; a ``KeyError`` for one nobody declared."""
    try:
        return REGISTRY[name]
    except KeyError:
        raise KeyError(f"Unknown trigger: {name!r}") from None


def choices():
    """The choices of ``NotificationRule.trigger``."""
    return [(trigger.name, trigger.label) for trigger in REGISTRY.values()]


def _uid(model):
    return f"notify:{model._meta.label}"


def _creates(model):
    return [t for t in REGISTRY.values() if t.on == CREATE and t.model is model]


def _on_create(sender, instance, created, raw=False, **kwargs):
    import notify

    if created and not raw:
        for trigger in _creates(sender):
            notify.emit(trigger.name, instance)
