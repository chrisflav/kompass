"""End-to-end tests for the finance transaction-inline REST API.

The standalone ``TransactionAdmin`` is fully read-only; transactions are only
edited through ``TransactionOnSubmittedStatementInline`` on a *submitted*
statement, saved through the statement change view: that needs
``change_transaction`` plus the statement's ``change_obj`` (on a submitted
statement only ``change_global_statement`` grants it), and a confirmed
statement cannot be changed. These tests exercise the real OAuth2
bearer authentication path and assert that ``PATCH /api/finance/transactions/{id}``
and ``GET /api/finance/statements/{id}/transactions`` reproduce exactly that
surface (authorized 200 / unauthorized 403 / validation 422).

The inline router is mounted centrally at ``/api/finance``.
"""

from decimal import Decimal
from functools import partial

from contrib.testing import ApiTestMixin
from contrib.testing import grant_permissions
from contrib.testing import make_member_user
from django.test import TestCase
from django.utils import timezone
from finance.models import Bill
from finance.models import Ledger
from finance.models import Statement
from finance.models import Transaction

grant = partial(grant_permissions, app_label="finance")


class FinanceTransactionInlineApiTestCase(ApiTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.owner_user, cls.owner = make_member_user("owner")
        cls.other_user, cls.other = make_member_user("other")
        cls.manager_user, cls.manager = make_member_user("manager")
        cls.manager_user = grant(
            cls.manager_user,
            "process_statementsubmitted",
            "view_global_statement",
        )
        cls.editor_user, cls.editor = make_member_user("editor")
        cls.editor_user = grant(
            cls.editor_user,
            "change_global_statement",
            "change_transaction",
            "view_global_statement",
        )
        cls.ledger = Ledger.objects.create(name="Bank")

    def make_statement(self, status=Statement.SUBMITTED):
        statement = Statement.objects.create(
            short_description="A statement",
            explanation="",
            created_by=self.owner,
            status=status,
        )
        if status in (Statement.SUBMITTED, Statement.CONFIRMED):
            statement.submitted_date = timezone.now()
            statement.save()
        return statement

    def make_transaction(self, statement, member=None):
        return Transaction.objects.create(
            reference="Payout",
            amount=Decimal("10.00"),
            member=member or self.owner,
            ledger=self.ledger,
            statement=statement,
        )

    # --- list-by-statement ------------------------------------------------

    def test_list_transactions_requires_statement_view(self):
        statement = self.make_statement()
        self.make_transaction(statement)
        r = self.client.get(
            "/api/finance/statements/{}/transactions".format(statement.pk),
            **self.auth(self.other_user),
        )
        self.assertEqual(r.status_code, 403)

    def test_list_transactions_with_permission(self):
        statement = self.make_statement()
        transaction = self.make_transaction(statement)
        r = self.client.get(
            "/api/finance/statements/{}/transactions".format(statement.pk),
            **self.auth(self.manager_user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual({t["id"] for t in r.json()}, {transaction.pk})

    # --- edit -------------------------------------------------------------

    def patch(self, transaction, user, data):
        return self.client.patch(
            "/api/finance/transactions/{}".format(transaction.pk),
            data=data,
            content_type="application/json",
            **self.auth(user),
        )

    def test_update_requires_the_admins_permissions(self):
        # The admin saved the inline through the statement change view:
        # change_transaction and change_global_statement, both. Processing
        # the statement, or having created it, is not enough.
        statement = self.make_statement()
        transaction = self.make_transaction(statement)
        for user in (
            self.owner_user,
            self.manager_user,
            grant(self.owner_user, "change_transaction"),
            grant(self.manager_user, "change_transaction"),
            grant(self.other_user, "change_global_statement"),
        ):
            self.assertEqual(self.patch(transaction, user, {"amount": 5}).status_code, 403)
        transaction.refresh_from_db()
        self.assertEqual(transaction.amount, Decimal("10.00"))

    def test_update_with_permission(self):
        statement = self.make_statement()
        transaction = self.make_transaction(statement)
        r = self.client.patch(
            "/api/finance/transactions/{}".format(transaction.pk),
            data={
                "amount": 42.5,
                "reference": "Corrected",
                "member_id": self.other.pk,
                "ledger_id": self.ledger.pk,
            },
            content_type="application/json",
            **self.auth(self.editor_user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        transaction.refresh_from_db()
        self.assertEqual(transaction.amount, Decimal("42.50"))
        self.assertEqual(transaction.reference, "Corrected")
        self.assertEqual(transaction.member_id, self.other.pk)

    def test_update_ledger_null_rejected(self):
        # Transaction.ledger is null=True in the DB but blank=False, so the admin
        # form (and thus the API) requires it — clearing it to null is a 422.
        statement = self.make_statement()
        transaction = self.make_transaction(statement)
        r = self.client.patch(
            "/api/finance/transactions/{}".format(transaction.pk),
            data={"ledger_id": None},
            content_type="application/json",
            **self.auth(self.editor_user),
        )
        self.assertEqual(r.status_code, 422, r.content)

    def test_update_rejected_when_not_submitted(self):
        statement = self.make_statement(status=Statement.UNSUBMITTED)
        transaction = self.make_transaction(statement)
        r = self.client.patch(
            "/api/finance/transactions/{}".format(transaction.pk),
            data={"amount": 5},
            content_type="application/json",
            **self.auth(self.editor_user),
        )
        self.assertEqual(r.status_code, 422)
        transaction.refresh_from_db()
        self.assertEqual(transaction.amount, Decimal("10.00"))

    def test_update_rejected_when_confirmed(self):
        statement = self.make_statement(status=Statement.CONFIRMED)
        transaction = self.make_transaction(statement)
        r = self.client.patch(
            "/api/finance/transactions/{}".format(transaction.pk),
            data={"amount": 5},
            content_type="application/json",
            **self.auth(self.editor_user),
        )
        self.assertEqual(r.status_code, 422)

    def test_update_invalid_amount_returns_422(self):
        statement = self.make_statement()
        transaction = self.make_transaction(statement)
        # Six-plus integer digits exceed max_digits=6/decimal_places=2.
        r = self.client.patch(
            "/api/finance/transactions/{}".format(transaction.pk),
            data={"amount": 1234567.89},
            content_type="application/json",
            **self.auth(self.editor_user),
        )
        self.assertEqual(r.status_code, 422)
        transaction.refresh_from_db()
        self.assertEqual(transaction.amount, Decimal("10.00"))


class FinanceTransactionAddDeleteApiTestCase(FinanceTransactionInlineApiTestCase):
    """Adding and deleting transactions — the inline's add row and delete boxes.

    The admin saves the inline through the statement change view: that needs
    ``change_obj_statement`` (on a submitted statement only
    ``change_global_statement`` grants it; a confirmed one cannot be changed)
    plus Django's ``add_transaction``/``delete_transaction`` inline permission.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.treasurer_user, cls.treasurer = make_member_user("treasurer")
        cls.treasurer_user = grant(
            cls.treasurer_user,
            "change_global_statement",
            "process_statementsubmitted",
            "add_transaction",
            "delete_transaction",
        )

    def create(self, statement, user, **overrides):
        body = {
            "amount": 12.5,
            "reference": "Fahrtkosten",
            "member_id": self.other.pk,
            "ledger_id": self.ledger.pk,
            **overrides,
        }
        return self.client.post(
            "/api/finance/statements/{}/transactions".format(statement.pk),
            data=body,
            content_type="application/json",
            **self.auth(user),
        )

    # --- add --------------------------------------------------------------

    def test_create_with_permission(self):
        statement = self.make_statement()
        r = self.create(statement, self.treasurer_user)
        self.assertEqual(r.status_code, 200, r.content)
        body = r.json()
        self.assertEqual(body["member"], {"id": self.other.pk, "name": self.other.name})
        self.assertEqual(body["ledger"]["id"], self.ledger.pk)
        created = Transaction.objects.get(pk=body["id"])
        self.assertEqual(created.statement, statement)
        self.assertEqual(created.amount, Decimal("12.50"))
        self.assertEqual(created.reference, "Fahrtkosten")
        self.assertFalse(created.confirmed)

    def test_create_hides_bank_details_without_processing(self):
        # The response carries the bank details only for whoever processes
        # statements; adding a transaction does not reveal them.
        self.other.iban = "DE89370400440532013000"
        self.other.save()
        statement = self.make_statement()
        clerk_user, _clerk = make_member_user("clerk")
        clerk_user = grant(
            clerk_user, "change_global_statement", "view_global_statement", "add_transaction"
        )
        r = self.create(statement, clerk_user)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIsNone(r.json()["iban"])
        self.assertIsNone(r.json()["code"])
        r = self.create(statement, self.treasurer_user)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["iban"], "DE89370400440532013000")
        self.assertIn("DE89370400440532013000", r.json()["code"])

    def test_create_requires_add_transaction(self):
        statement = self.make_statement()
        user = grant(self.manager_user, "change_global_statement")
        r = self.create(statement, user)
        self.assertEqual(r.status_code, 403)
        self.assertFalse(statement.transaction_set.exists())

    def test_create_requires_change_global_statement(self):
        # process_statementsubmitted alone does not open the change view of a
        # submitted statement, and neither does being its creator.
        statement = self.make_statement()
        for user in (
            grant(self.manager_user, "add_transaction"),
            grant(self.owner_user, "add_transaction"),
        ):
            r = self.create(statement, user)
            self.assertEqual(r.status_code, 403)
        self.assertFalse(statement.transaction_set.exists())

    def test_create_rejected_on_draft(self):
        # The creator may change their draft, but a draft shows no transactions.
        statement = self.make_statement(status=Statement.UNSUBMITTED)
        r = self.create(statement, grant(self.owner_user, "add_transaction"))
        self.assertEqual(r.status_code, 422)
        self.assertFalse(statement.transaction_set.exists())

    def test_create_rejected_when_confirmed(self):
        statement = self.make_statement(status=Statement.CONFIRMED)
        r = self.create(statement, self.treasurer_user)
        self.assertEqual(r.status_code, 422)
        self.assertFalse(statement.transaction_set.exists())

    def test_create_validates_fields(self):
        statement = self.make_statement()
        self.assertEqual(self.create(statement, self.treasurer_user, reference="").status_code, 422)
        self.assertEqual(
            self.create(statement, self.treasurer_user, amount=1234567.89).status_code, 422
        )
        self.assertEqual(self.create(statement, self.treasurer_user, ledger_id=0).status_code, 404)
        self.assertEqual(self.create(statement, self.treasurer_user, member_id=0).status_code, 404)
        self.assertFalse(statement.transaction_set.exists())

    # --- delete one -------------------------------------------------------

    def delete_one(self, transaction, user):
        return self.client.delete(
            "/api/finance/transactions/{}".format(transaction.pk), **self.auth(user)
        )

    def test_delete_with_permission(self):
        statement = self.make_statement()
        keep = self.make_transaction(statement)
        gone = self.make_transaction(statement)
        r = self.delete_one(gone, self.treasurer_user)
        self.assertEqual(r.status_code, 204, r.content)
        self.assertEqual(list(statement.transaction_set.all()), [keep])

    def test_delete_requires_delete_transaction(self):
        statement = self.make_statement()
        transaction = self.make_transaction(statement)
        user = grant(self.manager_user, "change_global_statement")
        self.assertEqual(self.delete_one(transaction, user).status_code, 403)
        user = grant(self.owner_user, "delete_transaction")
        self.assertEqual(self.delete_one(transaction, user).status_code, 403)
        self.assertTrue(Transaction.objects.filter(pk=transaction.pk).exists())

    def test_delete_rejected_on_draft(self):
        statement = self.make_statement(status=Statement.UNSUBMITTED)
        transaction = self.make_transaction(statement)
        self.assertEqual(self.delete_one(transaction, self.treasurer_user).status_code, 422)
        user = grant(self.owner_user, "delete_transaction")
        self.assertEqual(self.delete_one(transaction, user).status_code, 422)
        self.assertTrue(Transaction.objects.filter(pk=transaction.pk).exists())

    def test_delete_rejected_when_confirmed(self):
        statement = self.make_statement(status=Statement.CONFIRMED)
        transaction = self.make_transaction(statement)
        self.assertEqual(self.delete_one(transaction, self.treasurer_user).status_code, 422)
        self.assertTrue(Transaction.objects.filter(pk=transaction.pk).exists())

    # --- delete all, then regenerate --------------------------------------

    def delete_all(self, statement, user):
        return self.client.delete(
            "/api/finance/statements/{}/transactions".format(statement.pk), **self.auth(user)
        )

    def test_delete_all_requires_permission(self):
        statement = self.make_statement()
        self.make_transaction(statement)
        self.assertEqual(self.delete_all(statement, self.manager_user).status_code, 403)
        self.assertEqual(statement.transaction_set.count(), 1)

    def test_delete_all_rejected_when_confirmed(self):
        statement = self.make_statement(status=Statement.CONFIRMED)
        self.make_transaction(statement)
        self.assertEqual(self.delete_all(statement, self.treasurer_user).status_code, 422)
        self.assertEqual(statement.transaction_set.count(), 1)

    def test_delete_all_then_regenerate(self):
        statement = self.make_statement()
        Bill.objects.create(
            statement=statement,
            short_description="Zug",
            amount=Decimal("30.00"),
            paid_by=self.owner,
            costs_covered=True,
        )
        auth = self.auth(self.treasurer_user)
        generate = "/api/finance/statements/{}/generate-transactions".format(statement.pk)
        self.assertEqual(self.client.post(generate, **auth).status_code, 200)
        first = set(statement.transaction_set.values_list("pk", flat=True))
        self.assertTrue(first)
        # Generating again over existing transactions is refused ...
        self.assertEqual(self.client.post(generate, **auth).status_code, 422)
        # ... so they are deleted first, as the admin tells the treasurer to.
        self.assertEqual(self.delete_all(statement, self.treasurer_user).status_code, 204)
        self.assertFalse(statement.transaction_set.exists())
        self.assertEqual(self.client.post(generate, **auth).status_code, 200)
        regenerated = statement.transaction_set.all()
        self.assertTrue(regenerated)
        self.assertFalse(first & {t.pk for t in regenerated})
        self.assertEqual(sum(t.amount for t in regenerated), Decimal("30.00"))
