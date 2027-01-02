"""The import and the new evaluator, against the Ludwigsburg report.

``LudwigsburgReportTestCase`` runs the import on the report's grants as they
are: it refuses, because one account holds part of a merged capability.
``LudwigsburgImportTestCase`` runs it once that is resolved: nobody loses a
right, and the rights gained are exactly the ones the migration report lists.
``LudwigsburgParityTestCase`` compares the old evaluator (:mod:`access.legacy`,
today's codenames, rules and lists) with the new one on the imported roles,
for every account, capability and object of the fixture, and accepts only the
differences named in :data:`INTENDED`.
"""

import io

from django.contrib.auth.models import Group as AuthGroup
from django.contrib.auth.models import User
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from finance.models import Statement
from finance.store import RoleAssignment as FinanceRole
from logindata.models import SIGNUP_GROUP
from members.models import PermissionMember

from .. import capabilities
from .. import importer
from .. import legacy
from ..models import Role
from ..models import RoleAssignment
from ..policy import Grants
from ..scopes import Scope
from .fixtures import make_role
from .ludwigsburg import ELEVEN
from .ludwigsburg import LudwigsburgFixture
from .ludwigsburg import permission
from .ludwigsburg import RESOLVED

#: What the import adds, by account: members 178 and 244 have access lists on
#: group 17 at every level, and ``registrations.view`` implies
#: ``registrations.list`` (they lead group 17, so their list shows the same
#: registrations either way).
#: The Finance group holds ``view_global_statement`` without
#: ``list_global_statement``, and ``statements.view`` implies ``statements.list``
#: (D8): every statement is listed, as each could be opened already.
WIDENINGS = {
    11: ["finance.list_global_statement"],
    23: ["registrations.list@groups({g17})"],
    30: ["registrations.list@groups({g17})"],
    ELEVEN: ["finance.list_global_statement"],
}

#: The differences of the new evaluator from the old one, as
#: ``(account, capability, object, old, new)``, the object ``None`` for the
#: capability at scope ``all``.
INTENDED = {
    # The Finance group's statement list (WIDENINGS): every statement.
    (ELEVEN, "statements.list", None, False, True),
    *(
        (ELEVEN, "statements.list", statement, False, True)
        for statement in (
            "Statement:Frei",
            "Statement:Kobolde@Kobolde",
            "Statement:Füchse@Füchse",
            "Statement:JL@JL",
        )
    ),  # fmt: skip
    # X1: the training list no longer follows the member list ACL; the detail
    # of member Kobold's training answered 403 to the holders of the access
    # lists on group 17 already.
    (23, "trainings.list", "MemberTraining:U", True, False),
    (30, "trainings.list", "MemberTraining:U", True, False),
    # X2: a group leader's statement list shows the statements of the
    # excursions of their groups, which they could open already.
    (30, "statements.list", "Statement:Kobolde@Kobolde", False, True),
    (39, "statements.list", "Statement:Füchse@Füchse", False, True),
}


def grants_of(role):
    return {
        str(importer.GrantSpec(g.capability, g.scope, frozenset(x.pk for x in g.groups.all())))
        for g in role.grants.all()
    }


def obj_locked(name, obj, user):
    if name == "statements.edit":
        return obj.submitted
    if name == "statements.delete":
        return obj.submitted and not user.is_superuser
    return False


def label(obj):
    """A name for ``obj`` that doesn't depend on ids: its first named field."""
    attr = next(
        a for a in ("short_description", "prename", "name", "subject", "title") if hasattr(obj, a)
    )
    excursion = getattr(obj, "excursion", None) if attr == "short_description" else None
    suffix = f"@{excursion.name}" if excursion is not None else ""
    return f"{type(obj).__name__}:{getattr(obj, attr)}{suffix}"


class ImportMixin:
    def state(self):
        return (
            sorted(Role.objects.values_list("pk", "name", "origin")),
            sorted(RoleAssignment.objects.values_list("pk", "role_id", "origin")),
        )

    def widenings(self):
        groups = {"g17": self.groups[17].pk}
        return {
            self.accounts[pk].pk: [right.format(**groups) for right in rights]
            for pk, rights in WIDENINGS.items()
        }


class LudwigsburgReportTestCase(ImportMixin, LudwigsburgFixture, TestCase):
    """The report's grants before the operator resolved the dry run."""

    resolved = False

    def test_a_part_of_a_merged_capability_is_lost_and_refused(self):
        state = self.state()
        comparison = importer.run(dry_run=True)
        self.assertEqual(
            comparison.lost(),
            {
                self.accounts[17].pk: [
                    f"ludwigsburgalpin.{action}_termin" for action in ("add", "change", "delete")
                ]
            },
        )
        self.assertNotIn(self.accounts[17].pk, comparison.gained())
        with self.assertRaises(importer.ImportRefused):
            importer.run()
        self.assertEqual(self.state(), state)
        # The sync doesn't widen either: account 17 gets no events.manage.
        self.assertFalse(Grants.for_user(self.accounts[17]).can_all("events.manage"))
        # What the operator grants after reading the dry run resolves it.
        for pk, codenames in RESOLVED.items():
            self.accounts[pk].user_permissions.add(*(permission(code) for code in codenames))
        self.assertFalse(importer.run().refused)
        self.assertTrue(Grants.for_user(self.accounts[17]).can_all("events.manage"))

    def test_dry_run_command_lists_the_loss(self):
        out = io.StringIO()
        with self.assertRaises(CommandError):
            call_command("access_import", "--dry-run", stdout=out)
        lost = out.getvalue().split("== Lost")[1].split("==\n", 1)[1].split("\n\n")[0]
        self.assertIn(f"account {self.accounts[17].pk}: ludwigsburgalpin.add_termin", lost)


class LudwigsburgImportTestCase(ImportMixin, LudwigsburgFixture, TestCase):
    def test_nobody_loses_a_right(self):
        comparison = importer.run()
        self.assertFalse(comparison.refused, comparison.text())
        self.assertEqual(comparison.lost(), {})
        self.assertEqual(comparison.unknown, {})

    def test_the_widenings_are_the_listed_ones(self):
        comparison = importer.run(dry_run=True)
        self.assertEqual(comparison.gained(), self.widenings())

    def test_the_training_list_loss_is_listed_as_not_compared(self):
        # X1: not a right the comparison models, so listed apart, not refused.
        comparison = importer.run(dry_run=True)
        right = f"trainings.list@groups({self.groups[17].pk})"
        self.assertEqual(
            comparison.unchecked, {self.accounts[23].pk: [right], self.accounts[30].pk: [right]}
        )
        text = comparison.text()
        section = text.split("== Not compared")[1].split("\n\n")[0]
        self.assertIn(f"account {self.accounts[23].pk}: {right}", section)
        self.assertIn("Result: ok", text)

    def test_every_account_keeps_its_rights(self):
        comparison = importer.run(dry_run=True)
        eleven = self.accounts[ELEVEN].pk
        old, new = comparison.accounts[eleven]
        self.assertIn("finance.process_statementsubmitted", old)
        self.assertLessEqual(old, new)
        self.assertIn("kompass.use", new)

    def test_the_roles(self):
        importer.run()
        standard = Role.objects.get(origin__startswith="auth.group:", name="Standard")
        self.assertTrue(standard.assign_on_signup)
        self.assertEqual(
            grants_of(standard),
            {
                "excursions.create",
                "excursions.delete@all",
                "excursions.list@all",
                "excursions.view@all",
                "klettertreff.manage",
                "klettertreff.view",
                "members.delete@all",
                "members.edit@all",
                "members.list@all",
                "members.view@all",
                "messages.create",
                "messages.delete@all",
                "messages.edit@all",
                "messages.list@all",
                "messages.view@all",
                "notelists.manage",
                "notelists.view",
                "registrations.delete@all",
                "registrations.list@all",
                "registrations.manage@all",
                "registrations.view@all",
                "statements.create@led_excursions",
                "statements.create@own",
            },
        )
        # Account 17's direct grants: a personal role.
        personal = RoleAssignment.objects.get(
            user=self.accounts[17], origin__startswith="auth.user:"
        )
        self.assertEqual(grants_of(personal.role), {"events.manage"})
        # The access lists of members 178 and 244, to the members.
        acl = RoleAssignment.objects.get(member=self.members[178]).role
        self.assertEqual(
            grants_of(acl),
            {
                f"{name}@groups({self.groups[17].pk})"
                for name in (
                    "members.list",
                    "members.view",
                    "members.edit",
                    "members.delete",
                    "registrations.view",
                    "registrations.manage",
                    "registrations.delete",
                )
            },
        )
        # The base role, held by every account with Kompass access without
        # an assignment.
        base = Role.objects.get(origin="kompass")
        self.assertFalse(base.assignments.exists())
        self.assertTrue(Grants.for_user(self.accounts[42]).can("kompass.use"))
        self.assertTrue(Grants.for_user(self.accounts[42]).can("members.view", self.members[1042]))

    def test_a_rerun_changes_nothing(self):
        importer.run()
        before = list(RoleAssignment.objects.values_list("pk", "role_id", "origin"))
        roles = list(Role.objects.values_list("pk", "name"))
        importer.run()
        self.assertEqual(
            list(RoleAssignment.objects.values_list("pk", "role_id", "origin")), before
        )
        self.assertEqual(list(Role.objects.values_list("pk", "name")), roles)

    def test_a_rerun_follows_the_old_tables_and_leaves_manual_roles(self):
        Role.objects.filter(name="Finance").delete()
        manual = make_role("members.view@all", name="Finance")
        RoleAssignment.objects.create(role=manual, user=self.accounts[2])
        importer.run()
        self.accounts[2].groups.clear()
        importer.run()
        self.assertFalse(
            RoleAssignment.objects.filter(user=self.accounts[2], source="migration").exists()
        )
        self.assertTrue(RoleAssignment.objects.filter(role=manual).exists())
        # The imported "Finance" makes way for the manual one.
        self.assertTrue(
            Role.objects.filter(origin__startswith="auth.group:", name="Finance (Import)").exists()
        )

    def test_refuses_a_member_scoped_access_list_and_writes_nothing(self):
        state = self.state()
        acl = PermissionMember.objects.get(member=self.members[178])
        acl.view_members.add(self.members[92])
        with self.assertRaises(importer.ImportRefused) as refused:
            importer.run()
        lost = refused.exception.comparison.lost()
        self.assertEqual(
            lost[self.accounts[23].pk],
            [
                f"{name}@members({self.members[92].pk})"
                for name in ("members.view", "registrations.view")
            ],
        )
        self.assertEqual(self.state(), state)

    def test_refuses_an_unknown_codename(self):
        self.accounts[2].user_permissions.add(permission("members.view_emergencycontact"))
        self.accounts[2].user_permissions.add(permission("startpage.view_post"))
        comparison = importer.run(dry_run=True)
        self.assertFalse(comparison.unknown)
        # A codename of a model the mapping doesn't know.
        self.accounts[2].user_permissions.add(permission("notify.view_notificationrule"))
        comparison = importer.run(dry_run=True)
        self.assertEqual(
            comparison.unknown, {"notify.view_notificationrule": [f"account {self.accounts[2].pk}"]}
        )
        with self.assertRaises(importer.ImportRefused):
            importer.run()

    def test_finance_roles(self):
        import datetime

        member = self.members[92]
        FinanceRole.objects.create(
            role="kassenwart",
            member=member,
            valid_from=datetime.date(2020, 1, 1),
            valid_to=datetime.date(2024, 12, 31),
        )
        FinanceRole.objects.create(
            role="kassenwart", member=self.members[393], valid_from=datetime.date(2025, 1, 1)
        )
        comparison = importer.run()
        self.assertFalse(comparison.refused)
        role = Role.objects.get(key="kassenwart")
        self.assertFalse(role.grants.exists())
        for day in (
            datetime.date(2019, 12, 31),
            datetime.date(2020, 1, 1),
            datetime.date(2024, 12, 31),
            datetime.date(2025, 1, 1),
            datetime.date(2030, 1, 1),
        ):
            holders = set(role.assignments.valid_at(day).values_list("member_id", flat=True))
            self.assertEqual(holders, set(FinanceRole.roles_at(day).get("kassenwart", ())), day)

    def test_names_are_unique(self):
        # A permission group named like the base role: the base role keeps its name.
        group = AuthGroup.objects.create(name="Kompass")
        importer.run()
        self.assertEqual(Role.objects.get(origin="kompass").name, "Kompass")
        self.assertEqual(Role.objects.get(origin=f"auth.group:{group.pk}").name, "Kompass (Import)")

    def test_the_text_of_every_section(self):
        comparison = importer.Comparison(
            accounts={1: ({"a"}, {"a"})},
            unknown={},
            dropped={},
            finance_lost=["kassenwart: member 1, 2020-01-01 to open"],
            finance_gained=["kassenwart: member 2, 2020-01-01 to open"],
        )
        text = comparison.text()
        self.assertIn("finance role kassenwart: member 1", text)
        self.assertIn("finance role kassenwart: member 2", text)
        self.assertIn("REFUSED", text)

    def test_dry_run_command(self):
        state = self.state()
        out = io.StringIO()
        call_command("access_import", "--dry-run", stdout=out)
        text = out.getvalue()
        self.assertIn("Result: ok", text)
        self.assertIn(f"registrations.list@groups({self.groups[17].pk})", text)
        self.assertIn("feedback.add_feedbackresponse", text)
        self.assertNotIn("konto", text)
        self.assertEqual(self.state(), state)
        call_command("access_import", "--names", stdout=io.StringIO())
        self.assertTrue(Role.objects.filter(name="Feedback").exists())

    def test_command_refuses(self):
        PermissionMember.objects.get(member=self.members[178]).view_members.add(self.members[92])
        for args in (["--dry-run"], []):
            out = io.StringIO()
            with self.assertRaises(CommandError):
                call_command("access_import", *args, stdout=out)
            self.assertIn("REFUSED", out.getvalue())


class LudwigsburgParityTestCase(ImportMixin, LudwigsburgFixture, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        importer.run()

    def objects_for(self, capability, user=None):
        adapter = capability.adapter or capability.model
        if adapter == "members.member.registration":
            return self.objects_registrations
        if adapter == "finance.statement.new":
            # The statement the account is about to create: of no excursion,
            # or of one of two excursions (led by member 178, or by 92).
            member = getattr(user, "member", None)
            if member is None:
                return []
            kobolde, _fuechse, jl = self.objects_excursions
            return [
                Statement(short_description="neu", created_by=member),
                Statement(short_description="neu", created_by=member, excursion=kobolde),
                Statement(short_description="neu", created_by=member, excursion=jl),
            ]
        return {
            "members.member": self.objects_members,
            "members.memberwaitinglist": self.objects_waiters,
            "members.group": self.objects_groups,
            "members.membertraining": self.objects_trainings,
            "members.freizeit": self.objects_excursions,
            "finance.statement": self.objects_statements,
            "mailer.message": self.objects_messages,
        }[adapter]

    def decisions(self, user):
        """``{(capability, label): decision}`` of both evaluators for ``user``.

        Without an object, the new side is the capability at its widest scope
        (``all``, or every scope of ``statements.create``); capabilities no
        codename grants (``statements.move_excursion``) are asked with an
        object only. The draft lock of ``statements.edit`` and
        ``statements.delete`` is part of the old answer and a guard on the new
        side, so it is applied to the new answer here as the guards do.
        """
        user = User.objects.get(pk=user.pk)
        grants = Grants.for_user(user)
        old, new = {}, {}
        for capability in capabilities.CAPABILITIES:
            name = capability.name
            if name == "kompass.use" or legacy.LEGACY[name].codenames:
                old[name, None] = legacy.check(user, name)
                if capability.scoped:
                    wanted = {Scope(g.scope) for g in importer.full_scope(name)}
                    held = grants.scopes(name)
                    new[name, None] = Scope.ALL in held or wanted <= held
                else:
                    new[name, None] = grants.can(name)
            if not capability.scoped:
                continue
            for obj in self.objects_for(capability, user):
                key = name, label(obj)
                old[key] = legacy.check(user, name, obj)
                new[key] = grants.can(name, obj)
                # The draft lock, as the guards apply it: to everyone for
                # edit, to everyone but superusers for delete (today the lock
                # is in the rule, which a superuser's has_perm skips).
                if obj_locked(name, obj, user):
                    new[key] = False
        return old, new

    def test_every_decision(self):
        differences = set()
        for pk, user in self.accounts.items():
            old, new = self.decisions(user)
            for key in old:
                if old[key] != new[key]:
                    differences.add((pk, *key, old[key], new[key]))
        self.assertEqual(differences, INTENDED)

    def test_every_list(self):
        intended = {(pk, name, label) for pk, name, label, _old, _new in INTENDED if label}
        for pk, user in self.accounts.items():
            user = User.objects.get(pk=user.pk)
            grants = Grants.for_user(user)
            for capability in capabilities.CAPABILITIES:
                if not capability.name.endswith(".list"):
                    continue
                objects = self.objects_for(capability)
                model = type(objects[0])
                queryset = model._base_manager.filter(pk__in=[obj.pk for obj in objects])
                old = set(legacy.queryset(user, capability.name, queryset))
                new = set(queryset.filter(grants.q(capability.name)))
                differing = {(pk, capability.name, label(obj)) for obj in old ^ new}
                with self.subTest(account=pk, capability=capability.name):
                    self.assertLessEqual(differing, intended)


class SignupGroupCaseTestCase(TestCase):
    """``assign_on_signup`` is decided like ``is_signup_group``: by the database's own
    comparison, not Python's, so a sign-up group renamed to a different case is still
    flagged. Skipped where the database compares names by case (SQLite)."""

    def test_the_role_is_flagged_for_a_name_that_differs_only_in_case(self):
        group = AuthGroup.objects.get(name=SIGNUP_GROUP)
        group.name = SIGNUP_GROUP.lower()
        group.save()
        same = AuthGroup.objects.filter(pk=group.pk, name=SIGNUP_GROUP).exists()
        if not same:  # pragma: no cover - only where names compare by case
            self.skipTest("this database compares names by case")
        importer.run()
        role = Role.objects.get(origin=f"auth.group:{group.pk}")
        self.assertTrue(role.assign_on_signup)
