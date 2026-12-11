"""Phase 0 of the permission redesign: a read-only dump of today's grants.

``manage.py access_report`` collects who holds which right, so that the lossy
merges of the redesign (``docs/source/development_manual/permissions-redesign.rst``,
decisions D4, D6 and D7) can be decided on a real section's data. Nothing here
writes to the database.

The report names accounts by id only, and by username only with ``names=True``.
Members appear by id with the id of their account, never with a name, birth
date or contact data. Permission groups, member groups and finance role names
are labels, not personal data, and are shown.
"""

from collections import defaultdict

from django.contrib.auth.models import Group as AuthGroup
from django.contrib.auth.models import User
from django.utils import timezone
from finance.store import RoleAssignment
from members.models import Freizeit
from members.models import Group
from members.models import Member
from members.models import PermissionGroup
from members.models import PermissionMember

# The mapping from today's codenames to the capabilities of section 2.3 and
# appendix A. A codename may feed several capabilities, a capability may be fed
# by several codenames: that is a merge, and the import refuses a holder that
# has only part of one.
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
    "finance.view_global_statement": ("statements.view",),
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


# The decisions that wait for this report, by capability.
DECISIONS = {
    "members.manage_logins": "D6",
    "website.manage": "D7",
    "training_categories.manage": "D7",
    "activity_categories.manage": "D7",
    "mail.delivery.manage": "D7",
    "transactions.edit": "D7",
}

# Section 1.2: the account codenames exist twice, only the ``logindata`` copy counts.
PROXY_PAIRS = [
    ("auth.{}_{}".format(action, model), "logindata.{}_{}".format(action, proxy))
    for model, proxy in (("user", "logindatum"), ("group", "authgroup"))
    for action in ("add", "change", "delete", "view")
]

ACL_FIELDS = [
    "{}_{}".format(level, target)
    for level in ("list", "view", "change", "delete")
    for target in ("members", "groups")
]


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


class Report:
    def __init__(self, names=False, examples=5):
        self.names = names
        self.examples = examples

    # -- references --------------------------------------------------------

    def account(self, user_id):
        ref = {"account": user_id}
        if self.names:
            ref["username"] = self.usernames.get(user_id)
        return ref

    def member(self, member_id):
        ref = {"member": member_id}
        ref.update(self.account(self.member_accounts.get(member_id)))
        return ref

    # -- loading -----------------------------------------------------------

    def load(self):
        users = User.objects.values_list("pk", "username", "is_active", "is_staff", "is_superuser")
        self.users = {pk: (active, staff, su) for pk, _, active, staff, su in users}
        self.usernames = {pk: username for pk, username, *_ in users}
        self.member_group_names = dict(Group.objects.values_list("pk", "name"))
        self.member_accounts = dict(
            Member.all_objects.filter(user__isnull=False).values_list("pk", "user_id")
        )

        def codename(app_label, name):
            return "{}.{}".format(app_label, name)

        self.direct = defaultdict(set)
        for user_id, app, name in User.user_permissions.through.objects.values_list(
            "user_id", "permission__content_type__app_label", "permission__codename"
        ):
            self.direct[user_id].add(codename(app, name))
        self.group_names = dict(AuthGroup.objects.values_list("pk", "name"))
        self.group_perms = {pk: set() for pk in self.group_names}
        for group_id, app, name in AuthGroup.permissions.through.objects.values_list(
            "group_id", "permission__content_type__app_label", "permission__codename"
        ):
            self.group_perms[group_id].add(codename(app, name))
        self.group_members = defaultdict(list)
        self.user_groups = defaultdict(set)
        for user_id, group_id in User.groups.through.objects.values_list("user_id", "group_id"):
            self.group_members[group_id].append(user_id)
            self.user_groups[user_id].add(group_id)

    def effective(self, user_id):
        perms = set(self.direct.get(user_id, ()))
        for group_id in self.user_groups.get(user_id, ()):
            perms |= self.group_perms[group_id]
        return perms

    def holders(self):
        """Each set of codenames the import turns into a role: groups and per-user grants."""
        for group_id, perms in sorted(self.group_perms.items()):
            yield {"permission_group": group_id, "name": self.group_names[group_id]}, perms
        for user_id, perms in sorted(self.direct.items()):
            yield self.account(user_id), perms

    # -- sections ----------------------------------------------------------

    def permission_groups(self):
        return [
            {
                "permission_group": group_id,
                "name": self.group_names[group_id],
                "members": [self.account(pk) for pk in sorted(self.group_members[group_id])],
                "permissions": sorted(perms),
            }
            for group_id, perms in sorted(self.group_perms.items())
        ]

    def user_permissions(self):
        direct = [
            dict(self.account(user_id), permissions=sorted(perms))
            for user_id, perms in sorted(self.direct.items())
        ]
        mismatches = []
        for ref, perms in self.holders():
            mismatches += self._mismatches(ref, perms, "direct")
        for user_id in sorted(self.users):
            mismatches += self._mismatches(
                self.account(user_id), self.effective(user_id), "effective"
            )
        return {"direct": direct, "proxy_mismatches": mismatches}

    def _mismatches(self, ref, perms, kind):
        found = []
        for auth, proxy in PROXY_PAIRS:
            if (auth in perms) != (proxy in perms):
                found.append(
                    dict(
                        ref,
                        kind=kind,
                        holds=auth if auth in perms else proxy,
                        lacks=proxy if auth in perms else auth,
                    )
                )
        return found

    def acl(self):
        result = {}
        for label, model, owner in (
            ("permission_member", PermissionMember, "member_id"),
            ("permission_group", PermissionGroup, "group_id"),
        ):
            rows = {row.pk: row for row in model.objects.all()}
            fields = {}
            used_rows = set()
            for field in ACL_FIELDS:
                through = getattr(model, field).through
                source = "{}_id".format(model._meta.model_name)
                target = "{}_id".format("member" if field.endswith("_members") else "group")
                links = defaultdict(list)
                for row_id, target_id in through.objects.values_list(source, target):
                    links[row_id].append(target_id)
                used_rows |= set(links)
                fields[field] = {
                    "rows": len(links),
                    "links": sum(len(targets) for targets in links.values()),
                    "examples": [
                        self._acl_example(rows[row_id], owner, field, links[row_id])
                        for row_id in sorted(links)[: self.examples]
                    ],
                }
            result[label] = {
                "rows": len(rows),
                "rows_in_use": len(used_rows),
                "fields": fields,
            }
        result["explicit_member_scope_used"] = any(
            result[label]["fields"][field]["links"]
            for label in ("permission_member", "permission_group")
            for field in ACL_FIELDS
            if field.endswith("_members")
        )
        return result

    def member_group(self, group_id):
        return {"group": group_id, "name": self.member_group_names[group_id]}

    def _acl_example(self, row, owner, field, targets):
        if owner == "member_id":
            holder = self.member(row.member_id)
        else:
            holder = self.member_group(row.group_id)
        if field.endswith("_members"):
            listed = {"members": [self.member(pk) for pk in sorted(targets)]}
        else:
            listed = {"groups": [self.member_group(pk) for pk in sorted(targets)]}
        return dict({"row": row.pk, "holder": holder, "field": field}, **listed)

    def leaders(self):
        today = timezone.localdate()
        by_group = defaultdict(list)
        for group_id, member_id in Group.leiters.through.objects.values_list(
            "group_id", "member_id"
        ):
            by_group[group_id].append(member_id)
        group_leaders = [
            dict(
                self.member_group(group_id),
                leaders=[self.member(pk) for pk in sorted(by_group[group_id])],
            )
            for group_id in sorted(by_group)
        ]
        led = defaultdict(list)
        excursions = Freizeit.objects.count()
        through = Freizeit.jugendleiter.through
        for member_id, date in through.objects.values_list("member_id", "freizeit__date"):
            led[member_id].append(date)
        excursion_leaders = {
            "excursions": excursions,
            "with_leaders": through.objects.values("freizeit_id").distinct().count(),
            "leaders": [
                dict(
                    self.member(member_id),
                    excursions=len(dates),
                    last=max(dates).date().isoformat(),
                )
                for member_id, dates in sorted(led.items())
            ],
        }
        roles = [
            dict(
                self.member(role.member_id),
                id=role.pk,
                role=role.role,
                valid_from=role.valid_from.isoformat(),
                valid_to=role.valid_to.isoformat() if role.valid_to else None,
                current=role.valid_from <= today
                and (role.valid_to is None or today <= role.valid_to),
            )
            for role in RoleAssignment.objects.order_by("role", "valid_from", "pk")
        ]
        return {
            "group_leaders": group_leaders,
            "excursion_leaders": excursion_leaders,
            "finance_roles": roles,
        }

    def co_granted(self):
        result = []
        holders = list(self.holders())
        for capability, codenames in merges().items():
            full, partial = 0, []
            for ref, perms in holders:
                held = [code for code in codenames if code in perms]
                if len(held) == len(codenames):
                    full += 1
                elif held:
                    partial.append(
                        dict(ref, held=held, missing=[c for c in codenames if c not in perms])
                    )
            result.append(
                {
                    "capability": capability,
                    "decision": DECISIONS.get(capability),
                    "codenames": codenames,
                    "full": full,
                    "partial": partial,
                    "only_together": not partial,
                }
            )
        return result

    def codenames(self):
        groups = defaultdict(int)
        users = defaultdict(int)
        for perms in self.group_perms.values():
            for code in perms:
                groups[code] += 1
        for perms in self.direct.values():
            for code in perms:
                users[code] += 1
        granted = []
        for code in sorted(set(groups) | set(users)):
            status, capabilities = classify(code)
            granted.append(
                {
                    "codename": code,
                    "status": status,
                    "capabilities": list(capabilities),
                    "groups": groups[code],
                    "accounts": users[code],
                }
            )
        lossy = merges()
        return {
            "granted": granted,
            "unknown": [row["codename"] for row in granted if row["status"] == "unknown"],
            "dropped": [row["codename"] for row in granted if row["status"] == "dropped"],
            "lossy": [
                row["codename"]
                for row in granted
                if any(cap in lossy for cap in row["capabilities"])
            ],
        }

    def accounts(self):
        superusers, with_role, without_role, not_staff = [], [], [], []
        for user_id, (active, staff, su) in sorted(self.users.items()):
            relevant = any(classify(code)[0] == "mapped" for code in self.effective(user_id))
            ref = dict(self.account(user_id), active=active)
            if su:
                superusers.append(ref)
            if staff:
                (with_role if relevant else without_role).append(ref)
            elif relevant:
                not_staff.append(ref)
        return {
            "total": len(self.users),
            "superusers": superusers,
            "staff_with_role_permissions": with_role,
            "staff_without_role_permissions": without_role,
            "not_staff_with_role_permissions": not_staff,
        }

    def build(self):
        self.load()
        return {
            "permission_groups": self.permission_groups(),
            "user_permissions": self.user_permissions(),
            "acl": self.acl(),
            "leaders": self.leaders(),
            "co_granted": self.co_granted(),
            "codenames": self.codenames(),
            "accounts": self.accounts(),
        }


def build_report(names=False, examples=5):
    return Report(names=names, examples=examples).build()
