"""Today's codenames, and the capabilities they become.

One table for everything that reads the old grants: the report of phase 0
(``manage.py access_report``), the import (:mod:`access.importer`) and its
before/after comparison. A codename either maps to one or more capabilities,
is dropped on purpose (it has no effect in the API or the SPA), or is unknown:
the import refuses a database where an unknown codename is granted.

A capability fed by several codenames is a *merge*. The import grants it only
to a holder of every one of them; a holder of only part of one loses the part,
and the import refuses (section 3.1 of the permission redesign).
"""

from collections import defaultdict

# The mapping from today's codenames to the capabilities of section 2.3 and
# appendix A. A codename may feed several capabilities, a capability may be fed
# by several codenames: that is a merge, granted only where every one of its
# codenames is held, and the import refuses a holder that has only part of one.
_CRUD = ("add", "change", "delete")
_CRUDV = ("add", "change", "delete", "view")


def _each(app, actions, models, capability):
    return {
        "{}.{}_{}".format(app, action, model): (capability,)
        for action in actions
        for model in models
    }


MAPPING = {
    # members
    "members.list_global_member": ("members.list",),
    "members.view_global_member": ("members.view",),
    "members.change_global_member": ("members.edit",),
    "members.delete_global_member": ("members.delete",),
    "members.add_global_member": ("members.create",),
    "members.may_change_member_group": ("members.edit_groups",),
    "members.may_change_organizationals": ("members.edit_organizational",),
    "members.may_see_qualities": ("members.view_qualifications",),
    "members.may_invite_as_user": ("members.manage_logins",),
    "members.may_set_auth_user": ("members.manage_logins",),
    "members.confirm_dav_membership": ("members.confirm_dav",),
    "members.may_manage_all_registrations": (
        "registrations.list",
        "registrations.view",
        "registrations.manage",
        "registrations.delete",
    ),
    "members.list_global_memberwaitinglist": ("waitinglist.list",),
    "members.view_global_memberwaitinglist": ("waitinglist.view",),
    **_each("members", _CRUD, ["global_memberwaitinglist"], "waitinglist.manage"),
    **_each("members", _CRUDV + ("list",), ["global_invitationtogroup"], "waitinglist.manage"),
    "members.view_group": ("groups.list", "groups.view"),
    **_each("members", _CRUD, ["group"], "groups.manage"),
    "members.list_global_membertraining": ("trainings.list",),
    "members.view_global_membertraining": ("trainings.view",),
    **_each("members", ["add", "change"], ["global_membertraining"], "trainings.edit"),
    "members.delete_global_membertraining": ("trainings.delete",),
    "members.manage_success_trainings": ("trainings.record_success",),
    "members.view_trainingcategory": ("training_categories.view",),
    **_each("members", _CRUD, ["trainingcategory"], "training_categories.manage"),
    "members.view_activitycategory": ("activity_categories.view",),
    **_each("members", _CRUD, ["activitycategory"], "activity_categories.manage"),
    "members.view_klettertreff": ("klettertreff.view",),
    **_each("members", _CRUD, ["klettertreff"], "klettertreff.manage"),
    "members.view_membernotelist": ("notelists.view",),
    **_each("members", _CRUD, ["membernotelist"], "notelists.manage"),
    **_each("members", ["view"], ["permissionmember", "permissiongroup"], "roles.view"),
    **_each("members", _CRUD, ["permissionmember", "permissiongroup"], "roles.manage"),
    "members.list_global_freizeit": ("excursions.list",),
    "members.view_global_freizeit": ("excursions.view",),
    "members.change_global_freizeit": ("excursions.edit",),
    "members.delete_global_freizeit": ("excursions.delete",),
    "members.add_global_freizeit": ("excursions.create",),
    "members.view_approval_excursion": ("excursions.view_approval",),
    "members.manage_approval_excursion": ("excursions.approve",),
    # finance
    "finance.list_global_statement": ("statements.list",),
    # Drafts too, as today: the proxy codename for drafts is read by the
    # admin's rules only (PQ3).
    "finance.view_global_statement": ("statements.view", "statements.view_drafts"),
    **_each(
        "finance",
        ["view_global"],
        ["billonstatementproxy", "billonexcursionproxy"],
        "statements.view",
    ),
    "finance.view_global_statementunsubmitted": ("statements.view_drafts",),
    "finance.change_global_statement": ("statements.edit", "statements.edit_submitted"),
    **_each(
        "finance",
        ["change_global"],
        ["billonstatementproxy", "billonexcursionproxy"],
        "statements.edit",
    ),
    "finance.delete_global_statement": ("statements.delete",),
    **_each(
        "finance",
        ["delete_global"],
        ["billonstatementproxy", "billonexcursionproxy"],
        "statements.delete",
    ),
    "finance.add_global_statement": ("statements.create",),
    "finance.process_statementsubmitted": ("statements.process",),
    "finance.may_manage_confirmed_statements": ("statements.manage_paid",),
    "finance.view_transaction": ("transactions.view",),
    **_each("finance", _CRUD, ["transaction"], "transactions.edit"),
    **_each("finance", _CRUDV, ["ledger"], "ledgers.manage"),
    "finance.view_ruleset": ("rulesets.view",),
    "finance.change_ruleset": ("rulesets.manage",),
    **_each("finance", _CRUDV, ["roleassignment"], "finance_roles.manage"),
    # mailer
    "mailer.list_global_message": ("messages.list",),
    "mailer.view_global_message": ("messages.view",),
    "mailer.change_global_message": ("messages.edit",),
    "mailer.delete_global_message": ("messages.delete",),
    "mailer.add_global_message": ("messages.create",),
    "mailer.manage_mailtemplate": ("mail_templates.manage",),
    **_each("mailer", _CRUDV, ["emailaddress"], "mail.addresses.manage"),
    **_each("mailer", _CRUDV, ["maildeliverystate"], "mail.delivery.manage"),
    **_each("mailer", ["view", "change"], ["deliveryattempt"], "mail.delivery.manage"),
    # notify
    "notify.manage_notificationrule": ("notifications.manage",),
    # other areas
    "equipment.manage_inventory": ("equipment.inventory",),
    "equipment.manage_lending": ("equipment.lending",),
    **_each(
        "startpage",
        _CRUDV,
        ["post", "section", "faq", "link", "image", "memberonpost"],
        "website.manage",
    ),
    "feedback.view_feedback": ("feedback.view",),
    **_each("feedback", ["change", "delete"], ["feedback"], "feedback.manage"),
    **_each("ludwigsburgalpin", _CRUDV, ["termin"], "events.manage"),
    "logindata.view_logindatum": ("accounts.view",),
    **_each("logindata", _CRUD, ["logindatum"], "accounts.manage"),
    **_each("logindata", _CRUDV, ["registrationpassword"], "accounts.registration_passwords"),
    "logindata.create_personalaccesstoken": ("accounts.tokens",),
    "audit.view_auditentry": ("audit.view",),
    **_each("logindata", ["view"], ["authgroup"], "roles.view"),
    **_each("logindata", _CRUD, ["authgroup"], "roles.manage"),
}

# Mapped, but only read by the admin's rules or menu, so a holder lacking them
# still gets the whole capability (section 3.1, step 6).
NO_EFFECT = frozenset(
    [
        *_each("members", _CRUDV + ("list",), ["global_invitationtogroup"], ""),
        "members.add_global_memberwaitinglist",
        "finance.view_global_statementunsubmitted",
        *_each(
            "finance",
            ["view_global", "change_global", "delete_global"],
            ["billonstatementproxy", "billonexcursionproxy"],
            "",
        ),
    ]
)

# Section 2.4: dropped on purpose. A granted one is listed, not migrated.
DROPPED_APPS = frozenset(
    [
        "auth",
        "material",
        "oauth2_provider",
        "django_celery_beat",
        "jet",
        "admin",
        "contenttypes",
        "sessions",
        "equipment",
    ]
)
DROPPED = frozenset(
    [
        "members.may_manage_waiting_list",
        "finance.may_edit_submitted_statements",
        "mailer.submit_mails",
        # the admin menu (appendix A, "named but not access checks")
        "finance.view_bill",
        "finance.view_bill_admin",
        "finance.view_statement",
        "members.view_member",
        "members.view_freizeit",
        "members.view_membertraining",
        "members.view_memberwaitinglist",
        "mailer.view_message",
        # the registration proxy's plain codenames
        *_each("members", _CRUDV, ["memberunconfirmedproxy"], ""),
        # Granted by the default group "Feedback" on the Ludwigsburg database,
        # checked nowhere: feedback arrives through the public form, which
        # needs no account, and the responses are written with the feedback
        # (``feedback.change_feedback``). Only view, change and delete of the
        # feedback itself are read by the API and the SPA.
        "feedback.add_feedback",
        *_each("feedback", _CRUDV, ["feedbackresponse"], ""),
        # Granted by "Standard" there, checked nowhere: a climbing meeting's
        # attendees are edited with the meeting, under ``*_klettertreff``.
        *_each("members", _CRUDV, ["klettertreffattendee"], ""),
    ]
)
# Every codename of the proxies and admin inlines, global or plain (the menu)
DROPPED_MODELS = frozenset(
    [
        "finance.bill",
        "finance.billonstatementproxy",
        "finance.billonexcursionproxy",
        "finance.statementunsubmitted",
        "finance.statementsubmitted",
        "finance.statementconfirmed",
        "finance.statementonexcursionproxy",
        "members.emergencycontact",
        "members.newmemberonlist",
        "members.ljpproposal",
    ]
)
_ACTIONS = ("add", "change", "delete", "view", "list")


def classify(codename):
    """``("mapped", capabilities)``, ``("dropped", ())`` or ``("unknown", ())``."""
    if codename in MAPPING:
        return "mapped", MAPPING[codename]
    app, _, name = codename.partition(".")
    if app in DROPPED_APPS or codename in DROPPED:
        return "dropped", ()
    action, _, model = name.partition("_")
    if action in _ACTIONS and app + "." + model.removeprefix("global_") in DROPPED_MODELS:
        return "dropped", ()
    return "unknown", ()


def merges():
    """Every capability fed by more than one codename with an effect."""
    sources = defaultdict(set)
    for codename, capabilities in MAPPING.items():
        if codename not in NO_EFFECT:
            for capability in capabilities:
                sources[capability].add(codename)
    return {cap: sorted(codes) for cap, codes in sorted(sources.items()) if len(codes) > 1}
