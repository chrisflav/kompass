"""Object permissions ask the cached global permission first.

``has_global_perm`` is answered from the user's permission cache, the
per-object predicates (``is_leader``, ``may_view``, ``leads_excursion``, …)
query the database. A user holding the global permission must get the answer
without any of those queries, and one without it must still get the answer
the per-object predicate gives.
"""

from contrib.testing import make_member_user
from django.contrib.auth.models import Permission
from django.contrib.auth.models import User
from django.contrib.contenttypes.models import ContentType
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from finance.models import Statement
from members.models import EmergencyContact
from members.models import Freizeit
from members.models import MemberUnconfirmedProxy
from members.models import NewMemberOnList

from .api_queries import QueryCountMixin

GLOBAL_PERMS = [
    "members.view_global_member",
    "members.change_global_member",
    "members.delete_global_member",
    "members.may_manage_all_registrations",
    "members.view_global_freizeit",
    "members.change_global_freizeit",
    "members.delete_global_freizeit",
    "finance.view_global_statement",
    "finance.change_global_statement",
]


class GlobalPermissionFirstTestCase(QueryCountMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.office_user, _ = make_member_user("office")
        for perm in GLOBAL_PERMS:
            app_label, codename = perm.split(".")
            self.office_user.user_permissions.add(
                Permission.objects.get(content_type__app_label=app_label, codename=codename)
            )
        self.leader_user, self.leader = make_member_user("leader")
        self.member = self.make_member()
        self.member.group.set([self.make_group() for _ in range(3)])
        self.registration = self.make_member("reg")
        self.registration.confirmed = False
        self.registration.save()
        self.contact = EmergencyContact.objects.create(
            member=self.member, prename="Not", lastname="Fall", email="nf@example.org"
        )
        groups = [self.make_group() for _ in range(3)]
        for group in groups:
            group.leiters.add(self.make_member())
        self.excursion = self.make_excursion(
            participants=[self.member], leaders=[self.leader], groups=groups
        )
        self.entry = NewMemberOnList.objects.get(
            content_type=ContentType.objects.get_for_model(Freizeit), object_id=self.excursion.pk
        )
        self.statement = Statement.objects.create(
            short_description="Abrechnung", explanation="", excursion=self.excursion
        )
        self.checks = [
            ("members.view_obj_member", self.member),
            ("members.change_obj_member", self.member),
            ("members.delete_obj_member", self.member),
            ("members.view_obj_emergencycontact", self.contact),
            ("members.change_obj_emergencycontact", self.contact),
            ("members.view_obj_memberunconfirmedproxy", self.registration_proxy()),
            ("members.view_obj_freizeit", self.excursion),
            ("members.change_obj_freizeit", self.excursion),
            ("members.delete_obj_freizeit", self.excursion),
            ("members.view_obj_newmemberonlist", self.excursion),
            ("finance.view_obj_statement", self.statement),
            ("finance.change_obj_statement", self.statement),
        ]

    def registration_proxy(self):
        return MemberUnconfirmedProxy.objects.get(pk=self.registration.pk)

    def test_global_permission_needs_no_object_queries(self):
        user = User.objects.get(pk=self.office_user.pk)
        # Fill the permission cache, as the first check of a request does.
        self.assertTrue(user.has_perm("members.view_global_member"))
        for perm, obj in self.checks:
            with self.subTest(perm=perm):
                with CaptureQueriesContext(connection) as ctx:
                    self.assertTrue(user.has_perm(perm, obj))
                self.assertEqual(len(ctx.captured_queries), 0, ctx.captured_queries)

    def test_object_predicates_still_decide_without_global_permission(self):
        user = User.objects.get(pk=self.leader_user.pk)
        self.assertTrue(user.has_perm("members.view_obj_freizeit", self.excursion))
        self.assertTrue(user.has_perm("members.change_obj_freizeit", self.excursion))
        self.assertTrue(user.has_perm("members.view_obj_newmemberonlist", self.excursion))
        self.assertTrue(user.has_perm("finance.view_obj_statement", self.statement))
        self.assertTrue(user.has_perm("members.view_obj_member", self.leader))
        self.assertFalse(user.has_perm("members.view_obj_member", self.member))
        self.assertFalse(user.has_perm("members.view_obj_emergencycontact", self.contact))
        self.assertFalse(
            user.has_perm("members.view_obj_memberunconfirmedproxy", self.registration_proxy())
        )
