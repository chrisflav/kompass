"""Today's answer for every capability, from the old model.

The parity test (phase 2) compares :mod:`access.policy` with this, for every
account, capability and object. It reads what the API reads today: Django's
codenames through ``user.has_perm``, the django-rules object rules (member
ACLs, leaders, creators), and the list scoping of ``scope_queryset`` and the
hand-scoped lists. It goes away with the old model (phase 6).

* :func:`check` without an object is the capability at scope ``all``: every
  codename it merges is held (a role gets a merged capability only with all of
  them, 3.1 step 6). The new side of that is ``Scope.ALL in grants.scopes(…)``.
* :func:`check` with an object asks today's object rule, or for a ``.list``
  capability whether the object is in today's list.
* :func:`queryset` is today's list for a ``.list`` capability, and the objects
  passing :func:`check` for the others (one check per row: for tests only).

The draft lock of ``statements.edit`` is part of its answer here, because the
old rule decides it by how the right was granted (1.4). On the new side it is
a guard.
"""

from dataclasses import dataclass
from typing import Any

from django.db import models

from . import capabilities


@dataclass(frozen=True)
class Old:
    #: The codenames the capability merges, all needed for scope ``all``.
    codenames: tuple[str, ...] = ()
    #: The object rule (a ``*_obj_*`` codename), or a function ``(user, obj)``.
    rule: Any = None
    #: Today's list, a function ``(user, queryset)``.
    listing: Any = None
    #: Codenames needed besides the object rule (which holds the global ones).
    requires: tuple[str, ...] = ()
    #: The object the rule is asked of, if not the object itself.
    target: Any = None
    #: Only drafts pass the rule (statements).
    drafts_only: bool = False


def scope_queryset(user, queryset, model=None):
    """Restrict ``queryset`` to the objects ``user`` is allowed to list.

    The rules the admin's ``FilteredQuerysetAdminMixin.get_queryset`` applied:

    * ``list_global_<model>`` grants listing; ``view_global_<model>`` additionally
      grants full visibility of every row.
    * Without ``view_global`` the rows are annotated with ``_viewable`` so callers
      can distinguish "may list" from "may view in full".
    * Without ``list_global`` the member-scoped filter is applied; users without a
      linked ``member`` see nothing.
    """
    if model is None:
        model = queryset.model
    opts = model._meta
    list_global_perm = "{}.list_global_{}".format(opts.app_label, opts.model_name)
    if user.has_perm(list_global_perm):
        view_global_perm = "{}.view_global_{}".format(opts.app_label, opts.model_name)
        if user.has_perm(view_global_perm):
            return queryset
        if hasattr(user, "member"):
            return user.member.annotate_view_permission(queryset, model=model)
        return queryset.annotate(_viewable=models.Value(False))

    if not hasattr(user, "member"):
        return model.objects.none()

    return user.member.filter_queryset_by_permissions(queryset, annotate=True, model=model)


def _perms(app, *names):
    return tuple(f"{app}.{name}" for name in names)


def _crud(app, model, actions=("view", "add", "change", "delete")):
    return tuple(f"{app}.{action}_{model}" for action in actions)


def _scoped_list(user, queryset):
    return scope_queryset(user, queryset, queryset.model)


def _led_list(permission, field):
    """A list scoped by hand: everything with ``permission``, the rows of the
    groups the member leads otherwise (``list_groups``, ``list_registrations``)."""

    def listing(user, queryset):
        if user.has_perm(permission):
            return queryset
        member = getattr(user, "member", None)
        if member is None:
            return queryset.none()
        led = queryset.filter(**{f"{field}__in": member.leited_groups.all()})
        return queryset.filter(pk__in=led.values("pk"))

    return listing


def _create_statement(user, statement):
    """``guard_create_statement``: ``add_global_statement``, and for an
    excursion's statement, leading it (``check_bindable_excursion``)."""
    if not user.has_perm("finance.add_global_statement"):
        return False
    if statement.excursion is None:
        return user.has_perm("finance.add_obj_statement", statement)
    return user.has_perm("finance.add_obj_statementonexcursionproxy", statement.excursion)


def _member_of(training):
    # A training's rules are asked of its member (it was an admin inline).
    return training.member


def _crud_global(app, model, actions=("view", "change", "delete")):
    return {action: f"{app}.{action}_global_{model}" for action in actions}


MEMBER = _crud_global("members", "member", ("list", "view", "change", "delete", "add"))
TRAINING = _crud_global("members", "membertraining", ("view", "add", "change", "delete"))
EXCURSION = _crud_global("members", "freizeit", ("view", "change", "delete"))
STATEMENT = _crud_global("finance", "statement", ("view", "change", "delete"))
MESSAGE = _crud_global("mailer", "message", ("view", "change", "delete"))
REGISTRATIONS = ("members.may_manage_all_registrations",)
#: ``guard_invite_as_user`` and the ``user`` field gate (D6).
LOGINS = ("members.may_invite_as_user", "members.may_set_auth_user")

LEGACY = {
    "kompass.use": Old(rule=lambda user, obj: user.is_active and user.is_staff),
    # Members
    "members.list": Old((MEMBER["list"],), listing=_scoped_list),
    "members.view": Old((MEMBER["view"],), rule="members.view_obj_member"),
    "members.edit": Old((MEMBER["change"],), rule="members.change_obj_member"),
    "members.delete": Old((MEMBER["delete"],), rule="members.delete_obj_member"),
    "members.create": Old((MEMBER["add"],)),
    "members.edit_groups": Old(("members.may_change_member_group",)),
    "members.edit_organizational": Old(("members.may_change_organizationals",)),
    "members.view_qualifications": Old(("members.may_see_qualities",)),
    "members.confirm_dav": Old(("members.confirm_dav_membership",)),
    "members.manage_logins": Old(LOGINS, rule="members.view_obj_member", requires=LOGINS),
    "registrations.list": Old(
        REGISTRATIONS, listing=_led_list("members.may_manage_all_registrations", "group")
    ),
    "registrations.view": Old(REGISTRATIONS, rule="members.view_obj_memberunconfirmedproxy"),
    "registrations.manage": Old(REGISTRATIONS, rule="members.change_obj_memberunconfirmedproxy"),
    "registrations.delete": Old(REGISTRATIONS, rule="members.delete_obj_memberunconfirmedproxy"),
    "waitinglist.list": Old(("members.list_global_memberwaitinglist",), listing=_scoped_list),
    "waitinglist.view": Old(
        ("members.view_global_memberwaitinglist",), rule="members.view_obj_memberwaitinglist"
    ),
    "waitinglist.manage": Old(
        _perms("members", "change_global_memberwaitinglist", "delete_global_memberwaitinglist")
    ),
    "groups.list": Old(("members.view_group",), listing=_led_list("members.view_group", "pk")),
    "groups.view": Old(("members.view_group",)),
    "groups.manage": Old(_crud("members", "group", ("add", "change", "delete"))),
    "trainings.list": Old(("members.list_global_membertraining",), listing=_scoped_list),
    "trainings.view": Old(
        (TRAINING["view"],), rule="members.view_obj_membertraining", target=_member_of
    ),
    "trainings.edit": Old(
        (TRAINING["add"], TRAINING["change"]),
        rule="members.change_obj_membertraining",
        target=_member_of,
    ),
    "trainings.delete": Old(
        (TRAINING["delete"],), rule="members.delete_obj_membertraining", target=_member_of
    ),
    "trainings.record_success": Old(("members.manage_success_trainings",)),
    "training_categories.view": Old(("members.view_trainingcategory",)),
    "training_categories.manage": Old(
        _crud("members", "trainingcategory", ("add", "change", "delete"))
    ),
    "activity_categories.view": Old(("members.view_activitycategory",)),
    "activity_categories.manage": Old(
        _crud("members", "activitycategory", ("add", "change", "delete"))
    ),
    "klettertreff.view": Old(("members.view_klettertreff",)),
    "klettertreff.manage": Old(_crud("members", "klettertreff", ("add", "change", "delete"))),
    "notelists.view": Old(("members.view_membernotelist",)),
    "notelists.manage": Old(_crud("members", "membernotelist", ("add", "change", "delete"))),
    # Excursions
    "excursions.list": Old(("members.list_global_freizeit",), listing=_scoped_list),
    "excursions.view": Old((EXCURSION["view"],), rule="members.view_obj_freizeit"),
    "excursions.edit": Old((EXCURSION["change"],), rule="members.change_obj_freizeit"),
    "excursions.delete": Old((EXCURSION["delete"],), rule="members.delete_obj_freizeit"),
    "excursions.create": Old(("members.add_global_freizeit",)),
    "excursions.view_approval": Old(("members.view_approval_excursion",)),
    "excursions.approve": Old(("members.manage_approval_excursion",)),
    # Statements
    "statements.list": Old(("finance.list_global_statement",), listing=_scoped_list),
    "statements.view": Old((STATEMENT["view"],), rule="finance.view_obj_statement"),
    "statements.view_drafts": Old((STATEMENT["view"],)),
    "statements.edit": Old(
        (STATEMENT["change"],), rule="finance.change_obj_statement", drafts_only=True
    ),
    "statements.edit_submitted": Old((STATEMENT["change"],)),
    "statements.move_excursion": Old(rule="finance.change_obj_statementonexcursionproxy"),
    "statements.delete": Old((STATEMENT["delete"],), rule="finance.delete_obj_statement"),
    "statements.create": Old(("finance.add_global_statement",), rule=_create_statement),
    "statements.process": Old(("finance.process_statementsubmitted",)),
    "statements.manage_paid": Old(("finance.may_manage_confirmed_statements",)),
    "transactions.view": Old(("finance.view_transaction",)),
    "transactions.edit": Old(_crud("finance", "transaction", ("add", "change", "delete"))),
    "ledgers.manage": Old(_crud("finance", "ledger")),
    "rulesets.view": Old(("finance.view_ruleset",)),
    "rulesets.manage": Old(("finance.change_ruleset",)),
    "finance_roles.manage": Old(_crud("finance", "roleassignment")),
    # Mail
    "messages.create": Old(("mailer.add_global_message",)),
    "messages.list": Old(("mailer.list_global_message",), listing=_scoped_list),
    "messages.view": Old((MESSAGE["view"],), rule="mailer.view_obj_message"),
    "messages.edit": Old((MESSAGE["change"],), rule="mailer.change_obj_message"),
    "messages.delete": Old((MESSAGE["delete"],), rule="mailer.delete_obj_message"),
    "mail_templates.manage": Old(("mailer.manage_mailtemplate",)),
    "mail.addresses.manage": Old(_crud("mailer", "emailaddress")),
    "mail.delivery.manage": Old(
        _crud("mailer", "maildeliverystate")
        + _crud("mailer", "deliveryattempt", ("view", "change"))
    ),
    "notifications.manage": Old(("notify.manage_notificationrule",)),
    # Other areas
    "equipment.inventory": Old(("equipment.manage_inventory",)),
    "equipment.lending": Old(("equipment.manage_lending",)),
    "website.manage": Old(
        sum(
            (
                _crud("startpage", model)
                for model in ("post", "section", "faq", "link", "image", "memberonpost")
            ),
            (),
        )
    ),
    "feedback.view": Old(("feedback.view_feedback",)),
    "feedback.manage": Old(_perms("feedback", "change_feedback", "delete_feedback")),
    "events.manage": Old(_crud("ludwigsburgalpin", "termin")),
    "accounts.view": Old(("logindata.view_logindatum",)),
    "accounts.manage": Old(_crud("logindata", "logindatum", ("add", "change", "delete"))),
    "accounts.registration_passwords": Old(_crud("logindata", "registrationpassword")),
    "accounts.tokens": Old(("logindata.create_personalaccesstoken",)),
    "roles.view": Old(
        _perms("logindata", "view_authgroup")
        + _perms("members", "view_permissionmember", "view_permissiongroup")
    ),
    "roles.manage": Old(
        _crud("logindata", "authgroup", ("add", "change", "delete"))
        + _crud("members", "permissionmember", ("add", "change", "delete"))
        + _crud("members", "permissiongroup", ("add", "change", "delete"))
    ),
    "audit.view": Old(("audit.view_auditentry",)),
}


def _old(name):
    capabilities.get(name)
    return LEGACY[name]


def check(user, name, obj=None):
    """Today's answer for ``name``: on ``obj``, or without one at scope ``all``."""
    old = _old(name)
    if name == "kompass.use":
        return old.rule(user, obj)
    if obj is None or (old.rule is None and old.listing is None):
        return bool(old.codenames) and all(user.has_perm(codename) for codename in old.codenames)
    if old.rule is None:
        queryset = type(obj)._base_manager.filter(pk=obj.pk)
        return old.listing(user, queryset).exists()
    if old.drafts_only and obj.submitted:
        return False
    if not all(user.has_perm(codename) for codename in old.requires):
        return False
    target = obj if old.target is None else old.target(obj)
    if callable(old.rule):
        return bool(old.rule(user, target))
    return user.has_perm(old.rule, target)


def queryset(user, name, queryset):
    """The rows of ``queryset`` today's code lets ``user`` ``name``."""
    old = _old(name)
    if old.listing is not None:
        return old.listing(user, queryset)
    allowed = [obj.pk for obj in queryset if check(user, name, obj)]
    return queryset.filter(pk__in=allowed)
