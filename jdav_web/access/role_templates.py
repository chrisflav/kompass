"""The built-in roles, shipped as templates (D1).

A section creates a role from one ("Rolle aus Vorlage anlegen") and edits it
like any other. Nothing creates or assigns them yet: the import (phase 2)
makes the roles of today's groups, and the editor (phase 4) offers these.

Templates name no groups or members, so they use no ``groups``/``members``
scopes. The base role "Kompass" holds the rights that today come from the
relations (leading, creating, being oneself) and that every account with
Kompass access has. Unlike the role the import creates from today's rights,
it has no ``members.delete`` at ``self`` (D9).
"""

from dataclasses import dataclass

from django.utils.functional import Promise
from django.utils.translation import gettext_lazy as _

from .scopes import Scope

ALL = Scope.ALL
LED_GROUPS = Scope.LED_GROUPS
LED_EXCURSIONS = Scope.LED_EXCURSIONS
OWN = Scope.OWN
SELF = Scope.SELF


@dataclass(frozen=True)
class RoleTemplate:
    key: str
    name: str | Promise
    description: str | Promise
    #: ``(capability, scope)`` pairs, with ``""`` for a capability without scopes.
    grants: tuple[tuple[str, str], ...]


def _at(scope, *names):
    return tuple((name, scope.value) for name in names)


def _plain(*names):
    return tuple((name, "") for name in names)


TEMPLATES = [
    RoleTemplate(
        "kompass",
        _("Kompass"),
        _("Using Kompass: one's own record, and what one created or leads."),
        _plain("kompass.use")
        + _at(SELF, "members.view", "members.edit")
        + _at(SELF, "trainings.view", "trainings.edit", "trainings.delete")
        + _at(OWN, "statements.view", "statements.edit", "statements.delete")
        + _at(LED_EXCURSIONS, "statements.view", "statements.edit", "statements.delete")
        + _at(LED_EXCURSIONS, "statements.move_excursion")
        + _at(LED_EXCURSIONS, "excursions.view", "excursions.edit", "excursions.delete")
        + _at(LED_GROUPS, "waitinglist.view", "groups.list", "registrations.list")
        + _at(OWN, "messages.view", "messages.edit", "messages.delete"),
    ),
    RoleTemplate(
        "jugendleiter",
        _("Youth leader"),
        _("Excursions, messages and statements; the groups they lead and their registrations."),
        _plain("excursions.create", "messages.create")
        + _at(OWN, "statements.create")
        + _at(LED_EXCURSIONS, "statements.create")
        + _at(LED_GROUPS, "groups.view", "registrations.view"),
    ),
    RoleTemplate(
        "geschaeftsstelle",
        _("Office"),
        _("Members, registrations, the waiting list, groups, excursions and messages."),
        _at(ALL, "members.view", "members.edit", "members.delete", "members.manage_logins")
        + _plain(
            "members.create",
            "members.edit_groups",
            "members.edit_organizational",
            "members.view_qualifications",
            "members.confirm_dav",
        )
        + _at(ALL, "registrations.view", "registrations.manage", "registrations.delete")
        + _at(ALL, "waitinglist.view", "waitinglist.manage", "groups.view")
        + _plain("groups.manage")
        + _at(ALL, "trainings.view", "trainings.edit", "trainings.delete")
        + _plain(
            "trainings.record_success",
            "training_categories.view",
            "training_categories.manage",
            "activity_categories.view",
            "activity_categories.manage",
            "klettertreff.view",
            "klettertreff.manage",
            "notelists.view",
            "notelists.manage",
        )
        + _at(ALL, "excursions.view", "excursions.edit", "excursions.delete")
        + _plain("excursions.create", "excursions.view_approval", "excursions.approve")
        + _at(ALL, "messages.view", "messages.edit", "messages.delete")
        + _plain(
            "messages.create",
            "mail_templates.manage",
            "mail.addresses.manage",
            "notifications.manage",
        ),
    ),
    RoleTemplate(
        "finanzen",
        _("Finance"),
        _("Checks, processes and pays statements; transactions and ledgers."),
        _at(ALL, "statements.view", "statements.view_drafts", "statements.edit")
        + _plain(
            "statements.edit_submitted",
            "statements.process",
            "statements.manage_paid",
            "transactions.view",
            "transactions.edit",
            "ledgers.manage",
            "rulesets.view",
        )
        + _at(ALL, "excursions.view"),
    ),
    RoleTemplate(
        "kassenpruefung",
        _("Auditing the accounts"),
        _("Reads every statement and transaction, changes nothing."),
        _at(ALL, "statements.view", "statements.view_drafts", "excursions.view")
        + _plain("transactions.view", "rulesets.view"),
    ),
    RoleTemplate(
        "materialwart",
        _("Equipment"),
        _("The equipment inventory and lending."),
        _plain("equipment.inventory", "equipment.lending") + _at(ALL, "members.list"),
    ),
    RoleTemplate(
        "website",
        _("Website"),
        _("The public website and its events."),
        _plain("website.manage", "events.manage", "feedback.view"),
    ),
    RoleTemplate(
        "administration",
        _("Administration"),
        _("Accounts, roles, the finance rules, mail delivery and the audit log."),
        _plain(
            "accounts.view",
            "accounts.manage",
            "accounts.registration_passwords",
            "roles.view",
            "roles.manage",
            "rulesets.view",
            "rulesets.manage",
            "finance_roles.manage",
            "mail.addresses.manage",
            "mail.delivery.manage",
            "feedback.manage",
            "audit.view",
        ),
    ),
]

BY_KEY = {template.key: template for template in TEMPLATES}
