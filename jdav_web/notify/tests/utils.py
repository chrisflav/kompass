import datetime

from audit.testing import AuditTestMixin
from django.contrib.auth.models import Permission
from django.contrib.auth.models import User
from django.test import override_settings
from django.test import TestCase
from members.models import DIVERSE
from members.models import Group
from members.models import Member
from notify.models import NotificationRule
from notify.triggers import registered
from notify.triggers import Trigger


def member(prename, email, account=False, perms=()):
    m = Member.objects.create(
        prename=prename,
        lastname="Test",
        birth_date=datetime.date(1990, 1, 1),
        email=email,
        gender=DIVERSE,
    )
    if account:
        m.user = User.objects.create_user(username=prename.lower())
        for codename in perms:
            app, name = codename.split(".")
            m.user.user_permissions.add(
                Permission.objects.get(content_type__app_label=app, codename=name)
            )
        m.save()
    return m


#: what an account needs to view every member today
VIEW_MEMBERS = ["members.view_member", "members.view_global_member"]


def context(obj):
    return {"group": "Gruppe {x}", "link": f"https://kompass.example/m/{obj.pk}"}


#: A duty trigger: reaches the leaders of the member's groups, with or without account.
DUTY = Trigger(
    "test.duty",
    Member,
    "Duty",
    "Neu in {group}",
    "NEW_UNCONFIRMED_REGISTRATION",
    view=None,
    dynamic=("leaders_of_object",),
    context=context,
)
#: A configurable trigger: only recipients who may view the member.
VIEWED = Trigger(
    "test.viewed",
    Member,
    "Viewed",
    "Mitglied {group}",
    "NEW_UNCONFIRMED_REGISTRATION",
    view="members.view",
    dynamic=("leaders_of_object",),
    context=context,
)


@override_settings(FRONTEND_BASE_URL="https://kompass.example")
class NotifyTestCase(AuditTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.group = Group.objects.create(name="Gipfelstürmer")
        cls.leader = member("Lea", "lea@example.com")
        cls.boss = member("Bea", "bea@example.com", account=True, perms=VIEW_MEMBERS)
        cls.nobody = member("Nora", "nora@example.com", account=True)
        cls.group.leiters.add(cls.leader)
        cls.subject = member("Sam", "sam@example.com")
        cls.subject.group.add(cls.group)
        cls.board = Group.objects.create(name="Vorstand")
        for m in (cls.boss, cls.nobody, cls.leader):
            m.group.add(cls.board)

    def setUp(self):
        context = registered(DUTY, VIEWED)
        context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)

    def rule(self, trigger, dynamic=(), **kwargs):
        return NotificationRule.objects.create(
            trigger=trigger.name, dynamic=list(dynamic), **kwargs
        )
