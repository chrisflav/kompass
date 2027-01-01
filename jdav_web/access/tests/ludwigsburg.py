"""The grants of the Ludwigsburg database, as ``manage.py access_report`` showed
them on 2027-01-01 (Kompass 3.1.1), rebuilt for the parity tests.

Accounts, members and groups are named by the ids of the report. What the report
doesn't say (which accounts have a member, which members are in which group) is
made up, and kept small. One account is added that the report doesn't have:
"11 ohne Superuser" holds the permission groups of account 11 without being a
superuser, so that the groups "Finance", "Trainings" and "Registrations", held
by account 11 only, are compared for someone they make a difference for.
"""

import datetime

from django.conf import settings
from django.contrib.auth.models import Group as AuthGroup
from django.contrib.auth.models import Permission
from django.contrib.contenttypes.models import ContentType
from django.utils import timezone
from finance.models import Statement
from mailer.models import Message
from members.models import DIVERSE
from members.models import Group
from members.models import InvitationToGroup
from members.models import MemberTraining
from members.models import MemberWaitingList
from members.models import PermissionMember
from members.models import TrainingCategory

from .fixtures import make_excursion
from .fixtures import make_member
from .fixtures import make_user

PERMISSION_GROUPS = {
    "Registrierungsbearbeiter:innen": """
        members.add_memberunconfirmedproxy members.change_memberunconfirmedproxy
        members.delete_memberunconfirmedproxy members.may_manage_all_registrations
        members.view_memberunconfirmedproxy""",
    "Standard": """
        finance.add_global_statement finance.add_global_statementunsubmitted
        finance.view_statement finance.view_statementunsubmitted mailer.add_global_message
        mailer.change_global_message mailer.delete_global_message mailer.list_global_message
        mailer.view_global_message mailer.view_message members.add_global_freizeit
        members.add_klettertreff members.add_klettertreffattendee members.add_membernotelist
        members.add_newmemberonlist members.change_global_member
        members.change_global_newmemberonlist members.change_klettertreff
        members.change_klettertreffattendee members.change_membernotelist
        members.change_newmemberonlist members.delete_global_freizeit
        members.delete_global_member members.delete_global_newmemberonlist
        members.delete_klettertreff members.delete_klettertreffattendee
        members.delete_membernotelist members.delete_newmemberonlist
        members.list_global_freizeit members.list_global_member
        members.list_global_newmemberonlist members.may_manage_all_registrations
        members.view_freizeit members.view_global_freizeit members.view_global_member
        members.view_global_newmemberonlist members.view_klettertreff
        members.view_klettertreffattendee members.view_member members.view_membernotelist
        members.view_memberunconfirmedproxy members.view_memberwaitinglist
        members.view_newmemberonlist""",
    "Finance": """
        finance.add_ledger finance.add_transaction finance.change_global_statement
        finance.change_global_statementsubmitted finance.change_ledger
        finance.change_transaction finance.delete_ledger finance.delete_transaction
        finance.may_manage_confirmed_statements finance.process_statementsubmitted
        finance.view_bill finance.view_global_statement finance.view_global_statementsubmitted
        finance.view_ledger finance.view_statementsubmitted finance.view_transaction
        members.list_global_freizeit members.view_global_freizeit""",
    "Waitinglist": """
        members.change_global_memberwaitinglist members.delete_global_memberwaitinglist
        members.list_global_memberwaitinglist members.view_global_memberwaitinglist
        members.view_memberwaitinglist""",
    "Trainings": """
        members.add_global_membertraining members.add_trainingcategory
        members.change_global_member members.change_global_membertraining
        members.change_trainingcategory members.delete_trainingcategory
        members.list_global_member members.list_global_membertraining
        members.view_global_member members.view_global_membertraining
        members.view_trainingcategory""",
    "Registrations": """
        members.change_memberunconfirmedproxy members.delete_memberunconfirmedproxy
        members.may_manage_all_registrations members.view_memberunconfirmedproxy""",
    "Material": """
        material.add_materialcategory material.add_materialpart material.add_ownership
        material.change_materialcategory material.change_materialpart
        material.change_ownership material.delete_materialcategory
        material.delete_materialpart material.delete_ownership material.view_materialcategory
        material.view_materialpart material.view_ownership members.list_global_member""",
    "Feedback": """
        feedback.add_feedback feedback.add_feedbackresponse feedback.change_feedback
        feedback.change_feedbackresponse feedback.delete_feedback
        feedback.delete_feedbackresponse feedback.view_feedback feedback.view_feedbackresponse""",
}

EVERYONE = [2, 4, 10, 11, 14, 16, 18, 19, 21, 23, 24, 26, 30, 31, 34, 35, 37, 39]
GROUP_MEMBERS = {
    "Standard": EVERYONE,
    "Waitinglist": EVERYONE,
    "Finance": [11],
    "Trainings": [11],
    "Registrations": [11],
    "Material": [11, 16, 24],
    "Feedback": [44],
}
DIRECT = {17: ["ludwigsburgalpin.add_termin", "ludwigsburgalpin.change_termin",
               "ludwigsburgalpin.delete_termin"]}  # fmt: skip
#: What the operator grants after the dry run on the report's grants: account
#: 17 holds add, change and delete of the events without view, and the import
#: grants ``events.manage`` only with all four, so it refuses until then.
RESOLVED = {17: ["ludwigsburgalpin.view_termin"]}
ACCOUNTS = sorted(set(EVERYONE) | {1, 17, 42, 43, 44})
SUPERUSERS = {1, 4, 11, 24}
#: The made-up account holding account 11's groups without being a superuser.
ELEVEN = "11 ohne Superuser"
#: A made-up account without Kompass access, whose member leads an excursion.
NO_ACCESS = "ohne Kompass-Zugang"

#: Member id -> account id, for the members the report names with an account.
MEMBERS = {92: 11, 115: 2, 118: 1, 127: 10, 131: 14, 148: 19, 178: 23, 186: 18, 216: 21,
           221: 24, 244: 30, 245: 26, 364: 37, 377: 34, 402: 35, 420: 39}  # fmt: skip
#: Member groups by the report's id, with their leaders (member ids).
GROUPS = {
    2: ("Jugendleiter", [92]),
    6: ("CrazyClimbaz", [92, 115]),
    8: ("Alpenfuechse", [245, 420]),
    17: ("Kletterkobolde", [178, 244]),
    19: ("Sektionsjugend", [92]),
    21: ("Neue Gruppe", [393, 402, 427]),
    22: ("Verwaltungsteilnehmende", [92]),
}


def permission(codename):
    """The ``Permission`` row of ``codename``. A few of the report's are left
    over from earlier versions (plain ``add_newmemberonlist``): made here."""
    app_label, name = codename.split(".")
    try:
        return Permission.objects.get(content_type__app_label=app_label, codename=name)
    except Permission.DoesNotExist:
        model = name.split("_", 1)[1]
        content_type = ContentType.objects.get(app_label=app_label, model=model)
        return Permission.objects.create(content_type=content_type, codename=name, name=name)


class LudwigsburgFixture:
    """The report's grants, and a few objects of every kind around them.
    With ``resolved`` (the default), also what the operator grants after the
    dry run (:data:`RESOLVED`)."""

    resolved = True

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.accounts = {}
        for pk in ACCOUNTS:
            cls.accounts[pk] = make_user(f"konto{pk}", is_superuser=pk in SUPERUSERS)
        cls.accounts[ELEVEN] = make_user("konto11b")
        cls.accounts[NO_ACCESS] = make_user("konto50", is_staff=False)
        # Accounts 16 and 31 get a member the report doesn't show, 42 a member in no group.
        cls.members = {}
        for member_id, account in sorted(MEMBERS.items()) + [(1016, 16), (1031, 31), (1042, 42)]:
            cls.members[member_id] = make_member(f"M{member_id}", user=cls.accounts[account])
        cls.members[1050] = make_member("M1050", user=cls.accounts[NO_ACCESS])
        for member_id in (393, 427):
            cls.members[member_id] = make_member(f"M{member_id}")
        cls.members[1011] = make_member("M1011", user=cls.accounts[ELEVEN])
        cls.groups = {}
        for group_id, (name, leaders) in GROUPS.items():
            group, _ = Group.objects.get_or_create(name=name)
            group.leiters.set([cls.members[pk] for pk in leaders])
            cls.groups[group_id] = group
        for pk in (92, 1011):
            cls.members[pk].group.add(cls.groups[2], cls.groups[22])
        for pk in (178, 244, 115, 1016):
            cls.members[pk].group.add(cls.groups[2])

        for name, codenames in PERMISSION_GROUPS.items():
            group, _ = AuthGroup.objects.get_or_create(name=name)
            group.permissions.set([permission(code) for code in codenames.split()])
            for pk in GROUP_MEMBERS.get(name, ()):
                cls.accounts[pk].groups.add(group)
                if pk == 11:
                    cls.accounts[ELEVEN].groups.add(group)
        for pk, codenames in DIRECT.items():
            cls.accounts[pk].user_permissions.set([permission(code) for code in codenames])
        if cls.resolved:
            for pk, codenames in RESOLVED.items():
                cls.accounts[pk].user_permissions.add(*(permission(code) for code in codenames))
        for member_id in (178, 244):
            acl = PermissionMember.objects.create(member=cls.members[member_id])
            for field in ("list_groups", "view_groups", "change_groups", "delete_groups"):
                getattr(acl, field).set([cls.groups[17]])

        # Objects: members in and outside group 17, registrations, a waiter
        # invited to group 17, excursions, statements, messages, trainings.
        kobold = make_member("Kobold", groups=[cls.groups[17]])
        fuchs = make_member("Fuchs", groups=[cls.groups[8]])
        neu = make_member("Neu", groups=[cls.groups[17]], confirmed=False)
        fremd = make_member("Fremd", groups=[cls.groups[8]], confirmed=False)
        cls.objects_members = [kobold, fuchs, neu, fremd, cls.members[178], cls.members[92]]
        cls.objects_registrations = [neu, fremd]
        waiter = MemberWaitingList.objects.create(
            prename="Warte",
            lastname="Test",
            birth_date=datetime.date(2015, 1, 1),
            email=settings.TEST_MAIL,
            gender=DIVERSE,
        )
        InvitationToGroup.objects.create(
            waiter=waiter, group=cls.groups[17], date=timezone.localdate()
        )
        other_waiter = MemberWaitingList.objects.create(
            prename="Warte2",
            lastname="Test",
            birth_date=datetime.date(2015, 1, 1),
            email=settings.TEST_MAIL,
            gender=DIVERSE,
        )
        cls.objects_waiters = [waiter, other_waiter]
        cls.objects_groups = [cls.groups[17], cls.groups[8], cls.groups[2]]
        kobolde = make_excursion("Kobolde", leaders=[cls.members[178]], groups=[cls.groups[17]])
        fuechse = make_excursion("Füchse", groups=[cls.groups[8]])
        jl = make_excursion("JL", leaders=[cls.members[92], cls.members[1050]])
        cls.objects_excursions = [kobolde, fuechse, jl]
        cls.objects_statements = [
            Statement.objects.create(short_description="Frei", created_by=cls.members[178]),
            Statement.objects.create(
                short_description="Kobolde", excursion=kobolde, status=Statement.SUBMITTED
            ),
            Statement.objects.create(
                short_description="Füchse", excursion=fuechse, created_by=cls.members[245]
            ),
            Statement.objects.create(short_description="JL", excursion=jl),
        ]
        cls.objects_messages = [
            Message.objects.create(subject="A", content="x", created_by=cls.members[178]),
            Message.objects.create(subject="B", content="x", created_by=cls.members[92]),
        ]
        category = TrainingCategory.objects.create(name="Kurs", permission_needed=False)
        cls.objects_trainings = [
            MemberTraining.objects.create(member=cls.members[178], title="T", category=category),
            MemberTraining.objects.create(member=kobold, title="U", category=category),
        ]
