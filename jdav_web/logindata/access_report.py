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

from access.mapping import MAPPING  # noqa: F401 (the report's callers read it here)
from access.mapping import classify
from access.mapping import merges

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
