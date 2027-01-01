"""The checks that moved out of the django-rules object rules."""

from types import SimpleNamespace

from contrib.testing import grant_permissions
from django.core.exceptions import PermissionDenied
from django.test import TestCase
from finance.api.guards import guard_approve_statement
from finance.models import Statement
from members.models import MemberNoteList

from .fixtures import make_member
from .fixtures import make_user


class SwitchTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.statement = Statement.objects.create(
            short_description="Eingereicht", status=Statement.SUBMITTED
        )
        MemberNoteList.objects.create(title="Liste")

    def test_approving_takes_the_routing_unless_superuser(self):
        approver = grant_permissions(make_user("pruefer"), "finance.process_statementsubmitted")
        # Without a member, nobody the rules could route to.
        with self.assertRaises(PermissionDenied):
            guard_approve_statement(SimpleNamespace(user=approver), self.statement)
        superuser = make_user("root", is_superuser=True)
        guard_approve_statement(SimpleNamespace(user=superuser), self.statement)

    def test_note_lists_to_add_to_need_the_capability(self):
        user = make_user("ohne")
        make_member("Ohne", user=user)
        self.assertFalse(MemberNoteList.filter_queryset_by_change_permissions(user).exists())
        # notelists.manage merges add, change and delete: one of them isn't enough.
        user = grant_permissions(user, "members.change_membernotelist")
        self.assertFalse(MemberNoteList.filter_queryset_by_change_permissions(user).exists())
        user = grant_permissions(
            user, "members.add_membernotelist", "members.delete_membernotelist"
        )
        self.assertTrue(MemberNoteList.filter_queryset_by_change_permissions(user).exists())
