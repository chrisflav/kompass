import json
from datetime import timedelta
from io import StringIO

from contrib.testing import grant_permissions
from contrib.testing import make_member_user
from django.contrib.auth.models import Group as AuthGroup
from django.contrib.auth.models import Permission
from django.contrib.auth.models import User
from django.core.management import call_command
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from finance.store import RoleAssignment
from logindata.access_report import build_report
from logindata.access_report import classify
from logindata.access_report import merges
from members.models import Freizeit
from members.models import GEMEINSCHAFTS_TOUR
from members.models import Group
from members.models import MUSKELKRAFT_ANREISE
from members.models import PermissionGroup
from members.models import PermissionMember


def perm(name):
    app, codename = name.split(".")
    return Permission.objects.get(content_type__app_label=app, codename=codename)


def run(*args):
    out = StringIO()
    call_command("access_report", *args, stdout=out)
    return out.getvalue()


def by_key(rows, key, value):
    return next(row for row in rows if row.get(key) == value)


class ClassifyTestCase(TestCase):
    def test_mapped(self):
        self.assertEqual(
            classify("finance.change_global_statement"),
            ("mapped", ("statements.edit", "statements.edit_submitted")),
        )

    def test_dropped(self):
        for codename in (
            "auth.change_user",
            "equipment.add_item",
            "members.may_manage_waiting_list",
            "members.view_memberunconfirmedproxy",
            "finance.list_global_statementsubmitted",
            "members.add_global_emergencycontact",
            "finance.view_statementsubmitted",
        ):
            with self.subTest(codename):
                self.assertEqual(classify(codename), ("dropped", ()))

    def test_unknown(self):
        for codename in (
            "finance.view_approval",
            "members.view_global_klettertreff",
            "members.may_view_everything",
        ):
            with self.subTest(codename):
                self.assertEqual(classify(codename), ("unknown", ()))

    def test_merges_skip_codenames_without_effect(self):
        found = merges()
        self.assertEqual(
            found["members.manage_logins"],
            ["members.may_invite_as_user", "members.may_set_auth_user"],
        )
        self.assertEqual(
            found["waitinglist.manage"],
            [
                "members.change_global_memberwaitinglist",
                "members.delete_global_memberwaitinglist",
            ],
        )
        self.assertEqual(
            found["trainings.edit"],
            ["members.add_global_membertraining", "members.change_global_membertraining"],
        )
        self.assertNotIn("statements.edit", found)
        self.assertNotIn("members.list", found)

    def test_default_groups_import_cleanly(self):
        """The default groups of the data migrations hold no partial set and nothing
        unknown (section 3.1, step 6), so a fresh database reports nothing to resolve."""
        report = build_report()
        self.assertEqual(
            sorted(group["name"] for group in report["permission_groups"]),
            ["Finance", "Material", "Registrations", "Standard", "Trainings", "Waitinglist"],
        )
        self.assertEqual([row for row in report["co_granted"] if row["partial"]], [])
        self.assertEqual(report["codenames"]["unknown"], [])


class AccessReportTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        # Only the fixtures below, not the default groups of the data migrations.
        AuthGroup.objects.all().delete()
        cls.office_user, cls.office = make_member_user("anna7-office")
        cls.leader_user, cls.leader = make_member_user("bert7-leader")
        cls.plain_user, cls.plain = make_member_user("carl7-plain")
        cls.root = User.objects.create_user(username="dora7-root", is_superuser=True, is_staff=True)
        cls.outsider = User.objects.create_user(username="emil7-out", is_active=False)

        cls.web = AuthGroup.objects.create(name="Website")
        cls.web.permissions.add(perm("startpage.add_post"), perm("logindata.change_logindatum"))
        cls.web.user_set.add(cls.office_user)
        cls.finance = AuthGroup.objects.create(name="Finance")
        for name in ("add", "change", "delete"):
            cls.finance.permissions.add(perm("finance.{}_transaction".format(name)))
        cls.finance.user_set.add(cls.office_user)

        grant_permissions(
            cls.leader_user,
            "members.may_invite_as_user",
            "auth.change_user",
            "finance.view_approval",
            "material.view_materialpart",
        )
        grant_permissions(cls.outsider, "members.add_global_freizeit")

        cls.youth = Group.objects.create(name="Jugend 1")
        cls.youth.leiters.add(cls.leader)
        cls.other = Group.objects.create(name="Jugend 2")

        acl = PermissionMember.objects.create(member=cls.leader)
        acl.view_groups.add(cls.youth, cls.other)
        acl.list_members.add(cls.plain)
        PermissionMember.objects.create(member=cls.plain)
        group_acl = PermissionGroup.objects.create(group=cls.youth)
        group_acl.change_groups.add(cls.other)

        for days in (10, 400):
            excursion = Freizeit.objects.create(
                name="Tour",
                difficulty=1,
                tour_type=GEMEINSCHAFTS_TOUR,
                tour_approach=MUSKELKRAFT_ANREISE,
                date=timezone.now() - timedelta(days=days),
            )
            excursion.jugendleiter.add(cls.leader)
        Freizeit.objects.create(
            name="Ohne",
            difficulty=1,
            tour_type=GEMEINSCHAFTS_TOUR,
            tour_approach=MUSKELKRAFT_ANREISE,
        )

        today = timezone.localdate()
        cls.current = RoleAssignment.objects.create(
            role="kassenwart", member=cls.office, valid_from=today - timedelta(days=30)
        )
        cls.past = RoleAssignment.objects.create(
            role="kassenwart",
            member=cls.leader,
            valid_from=today - timedelta(days=400),
            valid_to=today - timedelta(days=31),
        )

    def setUp(self):
        self.report = build_report()

    def test_permission_groups(self):
        groups = self.report["permission_groups"]
        web = by_key(groups, "permission_group", self.web.pk)
        self.assertEqual(web["name"], "Website")
        self.assertEqual(web["members"], [{"account": self.office_user.pk}])
        self.assertEqual(web["permissions"], ["logindata.change_logindatum", "startpage.add_post"])

    def test_user_permissions_and_proxy_mismatches(self):
        section = self.report["user_permissions"]
        leader = by_key(section["direct"], "account", self.leader_user.pk)
        self.assertIn("auth.change_user", leader["permissions"])
        mismatches = section["proxy_mismatches"]
        self.assertIn(
            {
                "account": self.leader_user.pk,
                "kind": "direct",
                "holds": "auth.change_user",
                "lacks": "logindata.change_logindatum",
            },
            mismatches,
        )
        # the group's copy only shows up for its members' effective permissions
        self.assertIn(
            {
                "account": self.office_user.pk,
                "kind": "effective",
                "holds": "logindata.change_logindatum",
                "lacks": "auth.change_user",
            },
            mismatches,
        )
        self.assertIn(
            {
                "permission_group": self.web.pk,
                "name": "Website",
                "kind": "direct",
                "holds": "logindata.change_logindatum",
                "lacks": "auth.change_user",
            },
            mismatches,
        )

    def test_acl(self):
        acl = self.report["acl"]
        members = acl["permission_member"]
        self.assertEqual((members["rows"], members["rows_in_use"]), (2, 1))
        view_groups = members["fields"]["view_groups"]
        self.assertEqual((view_groups["rows"], view_groups["links"]), (1, 2))
        self.assertEqual(
            view_groups["examples"][0]["holder"],
            {"member": self.leader.pk, "account": self.leader_user.pk},
        )
        self.assertEqual(
            [group["name"] for group in view_groups["examples"][0]["groups"]],
            ["Jugend 1", "Jugend 2"],
        )
        self.assertEqual(
            members["fields"]["list_members"]["examples"][0]["members"],
            [{"member": self.plain.pk, "account": self.plain_user.pk}],
        )
        groups = acl["permission_group"]
        self.assertEqual(groups["fields"]["change_groups"]["links"], 1)
        self.assertEqual(
            groups["fields"]["change_groups"]["examples"][0]["holder"],
            {"group": self.youth.pk, "name": "Jugend 1"},
        )
        self.assertTrue(acl["explicit_member_scope_used"])

    def test_explicit_member_scope_unused(self):
        PermissionMember.list_members.through.objects.all().delete()
        self.assertFalse(build_report()["acl"]["explicit_member_scope_used"])

    def test_examples_are_limited(self):
        report = build_report(examples=0)
        self.assertEqual(
            report["acl"]["permission_member"]["fields"]["view_groups"]["examples"], []
        )

    def test_leaders(self):
        section = self.report["leaders"]
        self.assertEqual(
            section["group_leaders"],
            [
                {
                    "group": self.youth.pk,
                    "name": "Jugend 1",
                    "leaders": [{"member": self.leader.pk, "account": self.leader_user.pk}],
                }
            ],
        )
        excursions = section["excursion_leaders"]
        self.assertEqual((excursions["excursions"], excursions["with_leaders"]), (3, 2))
        self.assertEqual(excursions["leaders"][0]["excursions"], 2)
        roles = section["finance_roles"]
        self.assertEqual([role["id"] for role in roles], [self.past.pk, self.current.pk])
        self.assertFalse(roles[0]["current"])
        self.assertIsNotNone(roles[0]["valid_to"])
        self.assertTrue(roles[1]["current"])
        self.assertIsNone(roles[1]["valid_to"])

    def test_co_granted(self):
        merged = {row["capability"]: row for row in self.report["co_granted"]}
        logins = merged["members.manage_logins"]
        self.assertEqual(logins["decision"], "D6")
        self.assertFalse(logins["only_together"])
        self.assertEqual(
            logins["partial"],
            [
                {
                    "account": self.leader_user.pk,
                    "held": ["members.may_invite_as_user"],
                    "missing": ["members.may_set_auth_user"],
                }
            ],
        )
        website = merged["website.manage"]
        self.assertEqual(website["decision"], "D7")
        self.assertEqual(website["partial"][0]["permission_group"], self.web.pk)
        transactions = merged["transactions.edit"]
        self.assertEqual((transactions["full"], transactions["only_together"]), (1, True))
        self.assertIsNone(merged["ledgers.manage"]["decision"])

    def test_codenames(self):
        section = self.report["codenames"]
        row = by_key(section["granted"], "codename", "finance.add_transaction")
        self.assertEqual(
            row,
            {
                "codename": "finance.add_transaction",
                "status": "mapped",
                "capabilities": ["transactions.edit"],
                "groups": 1,
                "accounts": 0,
            },
        )
        self.assertEqual(section["unknown"], ["finance.view_approval"])
        self.assertEqual(section["dropped"], ["auth.change_user", "material.view_materialpart"])
        self.assertIn("startpage.add_post", section["lossy"])
        self.assertNotIn("members.add_global_freizeit", section["lossy"])

    def test_accounts(self):
        section = self.report["accounts"]
        self.assertEqual(section["superusers"], [{"account": self.root.pk, "active": True}])
        staff = [row["account"] for row in section["staff_with_role_permissions"]]
        self.assertEqual(staff, [self.office_user.pk, self.leader_user.pk])
        without = [row["account"] for row in section["staff_without_role_permissions"]]
        self.assertEqual(without, [self.plain_user.pk, self.root.pk])
        self.assertEqual(
            section["not_staff_with_role_permissions"],
            [{"account": self.outsider.pk, "active": False}],
        )

    def test_json_shape(self):
        report = json.loads(run("--json"))
        self.assertEqual(
            list(report),
            [
                "permission_groups",
                "user_permissions",
                "acl",
                "leaders",
                "co_granted",
                "codenames",
                "accounts",
            ],
        )
        self.assertEqual(list(report["user_permissions"]), ["direct", "proxy_mismatches"])
        self.assertEqual(
            list(report["acl"]),
            ["permission_member", "permission_group", "explicit_member_scope_used"],
        )
        self.assertEqual(len(report["acl"]["permission_group"]["fields"]), 8)
        self.assertEqual(
            list(report["leaders"]), ["group_leaders", "excursion_leaders", "finance_roles"]
        )
        self.assertEqual(
            sorted(report["co_granted"][0]),
            ["capability", "codenames", "decision", "full", "only_together", "partial"],
        )
        self.assertEqual(list(report["codenames"]), ["granted", "unknown", "dropped", "lossy"])
        self.assertNotIn("username", json.dumps(report))

    def test_names(self):
        report = json.loads(run("--json", "--names"))
        self.assertEqual(
            report["permission_groups"][0]["members"],
            [{"account": self.office_user.pk, "username": "anna7-office"}],
        )
        holder = report["acl"]["permission_member"]["fields"]["view_groups"]["examples"][0]
        self.assertEqual(holder["holder"]["username"], "bert7-leader")
        self.assertIn("account {} (anna7-office)".format(self.office_user.pk), run("--names"))

    def test_anonymous_by_default(self):
        out = run().lower()
        for secret in ("anna7", "bert7", "carl7", "dora7", "emil7"):
            self.assertNotIn(secret, out)

    def test_text(self):
        out = run()
        self.assertIn("== Permission groups ==", out)
        self.assertIn('permission group {} "Website"'.format(self.web.pk), out)
        self.assertIn(
            "account {} (direct): holds auth.change_user, lacks logindata.change_logindatum".format(
                self.leader_user.pk
            ),
            out,
        )
        self.assertIn("explicit-member scope (*_members) used (D4): yes", out)
        self.assertIn("e.g. row", out)
        self.assertIn("2 of 3 excursion(s) have leaders, 1 distinct leader(s)", out)
        self.assertIn(" (current)", out)
        self.assertIn("to open", out)
        self.assertIn("members.manage_logins [D6]: PARTIAL in 1 holder(s)", out)
        self.assertIn("transactions.edit [D7]: only granted together", out)
        self.assertIn("activity_categories.manage [D7]: not granted", out)
        self.assertNotIn("ledgers.manage", out)
        self.assertIn("finance.view_approval [unknown]", out)
        self.assertIn("finance.add_transaction [mapped -> transactions.edit]", out)
        self.assertIn(
            "unknown to the mapping (the import would refuse these): finance.view_approval", out
        )
        self.assertIn("account {} (inactive)".format(self.outsider.pk), out)

    def test_text_empty(self):
        AuthGroup.objects.all().delete()
        User.user_permissions.through.objects.all().delete()
        PermissionMember.list_members.through.objects.all().delete()
        User.objects.filter(is_superuser=True).delete()
        out = run()
        self.assertIn("== Permission groups ==\nnone\n", out)
        self.assertIn("explicit-member scope (*_members) used (D4): no", out)
        self.assertIn("unknown to the mapping (the import would refuse these): none", out)
        self.assertIn("dropped on purpose: none", out)
        self.assertIn("feeding a lossy merge: none", out)
        self.assertIn("superusers: 0\n", out)

    def test_changes_nothing(self):
        with CaptureQueriesContext(connection) as queries:
            run("--json")
            run("--names")
        statements = [query["sql"].lstrip().split()[0].upper() for query in queries]
        self.assertTrue(statements)
        self.assertEqual(set(statements) - {"SELECT", "SAVEPOINT", "RELEASE"}, set())
