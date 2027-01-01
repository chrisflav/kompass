import datetime

from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.db import transaction
from django.test import TestCase
from members.models import Group

from ..models import Grant
from ..models import Role
from ..models import RoleAssignment
from .fixtures import make_member
from .fixtures import make_role
from .fixtures import make_user

DAY = datetime.date(2026, 3, 1)


class RoleTestCase(TestCase):
    def test_str(self):
        role = make_role("members.view@all", "members.create", name="Büro")
        self.assertEqual(str(role), "Büro")
        self.assertEqual(
            sorted(str(grant) for grant in role.grants.all()),
            ["members.create", "members.view@all"],
        )

    def test_one_role_assigned_on_signup(self):
        # The import flags the role made from "Standard".
        Role.objects.update(assign_on_signup=False)
        first = make_role(assign_on_signup=True)
        first.full_clean()
        second = Role(name="Zweite", assign_on_signup=True)
        with self.assertRaises(ValidationError) as raised:
            second.full_clean()
        self.assertIn("assign_on_signup", raised.exception.message_dict)
        second.assign_on_signup = False
        second.full_clean()

    def test_keys_are_unique_but_optional(self):
        make_role(key="kassenwart")
        make_role()
        make_role()
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_role(key="kassenwart")


class GrantTestCase(TestCase):
    def grant(self, capability, scope=""):
        return Grant(role=make_role(), capability=capability, scope=scope)

    def test_valid(self):
        self.grant("members.view", "led_groups").full_clean()
        self.grant("statements.process").full_clean()

    def test_invalid(self):
        cases = [
            ("members.fly", "", "capability"),
            ("statements.process", "all", "scope"),
            ("members.view", "", "scope"),
            ("members.view", "own", "scope"),
        ]
        for capability, scope, field in cases:
            with self.subTest(capability, scope=scope):
                with self.assertRaises(ValidationError) as raised:
                    self.grant(capability, scope).full_clean()
                self.assertIn(field, raised.exception.message_dict)


class RoleAssignmentTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.role = make_role(name="Kassenwart")
        cls.user = make_user("kasse")
        cls.group = Group.objects.create(name="Vorstand")
        cls.member = make_member("Kasse")

    def test_subjects(self):
        for subject in ({"user": self.user}, {"group": self.group}, {"member": self.member}):
            assignment = RoleAssignment.objects.create(role=self.role, **subject)
            self.assertEqual(assignment.subject, next(iter(subject.values())))
            self.assertEqual(str(assignment), f"Kassenwart: {assignment.subject}")
            self.assertEqual(assignment.source, RoleAssignment.MANUAL)

    def test_exactly_one_subject(self):
        for subject in ({}, {"user": self.user, "member": self.member}):
            with self.subTest(subject):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    RoleAssignment.objects.create(role=self.role, **subject)

    def test_deleting_a_subject_deletes_its_assignments(self):
        # On MySQL and MariaDB, CASCADE on a nullable column would first set
        # it to NULL, which the constraint refuses (cascade_subject).
        kept = RoleAssignment.objects.create(role=self.role, user=make_user("bleibt"))
        for subject in (self.user, self.group, self.member):
            with self.subTest(type(subject).__name__):
                field, pk = type(subject).__name__.lower(), subject.pk
                RoleAssignment.objects.create(role=self.role, **{field: subject})
                RoleAssignment.objects.create(role=make_role(), **{field: subject})
                subject.delete()
                self.assertFalse(RoleAssignment.objects.filter(**{field: pk}).exists())
        self.assertEqual(list(RoleAssignment.objects.all()), [kept])
        # A queryset delete too.
        type(kept.user).objects.filter(pk=kept.user.pk).delete()
        self.assertFalse(RoleAssignment.objects.exists())

    def test_end_not_before_start(self):
        assignment = RoleAssignment(
            role=self.role, user=self.user, valid_from=DAY, valid_to=DAY - datetime.timedelta(1)
        )
        with self.assertRaises(ValidationError) as raised:
            assignment.full_clean()
        self.assertIn("valid_to", raised.exception.message_dict)
        assignment.valid_to = DAY
        assignment.full_clean()

    def test_valid_at_includes_both_ends(self):
        closed = RoleAssignment.objects.create(
            role=self.role, user=self.user, valid_from=DAY, valid_to=DAY + datetime.timedelta(9)
        )
        open_ended = RoleAssignment.objects.create(
            role=self.role, member=self.member, valid_from=DAY + datetime.timedelta(5)
        )
        cases = {
            DAY - datetime.timedelta(1): set(),
            DAY: {closed},
            DAY + datetime.timedelta(5): {closed, open_ended},
            DAY + datetime.timedelta(9): {closed, open_ended},
            DAY + datetime.timedelta(10): {open_ended},
        }
        for day, expected in cases.items():
            with self.subTest(day):
                self.assertEqual(set(RoleAssignment.objects.valid_at(day)), expected)

    def test_valid_at_defaults_to_today(self):
        current = RoleAssignment.objects.create(role=self.role, user=self.user)
        RoleAssignment.objects.create(role=self.role, user=self.user, valid_from=DAY, valid_to=DAY)
        self.assertEqual(list(RoleAssignment.objects.valid_at()), [current])
