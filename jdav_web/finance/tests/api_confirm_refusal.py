"""``confirm_refusal`` on the statement detail: why the caller cannot confirm.

``permissions.confirm`` is false whenever the confirm endpoint would refuse,
and the SPA then offers no confirm button. The reason, in the endpoint's own
words, is ``confirm_refusal`` -- for a caller who may view the statement and
process submitted statements, and nobody else.
"""

from pathlib import Path
from tempfile import TemporaryDirectory

from contrib.testing import ApiTestMixin
from django.contrib.auth.models import Permission
from django.contrib.auth.models import User
from django.test import RequestFactory
from django.test import TestCase
from django.utils.translation import gettext as _
from finance.api.guards import confirm_refusal
from finance.api.schemas import StatementOut
from finance.engine import import_from_directory
from finance.models import Statement
from finance.tests.api_admin_parity import NO_MEMBER
from finance.tests.approval import a_user
from finance.tests.approval import ANGRY_FORBID
from finance.tests.upgrade import a_member
from finance.tests.upgrade import a_payable_statement
from finance.tests.upgrade import NOBODY
from finance.tests.upgrade import says
from finance.tests.upgrade import UNRESOLVED


def view_permission():
    return Permission.objects.get(
        content_type__app_label="finance", codename="view_global_statement"
    )


class ConfirmRefusalApiTestCase(ApiTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.payee = a_member("Anna")
        cls.user, cls.treasurer = a_user("kasse", permitted=True)
        cls.user.is_staff = True
        cls.user.save()
        cls.user.user_permissions.add(view_permission())
        cls.user = User.objects.get(pk=cls.user.pk)

    def detail(self, statement, user=None):
        r = self.client.get(
            f"/api/finance/statements/{statement.pk}", **self.auth(user or self.user)
        )
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def assertRefused(self, body):
        self.assertFalse(body["permissions"]["confirm"])
        self.assertTrue(body["confirm_refusal"])
        return body["confirm_refusal"]

    def test_a_statement_that_can_be_confirmed(self):
        body = self.detail(a_payable_statement(self.payee))
        self.assertTrue(body["permissions"]["confirm"])
        self.assertIsNone(body["confirm_refusal"])

    def test_a_paid_statement(self):
        statement = a_payable_statement(self.payee)
        self.assertTrue(statement.confirm(self.treasurer))
        refusal = self.assertRefused(self.detail(statement))
        self.assertTrue(says(refusal, "Only submitted, unconfirmed statements can be confirmed."))

    def test_a_statement_that_is_not_valid(self):
        statement = a_payable_statement(self.payee)
        statement.transaction_set.update(ledger=None)
        statement = Statement.objects.get(pk=statement.pk)
        refusal = self.assertRefused(self.detail(statement))
        self.assertEqual(refusal, self.detail(statement)["validity_display"])

    def test_rules_that_cannot_say_who_signs(self):
        with TemporaryDirectory() as directory:
            (Path(directory) / "__init__.py").write_text(ANGRY_FORBID, encoding="utf-8")
            _row, problems = import_from_directory(Path(directory), name="angry-forbid")
        self.assertEqual(problems, [])
        refusal = self.assertRefused(self.detail(a_payable_statement(self.payee)))
        self.assertTrue(says(refusal, UNRESOLVED, name="Kasse"), refusal)

    def test_a_step_nobody_may_sign(self):
        # The treasurer is an administrator account without a member record.
        self.treasurer.delete()
        admin = User.objects.create_user("admin", password="secret", is_staff=True)
        admin.user_permissions.add(*Permission.objects.filter(content_type__app_label="finance"))
        refusal = self.assertRefused(self.detail(a_payable_statement(self.payee), admin))
        self.assertTrue(says(refusal, NOBODY, name="Freigabe"), refusal)

    def test_an_account_without_a_member_record(self):
        # The treasurer may sign; the administrator account may not.
        admin = User.objects.create_user("admin", password="secret", is_staff=True)
        admin.user_permissions.add(*Permission.objects.filter(content_type__app_label="finance"))
        refusal = self.assertRefused(self.detail(a_payable_statement(self.payee), admin))
        self.assertTrue(says(refusal, NO_MEMBER), refusal)

    def test_not_told_without_the_process_permission(self):
        viewer, _member = a_user("leser")
        viewer.is_staff = True
        viewer.save()
        viewer.user_permissions.add(view_permission())
        statement = a_payable_statement(self.payee)
        statement.transaction_set.update(ledger=None)
        body = self.detail(statement, User.objects.get(pk=viewer.pk))
        self.assertFalse(body["permissions"]["confirm"])
        self.assertIsNone(body["confirm_refusal"])

    def test_not_told_without_the_view_permission(self):
        signer, _member = a_user("signer", permitted=True)
        request = RequestFactory().get("/")
        request.user = signer
        statement = a_payable_statement(self.payee)
        statement.transaction_set.update(ledger=None)
        statement = Statement.objects.get(pk=statement.pk)
        self.assertIsNotNone(statement.confirm_refusal())
        self.assertIsNone(confirm_refusal(request, statement))

    def test_not_told_without_a_request(self):
        statement = Statement.objects.create(short_description="Entwurf")
        self.assertEqual(
            statement.confirm_refusal(),
            _("Only submitted, unconfirmed statements can be confirmed."),
        )
        self.assertIsNone(StatementOut.from_orm(statement).confirm_refusal)
