import datetime

from django.contrib.auth.models import AnonymousUser
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.test import RequestFactory
from django.test import TestCase
from django.utils import timezone
from finance.models import Bill
from finance.models import Statement
from finance.models import StatementSubmitted
from finance.models import Transaction
from mailer.models import Attachment
from mailer.models import Message
from members.models import EmergencyContact
from members.models import Freizeit
from members.models import Group
from members.models import Intervention
from members.models import LJPProposal
from members.models import Member
from members.models import MemberTraining
from members.models import MemberUnconfirmedProxy
from members.models import MemberWaitingList

from .. import adapters
from .. import capabilities
from .. import policy
from ..models import Grant
from ..models import RoleAssignment
from ..policy import Grants
from ..scopes import Scope
from ..scopes import ScopeGrant
from .fixtures import AccessFixture
from .fixtures import assign
from .fixtures import make_member
from .fixtures import make_role
from .fixtures import make_user


class GrantsTestCase(AccessFixture, TestCase):
    def grants(self, *grants, **kwargs):
        return Grants.for_user(self.holder(*grants), **kwargs)

    def assertAllowed(self, grants, capability, allowed, model):
        """``can`` on every object of ``model`` is ``allowed``, and ``q``
        filters exactly those."""
        objects = list(model._base_manager.all())
        self.assertEqual(
            {obj for obj in objects if grants.can(capability, obj)}, set(allowed), capability
        )
        filtered = model._base_manager.filter(grants.q(capability, model))
        self.assertEqual(set(filtered), set(allowed), capability)
        self.assertEqual(filtered.count(), len(set(allowed)), "no duplicate rows")

    def test_covers_asks_for_a_scope_reaching_the_wanted_one(self):
        named = ("members.view@groups", [self.group_a])
        assign(make_role(named, "members.edit@led_groups", "members.create"), user=self.user)
        grants = Grants.for_user(self.user)
        only_a = ScopeGrant(Scope.GROUPS, frozenset({self.group_a.pk}))
        both = ScopeGrant(Scope.GROUPS, frozenset({self.group_a.pk, self.group_b.pk}))
        self.assertTrue(grants.covers("members.view", only_a))
        self.assertTrue(grants.covers("members.list", only_a))  # view implies list
        self.assertFalse(grants.covers("members.view", both))
        # Leading a group is not naming it: leadership changes.
        self.assertFalse(grants.covers("members.edit", only_a))
        self.assertFalse(grants.covers("members.delete", only_a))
        # A capability without scopes is held or not.
        self.assertTrue(grants.covers("members.create", only_a))
        self.assertFalse(grants.covers("members.edit_groups", only_a))

    def test_nothing_without_roles(self):
        grants = Grants.for_user(self.user)
        for name in capabilities.REGISTRY:
            self.assertFalse(grants.can(name), name)
            self.assertFalse(grants.can(name, self.statement_own), name)
            self.assertEqual(grants.scopes(name), set())
        self.assertFalse(Member._base_manager.filter(grants.q("members.view")).exists())
        self.assertFalse(Member._base_manager.filter(grants.q("members.create")).exists())

    def test_anonymous_and_inactive_hold_nothing(self):
        assign(make_role("members.view@all"), user=self.user)
        inactive = User.objects.get(pk=self.user.pk)
        inactive.is_active = False
        for user in (AnonymousUser(), None, inactive):
            with self.subTest(user=user), self.assertNumQueries(0):
                grants = Grants.for_user(user)
                self.assertFalse(grants.can("members.view"))
                self.assertFalse(grants.can("members.view", self.member_a))
                self.assertIsNone(grants.member)

    def test_superuser_holds_everything_but_kompass_use(self):
        superuser = make_user("root", is_superuser=True, is_staff=False)
        with self.assertNumQueries(2):
            grants = Grants.for_user(superuser)
        for name in capabilities.REGISTRY:
            self.assertEqual(grants.can(name), name != "kompass.use", name)
        self.assertTrue(grants.can("members.delete", self.member_b))
        self.assertEqual(grants.q("statements.view"), policy.Q())
        # Even at scope all, a confirmed member is no registration.
        self.assertFalse(grants.can("registrations.view", self.member_b))
        self.assertAllowed(
            grants, "registrations.view", [self.registration_a, self.registration_b], Member
        )
        self.assertEqual(grants.scopes("members.view"), {Scope.ALL})
        # A superuser without Kompass access stays without (contrib/api/auth.py).
        assign(make_role("kompass.use"), user=superuser)
        self.assertTrue(Grants.for_user(superuser).can("kompass.use"))

    def test_loading_costs_two_queries(self):
        assign(make_role("members.view@all", "statements.view@own"), user=self.user)
        user = User.objects.get(pk=self.user.pk)
        # The member, and the grants.
        with self.assertNumQueries(2):
            Grants.for_user(user)
        # The member is loaded now; the grants, and one more when grants name groups.
        named = ("members.edit@groups", [self.group_b])
        assign(make_role(named, "members.edit@led_groups"), user=self.user)
        with self.assertNumQueries(2):
            grants = Grants.for_user(user)
        loaded = Member.objects.prefetch_related("group").filter(
            pk__in=[self.member_a.pk, self.leader.pk]
        )
        members = {member.pk: member for member in loaded}
        member_a, leader = members[self.member_a.pk], members[self.leader.pk]
        # Leadership is loaded on the first check that needs it, once. The
        # object's groups come from the prefetch.
        with self.assertNumQueries(1):
            self.assertTrue(grants.can("members.edit", member_a))
            self.assertFalse(grants.can("members.edit", leader))

    def test_scope_less_capability(self):
        grants = self.grants("statements.process")
        self.assertTrue(grants.can("statements.process"))
        self.assertTrue(grants.can("statements.process", self.statement_other))
        self.assertEqual(grants.scopes("statements.process"), {Scope.ALL})
        self.assertEqual(grants.q("statements.process"), policy.Q())
        grants.check("statements.process")
        with self.assertRaisesMessage(PermissionDenied, "statements.edit_submitted"):
            grants.check("statements.edit_submitted")

    def test_check_names_the_capability(self):
        grants = self.grants("members.view@self")
        grants.check("members.view", self.leader)
        with self.assertRaises(PermissionDenied) as raised:
            grants.check("members.view", self.member_a)
        self.assertEqual(str(raised.exception), "members.view")

    def test_unknown_capability(self):
        grants = self.grants("members.view@all")
        for call in (grants.can, grants.q, grants.scopes):
            with self.assertRaises(KeyError):
                call("members.fly")

    def test_rows_that_dont_fit_the_registry_grant_nothing(self):
        role = make_role()
        for capability, scope in [
            ("members.fly", ""),
            ("statements.process", "all"),
            ("members.view", ""),
            ("members.view", "own"),
        ]:
            Grant.objects.create(role=role, capability=capability, scope=scope)
        assign(role, user=self.user)
        grants = Grants.for_user(self.user)
        self.assertFalse(grants.can("statements.process"))
        self.assertFalse(grants.can("members.view"))

    def test_without_object_any_scope(self):
        grants = self.grants("members.view@self", "statements.edit@own")
        self.assertTrue(grants.can("members.view"))
        self.assertEqual(grants.scopes("members.view"), {Scope.SELF})
        self.assertEqual(grants.scopes("statements.edit"), {Scope.OWN})
        self.assertFalse(grants.can("members.edit"))

    def test_all(self):
        grants = self.grants("members.view@all", "members.view@self")
        self.assertAllowed(grants, "members.view", Member._base_manager.all(), Member)
        self.assertEqual(grants.q("members.view"), policy.Q())

    def test_self(self):
        grants = self.grants("members.edit@self", "trainings.view@self")
        self.assertAllowed(grants, "members.edit", [self.leader], Member)
        self.assertAllowed(grants, "trainings.view", [self.training_own], MemberTraining)

    def test_own(self):
        grants = self.grants("statements.view@own", "messages.edit@own")
        self.assertAllowed(grants, "statements.view", [self.statement_own], Statement)
        self.assertAllowed(grants, "messages.edit", [self.message_own], Message)

    def test_led_groups(self):
        grants = self.grants(
            "members.view@led_groups",
            "registrations.view@led_groups",
            "groups.view@led_groups",
            "waitinglist.view@led_groups",
        )
        led = [self.member_a, self.member_ab, self.registration_a]
        self.assertAllowed(grants, "members.view", led, Member)
        # Registrations are the unconfirmed members only.
        self.assertAllowed(grants, "registrations.view", [self.registration_a], Member)
        self.assertAllowed(grants, "groups.view", [self.group_a], Group)
        self.assertAllowed(grants, "waitinglist.view", [self.waiter_a], MemberWaitingList)

    def test_led_excursions_directly_and_through_a_group(self):
        grants = self.grants(
            "excursions.edit@led_excursions",
            "statements.view@led_excursions",
            "statements.move_excursion@led_excursions",
        )
        led = [self.excursion_led, self.excursion_group]
        self.assertAllowed(grants, "excursions.edit", led, Freizeit)
        self.assertAllowed(grants, "statements.move_excursion", led, Freizeit)
        self.assertAllowed(grants, "statements.view", [self.statement_led], Statement)

    def test_named_groups(self):
        grants = self.grants(("members.delete@groups", [self.group_b]))
        self.assertEqual(grants.scopes("members.delete"), {Scope.GROUPS})
        self.assertAllowed(
            grants, "members.delete", [self.member_b, self.member_ab, self.registration_b], Member
        )
        grants = self.grants(("registrations.manage@groups", [self.group_b]))
        self.assertAllowed(grants, "registrations.manage", [self.registration_b], Member)

    def test_scopes_add_up(self):
        grants = self.grants(
            "members.view@self", ("members.view@groups", [self.group_b]), "members.view@own"
        )
        self.assertAllowed(
            grants,
            "members.view",
            [self.leader, self.member_b, self.member_ab, self.registration_b],
            Member,
        )

    def test_relation_scopes_need_a_member(self):
        user = make_user("ohne")
        grants = Grants.for_user(
            self.holder(
                "members.view@self",
                "statements.view@own",
                "groups.view@led_groups",
                "excursions.view@led_excursions",
                user=user,
            )
        )
        self.assertIsNone(grants.member)
        self.assertTrue(grants.can("members.view"))
        self.assertAllowed(grants, "members.view", [], Member)
        self.assertAllowed(grants, "statements.view", [], Statement)
        self.assertAllowed(grants, "groups.view", [], Group)
        self.assertAllowed(grants, "excursions.view", [], Freizeit)

    def test_view_implies_list(self):
        grants = self.grants("members.view@led_groups", "members.list@self")
        self.assertEqual(grants.scopes("members.list"), {Scope.LED_GROUPS, Scope.SELF})
        self.assertAllowed(
            grants,
            "members.list",
            [self.leader, self.member_a, self.member_ab, self.registration_a],
            Member,
        )
        # Not the other way round.
        self.assertEqual(grants.scopes("members.view"), {Scope.LED_GROUPS})

    def test_related_objects(self):
        grants = self.grants(
            "statements.view@led_excursions",
            "statements.edit@own",
            "messages.view@own",
            "excursions.view@led_excursions",
            "members.view@led_groups",
        )
        self.assertAllowed(grants, "statements.view", [self.bill], Bill)
        self.assertAllowed(grants, "statements.edit", [self.transaction], Transaction)
        self.assertAllowed(grants, "messages.view", [self.attachment], Attachment)
        self.assertAllowed(grants, "excursions.view", [self.ljp], LJPProposal)
        self.assertAllowed(grants, "excursions.view", [self.intervention], Intervention)
        self.assertAllowed(grants, "members.view", [self.contact], EmergencyContact)

    def test_proxies_answer_for_their_model(self):
        grants = self.grants("registrations.view@led_groups", "statements.view@own")
        registration = MemberUnconfirmedProxy.objects.get(pk=self.registration_a.pk)
        self.assertTrue(grants.can("registrations.view", registration))
        self.assertEqual(
            list(MemberUnconfirmedProxy.objects.filter(grants.q("registrations.view"))),
            [registration],
        )
        self.statement_own.status = Statement.SUBMITTED
        self.statement_own.save()
        submitted = StatementSubmitted.objects.get()
        self.assertTrue(grants.can("statements.view", submitted))

    def new_statements(self):
        free = Statement(created_by=self.leader)
        led = Statement(created_by=self.leader, excursion=self.excursion_group)
        other = Statement(created_by=self.leader, excursion=self.excursion_other)
        return free, led, other

    def test_creating_statements_for_led_excursions(self):
        grants = self.grants("statements.create@led_excursions")
        free, led, other = self.new_statements()
        self.assertFalse(grants.can("statements.create", free))
        self.assertTrue(grants.can("statements.create", led))
        self.assertFalse(grants.can("statements.create", other))
        self.assertAllowed(grants, "statements.create", [self.statement_led], Statement)

    def test_creating_free_statements(self):
        grants = self.grants("statements.create@own")
        free, led, other = self.new_statements()
        self.assertTrue(grants.can("statements.create", free))
        self.assertFalse(grants.can("statements.create", led))
        self.assertFalse(grants.can("statements.create", other))
        # As a filter: one's own statements of no excursion.
        self.assertAllowed(grants, "statements.create", [self.statement_own], Statement)

    def test_no_adapter(self):
        grants = self.grants("members.view@self")
        with self.assertRaisesMessage(LookupError, "auth.user"):
            grants.can("members.view", self.user)
        with self.assertRaises(LookupError):
            grants.q("members.view", User)
        # An adapter without the scope's relation: no objects.
        self.assertFalse(grants.can("members.view", self.statement_own))
        self.assertFalse(Statement.objects.filter(grants.q("members.view", Statement)).exists())
        self.assertRaises(LookupError, adapters.for_model, Grant)

    def test_module_functions(self):
        user = self.holder("members.view@self")
        self.assertTrue(policy.can(user, "members.view", self.leader))
        policy.check(user, "members.view", self.leader)
        with self.assertRaises(PermissionDenied):
            policy.check(user, "members.view", self.member_a)
        self.assertEqual(list(Member.objects.filter(policy.q(user, "members.view"))), [self.leader])


class SubjectsTestCase(AccessFixture, TestCase):
    def test_account_member_and_group(self):
        assign(make_role("members.view@all"), user=self.user)
        assign(make_role("excursions.create"), member=self.leader)
        assign(make_role("statements.process"), group=self.group_c)
        assign(make_role("transactions.view"), group=self.group_a)
        assign(make_role("ledgers.manage"), user=self.other_user)
        assign(make_role("rulesets.view"), member=self.tour_leader)
        grants = Grants.for_user(self.user)
        for name in ("members.view", "excursions.create", "statements.process"):
            self.assertTrue(grants.can(name), name)
        # Leading group A is not being in it; the others are other people's.
        for name in ("transactions.view", "ledgers.manage", "rulesets.view"):
            self.assertFalse(grants.can(name), name)

    def test_member_without_account(self):
        member = make_member("Ehemalig", groups=[self.group_c])
        assign(make_role("statements.process"), member=member)
        self.assertFalse(Grants.for_user(self.other_user).can("statements.process"))

    def test_account_without_member_gets_only_its_own(self):
        user = make_user("konto")
        assign(make_role("members.create"), user=user)
        assign(make_role("statements.process"), group=self.group_c)
        grants = Grants.for_user(user)
        self.assertTrue(grants.can("members.create"))
        self.assertFalse(grants.can("statements.process"))

    def test_several_roles_add_up(self):
        assign(make_role("members.view@self"), user=self.user)
        assign(make_role("members.view@led_groups"), member=self.leader)
        grants = Grants.for_user(self.user)
        self.assertEqual(grants.scopes("members.view"), {Scope.SELF, Scope.LED_GROUPS})


class ValidityTestCase(AccessFixture, TestCase):
    def test_dates(self):
        today = timezone.localdate()
        day = datetime.timedelta(days=1)
        assign(make_role("statements.process"), user=self.user, valid_from=today + day)
        assign(make_role("ledgers.manage"), user=self.user, valid_from=today - day, valid_to=today)
        assign(
            make_role("transactions.view"),
            member=self.leader,
            valid_from=today - 2 * day,
            valid_to=today - day,
        )
        cases = {
            today - 2 * day: {"transactions.view"},
            today - day: {"transactions.view", "ledgers.manage"},
            today: {"ledgers.manage"},
            None: {"ledgers.manage"},
            today + day: {"statements.process"},
        }
        names = ("statements.process", "ledgers.manage", "transactions.view")
        for when, expected in cases.items():
            with self.subTest(when):
                grants = Grants.for_user(self.user, day=when)
                self.assertEqual({name for name in names if grants.can(name)}, expected)

    def test_group_assignment_dates(self):
        today = timezone.localdate()
        assign(
            make_role("statements.process"),
            group=self.group_c,
            valid_from=today - datetime.timedelta(days=10),
            valid_to=today - datetime.timedelta(days=1),
        )
        self.assertFalse(Grants.for_user(self.user).can("statements.process"))
        self.assertTrue(
            Grants.for_user(self.user, day=today - datetime.timedelta(days=5)).can(
                "statements.process"
            )
        )

    def test_sources_are_equal(self):
        for source in (RoleAssignment.OIDC, RoleAssignment.MIGRATION):
            role = make_role("members.create")
            RoleAssignment.objects.create(role=role, user=self.other_user, source=source)
        self.assertTrue(Grants.for_user(self.other_user).can("members.create"))


class RequestTestCase(AccessFixture, TestCase):
    def test_computed_once_per_request(self):
        assign(make_role("members.create"), user=self.user)
        request = RequestFactory().get("/")
        request.user = self.user
        grants = Grants.for_request(request)
        with self.assertNumQueries(0):
            self.assertIs(Grants.for_request(request), grants)
        self.assertTrue(grants.can("members.create"))
        request.user = self.other_user
        self.assertFalse(Grants.for_request(request).can("members.create"))
