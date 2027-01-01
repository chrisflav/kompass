import datetime

from django.conf import settings
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from finance.models import Bill
from finance.models import Ledger
from finance.models import Statement
from finance.models import Transaction
from mailer.models import Attachment
from mailer.models import Message
from members.models import DIVERSE
from members.models import EmergencyContact
from members.models import Freizeit
from members.models import GEMEINSCHAFTS_TOUR
from members.models import Group
from members.models import Intervention
from members.models import InvitationToGroup
from members.models import LJPProposal
from members.models import Member
from members.models import MemberTraining
from members.models import MemberWaitingList
from members.models import TrainingCategory

from ..models import BASE_ROLE
from ..models import Grant
from ..models import RELATIONS_ROLE
from ..models import Role
from ..models import RoleAssignment


def make_member(name, groups=(), user=None, confirmed=True):
    member = Member.objects.create(
        prename=name,
        lastname="Test",
        birth_date=datetime.date(2000, 1, 1),
        email=settings.TEST_MAIL,
        gender=DIVERSE,
        confirmed=confirmed,
        user=user,
    )
    member.group.set(groups)
    return member


def make_user(name, **kwargs):
    kwargs.setdefault("is_staff", True)
    return User.objects.create_user(username=name, password="secret", **kwargs)


def make_excursion(name, leaders=(), groups=()):
    excursion = Freizeit.objects.create(
        name=name, tour_type=GEMEINSCHAFTS_TOUR, kilometers_traveled=1, difficulty=1
    )
    excursion.jugendleiter.set(leaders)
    excursion.groups.set(groups)
    return excursion


def make_role(*grants, name=None, **kwargs):
    """A role with ``grants``: ``"cap"``, ``"cap@scope"``, or ``("cap@groups", groups)``
    for the scope that names them."""
    role = Role.objects.create(name=name or "Rolle {}".format(Role.objects.count()), **kwargs)
    for grant in grants:
        groups = ()
        if isinstance(grant, tuple):
            grant, groups = grant
        capability, _, scope = grant.partition("@")
        row = Grant.objects.create(role=role, capability=capability, scope=scope)
        row.groups.set(groups)
    return role


def assign(role, **subject):
    return RoleAssignment.objects.create(role=role, **subject)


class AccessFixture:
    """Three groups, a group leader (of A) and an excursion leader with
    accounts, members of each group, a registration, a waiter, excursions led
    directly and through a group, statements, bills, transactions, messages,
    trainings and an emergency contact."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.group_a = Group.objects.create(name="A")
        cls.group_b = Group.objects.create(name="B")
        cls.group_c = Group.objects.create(name="C")
        cls.user = make_user("leiter")
        cls.leader = make_member("Leiter", groups=[cls.group_c], user=cls.user)
        cls.group_a.leiters.add(cls.leader)
        cls.other_user = make_user("tourleiter")
        cls.tour_leader = make_member("Tourleiter", user=cls.other_user)
        cls.member_a = make_member("Anna", groups=[cls.group_a])
        cls.member_b = make_member("Bert", groups=[cls.group_b])
        cls.member_ab = make_member("Clara", groups=[cls.group_a, cls.group_b])
        cls.registration_a = make_member("Dora", groups=[cls.group_a], confirmed=False)
        cls.registration_b = make_member("Emil", groups=[cls.group_b], confirmed=False)

        cls.waiter_a = MemberWaitingList.objects.create(
            prename="Wanda",
            lastname="Test",
            birth_date=datetime.date(2012, 1, 1),
            email=settings.TEST_MAIL,
            gender=DIVERSE,
        )
        cls.waiter_b = MemberWaitingList.objects.create(
            prename="Willi",
            lastname="Test",
            birth_date=datetime.date(2012, 1, 1),
            email=settings.TEST_MAIL,
            gender=DIVERSE,
        )
        today = timezone.localdate()
        InvitationToGroup.objects.create(waiter=cls.waiter_a, group=cls.group_a, date=today)
        InvitationToGroup.objects.create(waiter=cls.waiter_b, group=cls.group_b, date=today)

        # Led by the leader: directly, and through group A. Not led: the third.
        cls.excursion_led = make_excursion("Direkt", leaders=[cls.leader])
        cls.excursion_group = make_excursion("Gruppe", groups=[cls.group_a])
        cls.excursion_other = make_excursion("Fremd", leaders=[cls.tour_leader])

        cls.statement_own = Statement.objects.create(
            short_description="Eigene", created_by=cls.leader
        )
        cls.statement_led = Statement.objects.create(
            short_description="Gruppe", excursion=cls.excursion_group
        )
        cls.statement_other = Statement.objects.create(
            short_description="Fremd", excursion=cls.excursion_other, created_by=cls.tour_leader
        )
        cls.bill = Bill.objects.create(
            statement=cls.statement_led, short_description="Hütte", amount=10
        )
        cls.other_bill = Bill.objects.create(
            statement=cls.statement_other, short_description="Bahn", amount=5
        )
        ledger = Ledger.objects.create(name="Kasse")
        cls.transaction = Transaction.objects.create(
            statement=cls.statement_own, member=cls.leader, ledger=ledger, amount=1, reference="x"
        )
        cls.message_own = Message.objects.create(
            subject="Eigene", content="x", created_by=cls.leader
        )
        cls.message_other = Message.objects.create(
            subject="Fremd", content="x", created_by=cls.tour_leader
        )
        cls.attachment = Attachment.objects.create(
            msg=cls.message_own, f=SimpleUploadedFile("a.txt", b"x")
        )
        category = TrainingCategory.objects.create(name="Kurs", permission_needed=False)
        cls.training_own = MemberTraining.objects.create(
            member=cls.leader, title="Eigen", category=category
        )
        cls.training_other = MemberTraining.objects.create(
            member=cls.member_a, title="Fremd", category=category
        )
        cls.contact = EmergencyContact.objects.create(
            member=cls.member_a, prename="Not", lastname="Fall", email=settings.TEST_MAIL
        )
        cls.ljp = LJPProposal.objects.create(
            excursion=cls.excursion_group,
            title="LJP",
            goal_strategy="x",
            category=LJPProposal.LJP_EDUCATIONAL,
            goal=LJPProposal.LJP_PARTICIPATION,
        )
        cls.intervention = Intervention.objects.create(
            ljp_proposal=cls.ljp, date_start=timezone.now(), duration=2, activity="x"
        )
        # The accounts start without roles: not even the base role, which
        # every account with Kompass access holds.
        RoleAssignment.objects.all().delete()
        Role.objects.filter(origin__in=[BASE_ROLE, RELATIONS_ROLE]).delete()

    def holder(self, *grants, user=None):
        """``user`` (the group leader's account by default), holding ``grants``
        through a role assigned to the account."""
        user = user or self.user
        assign(make_role(*grants), user=user)
        return User.objects.get(pk=user.pk)
