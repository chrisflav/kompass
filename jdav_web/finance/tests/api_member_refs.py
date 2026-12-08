"""Members named in finance payloads carry their name, not their record.

The admin showed the people on a statement — its author, the payers, the
recipients, the signatories — by name only, and showed bank details only in
the payout view, which needs ``process_statementsubmitted``
(``StatementAdmin.overview_view`` → ``admin/confirmed_statement.html``). Being
allowed to read a statement never gave access to the contact data of the people
on it, nor to their IBAN.
"""

import datetime
import uuid
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone
from finance.api.tests import AccessToken
from finance.api.tests import Application
from finance.api.tests import grant
from finance.api.tests import make_member_user
from finance.models import Bill
from finance.models import Ledger
from finance.models import Statement
from finance.models import Transaction
from finance.testing import answer
from members.models import Freizeit
from members.models import GEMEINSCHAFTS_TOUR
from members.models import MUSKELKRAFT_ANREISE
from members.models import NewMemberOnList
from members.tests.utils import embedded_member_fields

IBAN = "DE02120300000000202051"


class FinanceMemberRefTestCase(TestCase):
    def setUp(self):
        self.application = Application.objects.create(
            name="test-client-refs",
            client_type=Application.CLIENT_CONFIDENTIAL,
            authorization_grant_type=Application.GRANT_PASSWORD,
            client_secret="test-secret",
        )
        # The author reads the statement through ``view_obj_statement`` and
        # holds no member view permission at all.
        self.owner_user, self.owner = make_member_user("rowner")
        self.leader_user, self.leader = make_member_user("rleader")
        self.leader.iban = IBAN
        self.leader.comments = "Allergie"
        self.leader.phone_number = "+49 123"
        self.leader.save()
        self.manager_user, self.manager = make_member_user("rmanager")
        self.manager_user = grant(
            self.manager_user,
            "view_global_statement",
            "change_global_statement",
            "process_statementsubmitted",
            "view_transaction",
        )
        self.excursion = Freizeit.objects.create(
            name="Namensfahrt",
            kilometers_traveled=100,
            tour_type=GEMEINSCHAFTS_TOUR,
            tour_approach=MUSKELKRAFT_ANREISE,
            difficulty=1,
        )
        self.excursion.jugendleiter.add(self.leader)
        for index in range(4):
            _user, participant = make_member_user(f"rteil{index}")
            NewMemberOnList.objects.create(member=participant, memberlist=self.excursion)
        self.statement = Statement.objects.create(
            short_description="Namen", excursion=self.excursion, created_by=self.owner
        )
        Bill.objects.create(
            statement=self.statement,
            short_description="Seil",
            amount=Decimal("10.00"),
            costs_covered=True,
            paid_by=self.leader,
        )
        answer(
            self.statement,
            ljp_to=self.leader.pk,
            subsidy_to=self.leader.pk,
            allowance_to=[self.leader.pk],
        )
        self.statement.save()
        self.statement.submit(self.owner)
        self.statement.generate_transactions()
        self.statement.transaction_set.update(ledger=Ledger.objects.create(name="Konto"))
        self.people = (self.owner, self.leader, self.manager)

    def auth(self, user):
        token = AccessToken.objects.create(
            user=user,
            application=self.application,
            token="tok-{}-{}".format(user.username, uuid.uuid4().hex[:8]),
            expires=timezone.now() + datetime.timedelta(days=1),
            scope="read write kompass-api",
        )
        return {"HTTP_AUTHORIZATION": "Bearer {}".format(token.token)}

    def get(self, path, user):
        r = self.client.get(path, **self.auth(user))
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def ref(self, member):
        return {"id": member.pk, "name": member.name}

    def test_the_statement_names_its_people(self):
        self.assertTrue(self.statement.approve(self.manager))
        body = self.get(f"/api/finance/statements/{self.statement.pk}", self.owner_user)
        self.assertEqual(body["created_by"], self.ref(self.owner))
        self.assertEqual(body["submitted_by"], self.ref(self.owner))
        self.assertEqual(body["confirmed_by"], self.ref(self.manager))
        self.assertEqual(body["subsidy_to"], self.ref(self.leader))
        self.assertEqual(body["ljp_to"], self.ref(self.leader))
        self.assertEqual(body["allowance_to"], [self.ref(self.leader)])
        self.assertEqual(body["bills"][0]["paid_by"], self.ref(self.leader))
        self.assertTrue(body["transfers"])
        self.assertEqual(embedded_member_fields(body, *self.people), set())

    def test_the_statement_list_names_the_author(self):
        body = self.get("/api/finance/statements", self.owner_user)
        self.assertEqual(body[0]["created_by"], self.ref(self.owner))
        self.assertEqual(embedded_member_fields(body, *self.people), set())

    def test_a_transaction_issue_names_its_member(self):
        self.statement.transaction_set.all().delete()
        body = self.get(f"/api/finance/statements/{self.statement.pk}", self.owner_user)
        self.assertTrue(body["transaction_issues"])
        self.assertEqual(embedded_member_fields(body, *self.people), set())

    def test_the_bills_name_their_payer(self):
        bill = self.statement.bill_set.get()
        for path in ("/api/finance/bills", f"/api/finance/bills/{bill.pk}"):
            with self.subTest(path=path):
                body = self.get(path, self.owner_user)
                self.assertEqual(embedded_member_fields(body, *self.people), set())

    def test_the_approval_names_the_signatories(self):
        body = self.get(f"/api/finance/statements/{self.statement.pk}/approval", self.owner_user)
        self.assertEqual(body["constraints"][0]["eligible"], [self.ref(self.manager)])
        self.assertTrue(self.statement.approve(self.manager))
        body = self.get(f"/api/finance/statements/{self.statement.pk}/approval", self.owner_user)
        self.assertEqual(body["signatures"][0]["member"], self.ref(self.manager))
        self.assertEqual(body["constraints"][0]["signed_by"], [self.ref(self.manager)])
        self.assertEqual(embedded_member_fields(body, *self.people), set())

    # --- bank details -----------------------------------------------------

    def test_a_statement_reader_sees_no_bank_details(self):
        body = self.get(
            f"/api/finance/statements/{self.statement.pk}/transactions", self.owner_user
        )
        self.assertTrue(body)
        for transaction in body:
            self.assertIsNone(transaction["iban"])
            self.assertIsNone(transaction["code"])
            # Whether the account is usable is not a bank detail: the admin
            # shows it to everyone who may submit the statement.
            self.assertTrue(transaction["iban_valid"])
        self.assertEqual(embedded_member_fields(body, *self.people), set())

    def test_the_finance_department_sees_the_bank_details(self):
        body = self.get(
            f"/api/finance/statements/{self.statement.pk}/transactions", self.manager_user
        )
        self.assertTrue(body)
        for transaction in body:
            self.assertEqual(transaction["iban"], IBAN)
        # A transfer of nothing has no EPC payload; every other one carries the IBAN.
        payable = [t for t in body if t["amount"]]
        self.assertTrue(payable)
        for transaction in payable:
            self.assertIn(IBAN, transaction["code"])
        self.assertEqual(embedded_member_fields(body, *self.people), set())

    def test_view_transaction_alone_shows_no_bank_details(self):
        viewer_user, _viewer = make_member_user("rviewer")
        viewer_user = grant(viewer_user, "view_transaction")
        transaction = Transaction.objects.filter(statement=self.statement).first()
        body = self.get(f"/api/finance/transactions/{transaction.pk}", viewer_user)
        self.assertEqual(body["member"], self.ref(transaction.member))
        self.assertIsNone(body["iban"])
        self.assertIsNone(body["code"])
        body = self.get("/api/finance/transactions", viewer_user)
        self.assertNotIn("iban", body[0])
        self.assertEqual(embedded_member_fields(body, *self.people), set())

    def test_view_transaction_with_processing_shows_the_bank_details(self):
        transaction = Transaction.objects.filter(statement=self.statement).exclude(amount=0).first()
        body = self.get(f"/api/finance/transactions/{transaction.pk}", self.manager_user)
        self.assertEqual(body["iban"], IBAN)
        self.assertIn(IBAN, body["code"])
