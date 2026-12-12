import json

from django.core.management.base import BaseCommand
from logindata.access_report import build_report


def _ref(ref):
    """One account, member, member group or permission group, as text."""
    parts = []
    for key in ("permission_group", "group", "member", "account"):
        if key in ref:
            parts.append("{} {}".format(key.replace("_", " "), ref[key]))
    if ref.get("name") is not None:
        parts.append('"{}"'.format(ref["name"]))
    if ref.get("username") is not None:
        parts.append("({})".format(ref["username"]))
    return " ".join(parts)


def _refs(refs):
    return ", ".join(_ref(ref) for ref in refs) or "-"


class Command(BaseCommand):
    help = (
        "Reports today's permission grants for the permission redesign (phase 0): permission "
        "groups, per-user permissions, member access lists, leaders, finance roles, co-granted "
        "codenames and account flags. Names accounts by id only. Changes nothing."
    )
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument("--json", action="store_true", help="Print the report as JSON.")
        parser.add_argument(
            "--names", action="store_true", help="Show usernames next to account ids."
        )
        parser.add_argument(
            "--examples",
            type=int,
            default=5,
            help="How many example rows to show per access-list field (default 5).",
        )

    def handle(self, *args, **options):
        report = build_report(names=options["names"], examples=options["examples"])
        if options["json"]:
            self.stdout.write(json.dumps(report, indent=2))
            return
        for title, render in (
            ("Permission groups", self.permission_groups),
            ("Per-user permissions", self.user_permissions),
            ("Member access lists (PermissionMember / PermissionGroup)", self.acl),
            ("Leaders and finance roles", self.leaders),
            ("Co-granted codenames (lossy merges)", self.co_granted),
            ("Codenames", self.codenames),
            ("Accounts", self.accounts),
        ):
            self.stdout.write("== {} ==".format(title))
            render(report)
            self.stdout.write("")

    def line(self, text, indent=0):
        self.stdout.write("  " * indent + text)

    def permission_groups(self, report):
        if not report["permission_groups"]:
            self.line("none")
        for group in report["permission_groups"]:
            self.line(_ref(group))
            self.line("members: " + _refs(group["members"]), 1)
            self.line("permissions: " + (", ".join(group["permissions"]) or "-"), 1)

    def user_permissions(self, report):
        section = report["user_permissions"]
        self.line("direct grants on {} account(s)".format(len(section["direct"])))
        for row in section["direct"]:
            self.line("{}: {}".format(_ref(row), ", ".join(row["permissions"])), 1)
        self.line(
            "auth/logindata copies that disagree: {}".format(len(section["proxy_mismatches"]))
        )
        for row in section["proxy_mismatches"]:
            self.line(
                "{} ({}): holds {}, lacks {}".format(
                    _ref(row), row["kind"], row["holds"], row["lacks"]
                ),
                1,
            )

    def acl(self, report):
        section = report["acl"]
        for label in ("permission_member", "permission_group"):
            table = section[label]
            self.line("{}: {} row(s), {} in use".format(label, table["rows"], table["rows_in_use"]))
            for field, usage in table["fields"].items():
                self.line(
                    "{}: {} row(s), {} link(s)".format(field, usage["rows"], usage["links"]), 1
                )
                for example in usage["examples"]:
                    targets = example.get("members", example.get("groups"))
                    self.line(
                        "e.g. row {}: {} -> {}".format(
                            example["row"], _ref(example["holder"]), _refs(targets)
                        ),
                        2,
                    )
        self.line(
            "explicit-member scope (*_members) used (D4): {}".format(
                "yes" if section["explicit_member_scope_used"] else "no"
            )
        )

    def leaders(self, report):
        section = report["leaders"]
        self.line("group leaders: {} group(s) with leaders".format(len(section["group_leaders"])))
        for group in section["group_leaders"]:
            self.line("{}: {}".format(_ref(group), _refs(group["leaders"])), 1)
        excursions = section["excursion_leaders"]
        self.line(
            "excursion leaders: {} of {} excursion(s) have leaders, {} distinct leader(s)".format(
                excursions["with_leaders"], excursions["excursions"], len(excursions["leaders"])
            )
        )
        for leader in excursions["leaders"]:
            self.line(
                "{}: {} excursion(s), last {}".format(
                    _ref(leader), leader["excursions"], leader["last"]
                ),
                1,
            )
        self.line("finance role assignments: {}".format(len(section["finance_roles"])))
        for role in section["finance_roles"]:
            self.line(
                "{} {}: {} to {}{}".format(
                    role["role"],
                    _ref(role),
                    role["valid_from"],
                    role["valid_to"] or "open",
                    " (current)" if role["current"] else "",
                ),
                1,
            )

    def co_granted(self, report):
        for merge in report["co_granted"]:
            granted = merge["full"] or merge["partial"]
            if not granted and not merge["decision"]:
                continue
            if not granted:
                verdict = "not granted"
            elif merge["only_together"]:
                verdict = "only granted together"
            else:
                verdict = "PARTIAL in {} holder(s)".format(len(merge["partial"]))
            decision = " [{}]".format(merge["decision"]) if merge["decision"] else ""
            self.line("{}{}: {}".format(merge["capability"], decision, verdict))
            self.line(
                "{} holder(s) with all of {}".format(merge["full"], ", ".join(merge["codenames"])),
                1,
            )
            for holder in merge["partial"]:
                self.line(
                    "{}: holds {}; lacks {}".format(
                        _ref(holder), ", ".join(holder["held"]), ", ".join(holder["missing"])
                    ),
                    1,
                )

    def codenames(self, report):
        section = report["codenames"]
        self.line("granted codenames: {}".format(len(section["granted"])))
        for row in section["granted"]:
            self.line(
                "{} [{}{}]: {} group(s), {} account(s)".format(
                    row["codename"],
                    row["status"],
                    " -> " + ", ".join(row["capabilities"]) if row["capabilities"] else "",
                    row["groups"],
                    row["accounts"],
                ),
                1,
            )
        self.line(
            "unknown to the mapping (the import would refuse these): "
            + (", ".join(section["unknown"]) or "none")
        )
        self.line("dropped on purpose: " + (", ".join(section["dropped"]) or "none"))
        self.line("feeding a lossy merge: " + (", ".join(section["lossy"]) or "none"))

    def accounts(self, report):
        section = report["accounts"]
        self.line("accounts: {}".format(section["total"]))
        for key, label in (
            ("superusers", "superusers"),
            ("staff_with_role_permissions", "is_staff with a role-relevant permission"),
            ("staff_without_role_permissions", "is_staff without any role-relevant permission"),
            ("not_staff_with_role_permissions", "not is_staff, with a role-relevant permission"),
        ):
            rows = section[key]
            self.line("{}: {}".format(label, len(rows)))
            if rows:
                self.line(
                    ", ".join(_ref(row) + ("" if row["active"] else " (inactive)") for row in rows),
                    1,
                )
