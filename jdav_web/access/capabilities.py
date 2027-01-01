"""The capability registry: every right Kompass knows, defined in code.

A capability is a verb on an area (``members.edit``). A *scoped* capability
applies to objects of one model and is granted with a scope (``all``, the
groups I lead, …); its ``model`` names the adapter (:mod:`access.adapters`)
that answers which groups, excursions, creator or member an object belongs to.
A capability without scopes is granted or not.

``<area>.list`` puts an object into a list (brief fields only); ``<area>.view``
opens it and implies ``list`` at the same scope (D8). That is ``implied_by``.

The names follow section 2.3 of the design, with the deviations listed in
``docs/source/development_manual/access.rst``.
"""

from dataclasses import dataclass

from django.utils.functional import Promise
from django.utils.translation import gettext_lazy as _

from .scopes import Scope

ALL = (Scope.ALL,)
MEMBER_SCOPES = (Scope.ALL, Scope.LED_GROUPS, Scope.GROUPS, Scope.SELF)
REGISTRATION_SCOPES = (Scope.ALL, Scope.LED_GROUPS, Scope.GROUPS)
LED_GROUPS = (Scope.ALL, Scope.LED_GROUPS)
LED_EXCURSIONS = (Scope.ALL, Scope.LED_EXCURSIONS)
SELF = (Scope.ALL, Scope.SELF)
STATEMENT_SCOPES = (Scope.ALL, Scope.OWN, Scope.LED_EXCURSIONS)
OWN = (Scope.ALL, Scope.OWN)


@dataclass(frozen=True)
class Capability:
    name: str
    label: str | Promise
    #: The scopes it may be granted with; empty for a capability without scopes.
    scopes: tuple[Scope, ...] = ()
    #: ``app_label.model_name`` of the objects a scoped capability applies to.
    model: str = ""
    #: The adapter answering for those objects, if not the model's own.
    adapter: str = ""
    #: Capabilities whose grants count for this one too (``view`` for ``list``).
    implied_by: tuple[str, ...] = ()

    @property
    def area(self):
        return self.name.rsplit(".", 1)[0]

    @property
    def scoped(self):
        return bool(self.scopes)

    def __str__(self):
        return self.name


def _scoped(name, label, scopes, model, **kwargs):
    return Capability(name, label, scopes=scopes, model=model, **kwargs)


def _listed(area, label, scopes, model):
    """``<area>.list``, which ``<area>.view`` implies; with the same scopes (2.1)."""
    return _scoped(f"{area}.list", label, scopes, model, implied_by=(f"{area}.view",))


def _registrations(action, label, **kwargs):
    return _scoped(
        f"registrations.{action}",
        label,
        REGISTRATION_SCOPES,
        "members.member",
        adapter="members.member.registration",
        **kwargs,
    )


CAPABILITIES = [
    # Kompass
    Capability("kompass.use", _("Use Kompass")),
    # Members
    _listed("members", _("List members (name only)"), MEMBER_SCOPES, "members.member"),
    _scoped("members.view", _("View members"), MEMBER_SCOPES, "members.member"),
    _scoped("members.edit", _("Edit members"), MEMBER_SCOPES, "members.member"),
    _scoped("members.delete", _("Delete members"), MEMBER_SCOPES, "members.member"),
    Capability("members.create", _("Create members")),
    Capability("members.edit_groups", _("Change the groups of members")),
    Capability("members.edit_organizational", _("Edit organisational fields of members")),
    Capability("members.view_qualifications", _("View qualifications")),
    # Never on one's own membership: the four-eyes rule of the guard, not a scope.
    Capability("members.confirm_dav", _("Confirm DAV memberships")),
    _scoped(
        "members.manage_logins", _("Manage the logins of members"), MEMBER_SCOPES, "members.member"
    ),
    # Registrations: unconfirmed members only, through their own adapter (D12)
    _registrations("list", _("List registrations"), implied_by=("registrations.view",)),
    _registrations("view", _("View registrations")),
    _registrations("manage", _("Edit and confirm registrations")),
    _registrations("delete", _("Delete registrations")),
    # Waiting list
    _listed("waitinglist", _("List the waiting list"), LED_GROUPS, "members.memberwaitinglist"),
    _scoped("waitinglist.view", _("View waiters"), LED_GROUPS, "members.memberwaitinglist"),
    _scoped("waitinglist.manage", _("Manage the waiting list"), ALL, "members.memberwaitinglist"),
    # Groups
    _listed("groups", _("List groups"), LED_GROUPS, "members.group"),
    _scoped("groups.view", _("View groups"), LED_GROUPS, "members.group"),
    Capability("groups.manage", _("Create, edit and delete groups")),
    # Trainings: create and edit apart from delete, as the default group
    # "Trainings" holds the one and not the other.
    _listed("trainings", _("List trainings"), SELF, "members.membertraining"),
    _scoped("trainings.view", _("View trainings"), SELF, "members.membertraining"),
    _scoped("trainings.edit", _("Create and edit trainings"), SELF, "members.membertraining"),
    _scoped("trainings.delete", _("Delete trainings"), SELF, "members.membertraining"),
    Capability("trainings.record_success", _("Record the success of trainings")),
    # One area per category list: the default group "Trainings" manages the
    # training categories only. ``view`` is apart from ``manage``, as the
    # pickers need it and the default group "Standard" doesn't hold it.
    Capability("training_categories.view", _("View training categories")),
    Capability("training_categories.manage", _("Manage training categories")),
    Capability("activity_categories.view", _("View activity categories")),
    Capability("activity_categories.manage", _("Manage activity categories")),
    Capability("klettertreff.view", _("View climbing meetings")),
    Capability("klettertreff.manage", _("Manage climbing meetings")),
    Capability("notelists.view", _("View note lists")),
    Capability("notelists.manage", _("Manage note lists")),
    # Excursions
    _listed("excursions", _("List excursions"), LED_EXCURSIONS, "members.freizeit"),
    _scoped("excursions.view", _("View excursions"), LED_EXCURSIONS, "members.freizeit"),
    _scoped("excursions.edit", _("Edit excursions"), LED_EXCURSIONS, "members.freizeit"),
    _scoped("excursions.delete", _("Delete excursions"), LED_EXCURSIONS, "members.freizeit"),
    Capability("excursions.create", _("Create excursions")),
    Capability("excursions.view_approval", _("View the approval of excursions")),
    Capability("excursions.approve", _("Approve excursions")),
    # Statements
    _listed("statements", _("List statements"), STATEMENT_SCOPES, "finance.statement"),
    _scoped("statements.view", _("View statements"), STATEMENT_SCOPES, "finance.statement"),
    _scoped("statements.view_drafts", _("View draft statements"), ALL, "finance.statement"),
    _scoped("statements.edit", _("Edit draft statements"), STATEMENT_SCOPES, "finance.statement"),
    Capability("statements.edit_submitted", _("Edit submitted statements")),
    # Asked of the excursion a draft leaves, not of the statement, and not
    # folded into ``statements.edit``: holders of ``edit`` at ``all`` may not
    # move a statement away from its excursion today.
    _scoped(
        "statements.move_excursion",
        _("Move statements to another excursion"),
        (Scope.LED_EXCURSIONS,),
        "members.freizeit",
    ),
    _scoped(
        "statements.delete", _("Delete draft statements"), STATEMENT_SCOPES, "finance.statement"
    ),
    # Asked of the statement about to be created: ``own`` is a statement of no
    # excursion, ``led_excursions`` one for an excursion the member leads.
    _scoped(
        "statements.create",
        _("Create statements"),
        (Scope.OWN, Scope.LED_EXCURSIONS),
        "finance.statement",
        adapter="finance.statement.new",
    ),
    Capability("statements.process", _("Process submitted statements")),
    Capability("statements.manage_paid", _("Manage completed statements")),
    Capability("transactions.view", _("View transactions")),
    Capability("transactions.edit", _("Edit transactions")),
    Capability("ledgers.manage", _("Manage ledgers")),
    Capability("rulesets.view", _("View the finance rules")),
    Capability("rulesets.manage", _("Manage the finance rules")),
    # Assigning members to the finance roles (the keyed roles, D5) and ending
    # their assignments; creating and editing roles is ``roles.manage``.
    Capability("finance_roles.manage", _("Manage the finance role assignments")),
    # Mail
    # Unscoped: the recipients are checked on their own. A group may be
    # addressed by whoever holds ``members.list`` at a scope covering it
    # (``members.api.guards.listable_groups`` today).
    Capability("messages.create", _("Write messages")),
    _listed("messages", _("List messages"), OWN, "mailer.message"),
    _scoped("messages.view", _("View messages"), OWN, "mailer.message"),
    _scoped("messages.edit", _("Edit messages"), OWN, "mailer.message"),
    _scoped("messages.delete", _("Delete messages"), OWN, "mailer.message"),
    Capability("mail_templates.manage", _("Manage shared mail templates")),
    Capability("mail.addresses.manage", _("Manage email addresses")),
    Capability("mail.delivery.manage", _("Manage mail delivery")),
    Capability("notifications.manage", _("Manage notification rules")),
    # Other areas
    Capability("equipment.inventory", _("Manage the equipment inventory")),
    Capability("equipment.lending", _("Manage equipment lending")),
    Capability("website.manage", _("Manage the website")),
    Capability("feedback.view", _("View feedback")),
    Capability("feedback.manage", _("Manage feedback")),
    Capability("events.manage", _("Manage events")),
    Capability("accounts.view", _("View accounts")),
    Capability("accounts.manage", _("Manage accounts")),
    Capability("accounts.registration_passwords", _("Manage registration passwords")),
    Capability("accounts.tokens", _("Create personal access tokens")),
    # Roles and the member ACL editors.
    Capability("roles.view", _("View roles")),
    Capability("roles.manage", _("Manage roles")),
    Capability("audit.view", _("Read the audit log")),
]

REGISTRY = {capability.name: capability for capability in CAPABILITIES}


def get(name):
    """The capability ``name``; a ``KeyError`` for a name nobody defined."""
    try:
        return REGISTRY[name]
    except KeyError:
        raise KeyError(f"Unknown capability: {name!r}") from None


def choices():
    return [(capability.name, capability.label) for capability in CAPABILITIES]


#: The sections the role editor shows the capabilities in, by area.
SECTIONS = [
    ("kompass", _("Kompass"), ("kompass",)),
    ("members", _("Members"), ("members", "registrations", "waitinglist", "groups")),
    (
        "trainings",
        _("Trainings and categories"),
        ("trainings", "training_categories", "activity_categories"),
    ),
    ("activities", _("Activities"), ("excursions", "klettertreff", "notelists", "events")),
    (
        "finance",
        _("Finance"),
        ("statements", "transactions", "ledgers", "rulesets", "finance_roles"),
    ),
    (
        "mail",
        _("Mail"),
        ("messages", "mail_templates", "mail.addresses", "mail.delivery", "notifications"),
    ),
    ("other", _("Equipment, website and feedback"), ("equipment", "website", "feedback")),
    ("administration", _("Administration"), ("accounts", "roles", "audit")),
]


def section(capability):
    """The key of the editor section ``capability`` is shown in."""
    return next(key for key, _label, areas in SECTIONS if capability.area in areas)
