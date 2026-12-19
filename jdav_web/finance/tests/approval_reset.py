"""Rejecting or unconfirming a statement starts its approval afresh.

Signatures and the approval steps' decisions belong to the statement as it was
submitted. A statement that goes back a stage, rejected to a draft or
unconfirmed to submitted, comes back for approval without them, and with no
bill covered, so the finance department decides again on what it is asked to
pay out.
"""

from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from contrib.testing import ApiTestMixin
from django.test import TestCase
from finance.api.tests import grant
from finance.engine import import_from_directory
from finance.models import Bill
from finance.models import Ledger
from finance.models import Statement
from finance.store import ApprovalConstraint
from finance.tests.approval import a_user
from finance.tests.approval import TWO_SIGNATURES
from finance.tests.upgrade import a_member
from finance.tests.upgrade import a_payable_statement


class ApprovalStartsAfreshTestCase(ApiTestMixin, TestCase):
    """Under rules asking for two signatures over 1,000 euro."""

    def setUp(self):
        super().setUp()
        with TemporaryDirectory() as directory:
            (Path(directory) / "__init__.py").write_text(TWO_SIGNATURES, encoding="utf-8")
            _row, problems = import_from_directory(Path(directory), name="two-signatures")
        self.assertEqual(problems, [])
        self.payee = a_member("Anna")
        self.first_user, self.first = a_user("kasse", permitted=True)
        self.second_user, self.second = a_user("bernd", permitted=True)
        for user in (self.first_user, self.second_user):
            user.is_staff = True
            user.save()
        self.first_user = grant(self.first_user, "may_manage_confirmed_statements")
        self.statement = a_payable_statement(self.payee, Decimal("1200.00"))
        self.bill = self.statement.bill_set.get()

    def post(self, action, user, **data):
        return self.client.post(
            f"/api/finance/statements/{self.statement.pk}/{action}",
            data=data,
            content_type="application/json",
            **self.auth(user),
        )

    def fresh(self):
        return Statement.objects.get(pk=self.statement.pk)

    def test_reject_forgets_the_signatures_and_the_covered_bills(self):
        self.assertEqual(self.post("approve", self.first_user).status_code, 200)
        self.assertTrue(self.fresh().approval_constraint_set.get(name="Kasse").satisfied)

        r = self.post("reject", self.first_user)

        self.assertEqual(r.status_code, 200, r.content)
        statement = self.fresh()
        self.assertFalse(statement.submitted)
        self.assertFalse(statement.approval_set.exists())
        self.assertFalse(Bill.objects.get(pk=self.bill.pk).costs_covered)
        self.assertFalse(statement.approval_constraint_set.filter(satisfied=True).exists())

    def test_a_resubmitted_statement_needs_every_signature_again(self):
        self.post("approve", self.first_user)
        self.post("reject", self.first_user)
        bill = Bill.objects.get(pk=self.bill.pk)
        bill.amount = Decimal("9999.00")
        bill.save()
        statement = self.fresh()
        statement.submit(submitter=self.payee)
        statement.transaction_set.all().delete()
        bill = Bill.objects.get(pk=self.bill.pk)
        bill.costs_covered = True
        bill.save()
        statement = self.fresh()
        self.assertTrue(statement.generate_transactions())
        statement.transaction_set.update(ledger=Ledger.objects.get(name="Konto"))

        r = self.post("approve", self.second_user)

        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(r.json()["approved"])
        statement = self.fresh()
        self.assertFalse(statement.confirmed)
        self.assertEqual(
            [approval.member for approval in statement.approval_set.all()], [self.second]
        )
        self.assertFalse(statement.approval_constraint_set.get(name="Vorstand").satisfied)

    def test_unconfirm_forgets_the_signatures_and_the_covered_bills(self):
        self.post("approve", self.first_user)
        self.post("approve", self.second_user)
        self.assertTrue(self.fresh().confirmed)

        r = self.post("unconfirm", self.first_user)

        self.assertEqual(r.status_code, 200, r.content)
        statement = self.fresh()
        self.assertTrue(statement.submitted)
        self.assertFalse(statement.confirmed)
        self.assertIsNone(statement.confirmed_by)
        self.assertFalse(statement.approval_set.exists())
        self.assertFalse(Bill.objects.get(pk=self.bill.pk).costs_covered)
        live = statement.approval_constraint_set.all()
        self.assertTrue(live.exists())
        self.assertFalse(live.filter(satisfied=True).exists())

    def test_an_unconfirmed_statement_is_paid_out_only_on_new_signatures(self):
        self.post("approve", self.first_user)
        self.post("approve", self.second_user)
        self.post("unconfirm", self.first_user)
        bill = Bill.objects.get(pk=self.bill.pk)
        bill.costs_covered = True
        bill.save()

        r = self.post("confirm", self.second_user)

        self.assertEqual(r.status_code, 200, r.content)
        statement = self.fresh()
        self.assertFalse(statement.confirmed)
        self.assertEqual(
            [approval.member for approval in statement.approval_set.all()], [self.second]
        )
        r = self.post("approve", self.first_user)
        self.assertTrue(r.json()["approved"], r.content)
        self.assertTrue(self.fresh().confirmed)

    def test_an_override_does_not_outlive_a_reject(self):
        statement = self.fresh()
        self.assertFalse(statement.override_approval("Vorstand", self.first, "Eilt"))
        self.assertTrue(statement.approval_constraint_set.get(name="Vorstand").overridden)

        statement.reject()

        record = ApprovalConstraint.all_objects.filter(
            statement=statement, name="Vorstand"
        ).order_by("pk")
        self.assertTrue(any(row.overridden for row in record), "the override stays on record")
        self.assertEqual(
            [row.override_withdrawn for row in record if row.override_withdrawn],
            [f"the override by {self.first.name} (Eilt) was withdrawn: the statement was rejected"],
        )
        self.assertFalse(statement.approval_constraint_set.filter(overridden_at__isnull=False))

        statement = self.fresh()
        bill = Bill.objects.get(pk=self.bill.pk)
        bill.costs_covered = True
        bill.save()
        statement.submit(submitter=self.payee)
        self.assertFalse(
            self.fresh().approval_constraint_set.filter(overridden_at__isnull=False).exists()
        )

    def test_an_override_without_a_member_names_nobody(self):
        statement = self.fresh()
        statement.override_approval("Vorstand", None, "Eilt")

        statement.reject()

        self.assertTrue(
            ApprovalConstraint.all_objects.filter(
                statement=statement,
                override_withdrawn="the override (Eilt) was withdrawn: the statement was rejected",
            ).exists()
        )
