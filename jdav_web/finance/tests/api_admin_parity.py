"""The behaviour ``finance/tests/admin.py`` pins down, asked of the REST API.

Removing the admin deletes its tests, so whatever they guarantee has to be
guaranteed through the API first. Most of it already is; this module holds the
cases nothing else asked.

Each admin test, and the API test that now asks the same (``FA`` is
``finance.api.tests.FinanceApiTestCase``, ``TI`` is
``finance.tests.api_inlines.FinanceTransactionInlineApiTestCase``, unqualified
names are here):

StatementUnSubmittedAdminTestCase
  - ``test_save_model_with_member``: FA ``test_create_with_permission_sets_creator``
  - ``test_has_delete_permission``: FA ``test_delete_own_draft_allowed``
  - ``test_get_fields`` (excursion is read-only): FA ``test_*excursion*``
  - ``test_get_readonly_fields_not_submitted``: ``test_a_draft_s_status_is_read_only``
  - ``test_get_readonly_fields_submitted``: FA ``test_update_a_submitted_statement_is_refused``
  - ``test_submit_view_insufficient_permission``: FA ``test_submit_other_forbidden``
  - ``test_submit_view_post``: FA ``test_submit_own_draft``
  - ``test_submit_view_get_with_excursion``: FA ``test_finance_overview_of_an_excursion_statement``

StatementSubmittedAdminTestCase
  - ``test_has_change_permission_*``: TI ``test_update_*``
  - ``test_has_delete_permission``: FA ``test_delete_submitted_forbidden``
  - ``test_overview_view_statement_not_found``: FA ``test_*_refuses_a_draft``
  - ``test_overview_view_confirm_valid``, ``…_transaction_execution_confirm``:
    ``test_confirm_a_statement_whose_transactions_add_up``
  - ``…_transaction_execution_confirm_and_send``:
    FA ``test_confirm_can_mail_the_summary_to_the_confirmer``
  - ``…_confirm_non_matching_transactions``:
    ``test_confirm_refuses_transactions_that_do_not_match``
  - ``…_confirm_missing_ledger``: ``test_confirm_refuses_a_transaction_without_a_ledger``
  - ``…_confirm_invalid_allowance_to``: ``test_confirm_refuses_invalid_allowance_recipients``
  - ``…_confirm_a_statement_the_rules_cannot_settle``:
    ``test_confirm_refuses_a_statement_the_rules_cannot_settle``
  - ``test_overview_view_reject``: FA ``test_reject_returns_to_draft``
  - ``…_generate_transactions_existing``: ``test_generate_transactions_says_they_exist_already``
  - ``…_generate_transactions_success``, ``test_reduce_transactions_view``:
    FA ``test_generate_reduce_confirm_flow``
  - ``…_generate_transactions_error``: ``test_generate_transactions_names_the_missing_payer``

StatementConfirmedAdminTestCase
  - ``test_has_change_permission``: ``test_a_confirmed_statement_cannot_be_changed``,
    ``test_a_confirmed_statement_is_not_processed_again``, and for its bills
    FA ``test_no_bill_of_a_confirmed_statement_*``
  - ``test_has_delete_permission``: ``test_a_confirmed_statement_cannot_be_deleted``
  - ``test_unconfirm_view_not_confirmed_statement``:
    FA ``test_unconfirm_refuses_a_statement_that_is_not_confirmed``
  - ``test_unconfirm_view_post_unconfirm_action``: ``test_unconfirm_clears_who_confirmed_and_when``
  - ``test_statement_summary_view_*``: ``finance.tests.api_documents`` ``test_summary_*``

TransactionAdminTestCase
  - ``test_has_{add,change,delete}_permission``: FA ``test_transactions_read_only``
  - ``test_get_readonly_fields_confirmed``: TI ``test_*_rejected_when_confirmed``

``finance/tests/upgrade.py`` drives the admin's overview page as well:

  - ``NobodyMaySignTestCase.test_the_admin_says_why_rather_than_please_try_again``:
    ``ConfirmFromAnAccountWithoutAMemberTestCase`` — refused and nothing signed,
    but with 403 "No member is linked to this account." rather than the admin's
    "Nobody may sign" message, which ``test_confirm_says_nobody_may_sign`` pins
    as an expected failure
  - ``ConfirmRefusalTestCase.test_the_admin_tells_a_signer_that_more_signatures_are_due``:
    ``FirstOfTwoSignaturesTestCase`` — ``/approve`` records the signature and says
    what is still missing; ``/confirm`` records it too but answers 422 with
    "not ready" instead of the admin's "recorded" message, which
    ``test_confirm_says_the_signature_is_recorded`` pins as an expected failure.

The admin-only plumbing (``response_add``/``response_change`` redirects, the
inline list, rendering of the overview template) has no API counterpart: the
SPA drives the same actions as separate requests.
"""

from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from contrib.testing import ApiTestMixin
from contrib.testing import make_member_user
from django.contrib.auth.models import Permission
from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from finance.api.tests import grant
from finance.engine import import_from_directory
from finance.models import Bill
from finance.models import Ledger
from finance.models import Statement
from finance.models import Transaction
from finance.testing import also
from finance.testing import answer
from finance.tests.approval import a_user
from finance.tests.approval import TWO_SIGNATURES
from finance.tests.upgrade import a_member
from finance.tests.upgrade import a_payable_statement
from finance.tests.upgrade import NOBODY
from finance.tests.upgrade import RECORDED
from finance.tests.upgrade import says
from members.models import DIVERSE
from members.models import Freizeit
from members.models import GEMEINSCHAFTS_TOUR
from members.models import Member
from members.models import MUSKELKRAFT_ANREISE


class FinanceAdminParityApiTestCase(ApiTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.owner_user, cls.owner = make_member_user("aowner")
        cls.manager_user, cls.manager = make_member_user("amanager")
        cls.manager_user = grant(
            cls.manager_user,
            "list_global_statement",
            "view_global_statement",
            "change_global_statement",
            "delete_global_statement",
            "process_statementsubmitted",
            "may_manage_confirmed_statements",
            "view_transaction",
        )
        cls.ledger = Ledger.objects.create(name="Bank")
        cls.excursion = Freizeit.objects.create(
            name="Hochtour",
            kilometers_traveled=100,
            tour_type=GEMEINSCHAFTS_TOUR,
            tour_approach=MUSKELKRAFT_ANREISE,
            difficulty=1,
        )

    def post(self, statement, action, user=None):
        return self.client.post(
            "/api/finance/statements/{}/{}".format(statement.pk, action),
            **self.auth(user or self.manager_user),
        )

    def submitted(self, short_description="Abrechnung", **fields):
        return Statement.objects.create(
            short_description=short_description,
            explanation="",
            created_by=self.owner,
            status=Statement.SUBMITTED,
            submitted_by=self.owner,
            submitted_date=timezone.now(),
            **fields,
        )

    def confirmed(self):
        statement = self.submitted()
        self.assertTrue(statement.confirm(self.manager))
        return statement

    def pay(self, statement, amount=Decimal("3.00"), ledger=True, covered=True):
        """A bill of ``amount`` paid by the owner, and its payout transaction."""
        Bill.objects.create(
            statement=statement,
            short_description="Seil",
            amount=amount,
            paid_by=self.owner,
            costs_covered=covered,
        )
        return Transaction.objects.create(
            reference="Seil",
            amount=Decimal("3.00"),
            member=self.owner,
            ledger=self.ledger if ledger else None,
            statement=statement,
        )

    def assertConfirmRefused(self, statement, validity):
        """Confirm is refused with the reason the admin flashed for ``validity``."""
        self.assertEqual(statement.validity, validity)
        r = self.post(statement, "confirm")
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn(str(statement.validity_display), " ".join(r.json()["detail"]))
        statement.refresh_from_db()
        self.assertFalse(statement.confirmed)

    # --- confirm: one refusal per validity state ---------------------------

    def test_confirm_a_statement_whose_transactions_add_up(self):
        statement = self.submitted()
        self.pay(statement)
        r = self.post(statement, "confirm")
        self.assertEqual(r.status_code, 200, r.content)
        statement.refresh_from_db()
        self.assertTrue(statement.confirmed)
        self.assertEqual(statement.confirmed_by, self.manager)
        self.assertIsNotNone(statement.confirmed_date)

    def test_confirm_refuses_transactions_that_do_not_match(self):
        statement = self.submitted()
        self.pay(statement, amount=Decimal("100.00"), covered=False)
        self.assertConfirmRefused(statement, Statement.NON_MATCHING_TRANSACTIONS)

    def test_confirm_refuses_a_transaction_without_a_ledger(self):
        statement = self.submitted()
        self.pay(statement, ledger=False)
        self.assertConfirmRefused(statement, Statement.MISSING_LEDGER)

    def test_confirm_refuses_invalid_allowance_recipients(self):
        # Somebody who does not lead the trip may not receive its allowance.
        stranger = Member.objects.create(
            prename="Fremd",
            lastname="Person",
            birth_date=timezone.now().date(),
            email="fremd@example.org",
            gender=DIVERSE,
        )
        statement = self.submitted(excursion=self.excursion)
        also(statement, "allowance_to", stranger)
        # With the payout booked, the recipients are the one thing left wrong.
        self.assertTrue(statement.generate_transactions())
        statement.transaction_set.update(ledger=self.ledger)
        self.assertConfirmRefused(statement, Statement.INVALID_ALLOWANCE_TO)

    def test_confirm_refuses_a_statement_the_rules_cannot_settle(self):
        self.excursion.jugendleiter.add(self.owner)
        statement = self.submitted(excursion=self.excursion)
        answer(statement, night_cost={"war": "mal eine Zahl"}, subsidy_to=self.owner.pk)
        self.assertConfirmRefused(statement, Statement.UNRESOLVED)

    # --- generating transactions --------------------------------------------

    def test_generate_transactions_says_they_exist_already(self):
        statement = self.submitted()
        self.pay(statement)
        r = self.post(statement, "generate-transactions")
        self.assertEqual(r.status_code, 422, r.content)
        self.assertEqual(r.json()["detail"], [str(_("Statement already has transactions."))])
        self.assertEqual(statement.transaction_set.count(), 1)

    def test_generate_transactions_names_the_missing_payer(self):
        statement = self.submitted()
        Bill.objects.create(
            statement=statement, short_description="Hütte", amount=50, costs_covered=True
        )
        r = self.post(statement, "generate-transactions")
        self.assertEqual(r.status_code, 422, r.content)
        self.assertEqual(
            r.json()["detail"],
            [str(_("Could not generate transactions. Ensure every covered bill has a payer."))],
        )
        self.assertFalse(statement.transaction_set.exists())

    # --- read-only fields ----------------------------------------------------

    def test_a_draft_s_status_is_read_only(self):
        statement = Statement.objects.create(
            short_description="Entwurf", explanation="", created_by=self.owner
        )
        r = self.client.patch(
            "/api/finance/statements/{}".format(statement.pk),
            data={"status": Statement.CONFIRMED, "explanation": "geändert"},
            content_type="application/json",
            **self.auth(self.owner_user),
        )
        self.assertEqual(r.status_code, 200, r.content)
        statement.refresh_from_db()
        self.assertEqual(statement.status, Statement.UNSUBMITTED)
        self.assertEqual(statement.explanation, "geändert")

    # --- confirmed statements are closed ------------------------------------

    def test_a_confirmed_statement_cannot_be_changed(self):
        statement = self.confirmed()
        r = self.client.patch(
            "/api/finance/statements/{}".format(statement.pk),
            data={"short_description": "Nachträglich"},
            content_type="application/json",
            **self.auth(self.manager_user),
        )
        self.assertEqual(r.status_code, 422, r.content)
        statement.refresh_from_db()
        self.assertEqual(statement.short_description, "Abrechnung")

    def test_a_confirmed_statement_cannot_be_deleted(self):
        statement = self.confirmed()
        r = self.client.delete(
            "/api/finance/statements/{}".format(statement.pk), **self.auth(self.manager_user)
        )
        self.assertEqual(r.status_code, 403, r.content)
        self.assertTrue(Statement.objects.filter(pk=statement.pk).exists())

    def test_a_confirmed_statement_is_not_processed_again(self):
        statement = self.confirmed()
        for action in ("submit", "confirm", "reject", "generate-transactions"):
            with self.subTest(action=action):
                r = self.post(statement, action)
                self.assertEqual(r.status_code, 422, r.content)
                statement.refresh_from_db()
                self.assertTrue(statement.confirmed)

    def test_unconfirm_clears_who_confirmed_and_when(self):
        statement = self.confirmed()
        self.assertIsNotNone(statement.confirmed_by)
        r = self.post(statement, "unconfirm")
        self.assertEqual(r.status_code, 200, r.content)
        statement.refresh_from_db()
        self.assertEqual(statement.status, Statement.SUBMITTED)
        self.assertIsNone(statement.confirmed_by)
        self.assertIsNone(statement.confirmed_date)


# ``contrib.api.perms.get_member``'s refusal.
NO_MEMBER = "No member is linked to this account."
EXCLUDED_SIGNER = "The section's rules exclude you from signing this statement."


class UpgradeParityApiTestCase(ApiTestMixin, TestCase):
    """Shared plumbing for the two cases from ``finance/tests/upgrade.py``."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.payee = a_member("Anna")

    def post(self, statement, action, user, **data):
        return self.client.post(
            "/api/finance/statements/{}/{}".format(statement.pk, action),
            data=data,
            content_type="application/json",
            **self.auth(user),
        )


def detail(response):
    """The ``detail`` of a refusal as one string, whether it came as a list or not."""
    value = response.json()["detail"]
    return " ".join(value) if isinstance(value, list) else value


class ConfirmFromAnAccountWithoutAMemberTestCase(UpgradeParityApiTestCase):
    """The treasurer's account holds every finance permission but has no member record."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.admin = User.objects.create_user("kasse", password="secret", is_staff=True)
        cls.admin.user_permissions.add(
            *Permission.objects.filter(content_type__app_label="finance")
        )
        cls.admin = User.objects.get(pk=cls.admin.pk)
        cls.statement = a_payable_statement(cls.payee)

    def assertNothingSigned(self):
        statement = Statement.objects.get(pk=self.statement.pk)
        self.assertFalse(statement.confirmed)
        self.assertIsNone(statement.confirmed_by)
        self.assertFalse(statement.approval_set.exists(), "a signature that counts for nothing")

    def test_confirm_says_nobody_may_sign(self):
        # The admin says why (NOBODY), and so does the API: the rules are asked
        # before ``get_member`` refuses the account.
        r = self.post(self.statement, "confirm", self.admin)
        self.assertEqual(r.status_code, 422, r.content)
        self.assertTrue(says(detail(r), NOBODY, name="Freigabe"), r.content)
        self.assertNothingSigned()

    def test_confirm_is_refused_once_somebody_may_sign(self):
        # With a member who may sign, the step is open; the account without a
        # member record still signs nothing.
        a_user("bernd", permitted=True)
        self.statement = a_payable_statement(self.payee)
        r = self.post(self.statement, "confirm", self.admin)
        self.assertEqual(r.status_code, 403, r.content)
        self.assertTrue(says(r.json()["detail"], NO_MEMBER), r.content)
        self.assertNothingSigned()


class FirstOfTwoSignaturesTestCase(UpgradeParityApiTestCase):
    """Over 1,000 euro the two-signatures rules want a second signature."""

    def setUp(self):
        super().setUp()
        with TemporaryDirectory() as directory:
            (Path(directory) / "__init__.py").write_text(TWO_SIGNATURES, encoding="utf-8")
            _row, problems = import_from_directory(Path(directory), name="two-signatures")
        self.assertEqual(problems, [])
        self.user, self.treasurer = a_user("kasse", permitted=True)
        self.user.is_staff = True
        self.user.save()
        a_user("bernd", permitted=True)
        self.statement = a_payable_statement(self.payee, Decimal("1200.00"))

    def assertRecordedButUnconfirmed(self):
        statement = Statement.objects.get(pk=self.statement.pk)
        self.assertFalse(statement.confirmed)
        self.assertIsNone(statement.confirmed_by)
        self.assertEqual(statement.approval_set.get().member, self.treasurer)
        return statement

    def test_approve_records_the_first_signature(self):
        r = self.post(self.statement, "approve", self.user, note="Erste")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertRecordedButUnconfirmed()
        body = r.json()
        self.assertFalse(body["approved"])
        self.assertEqual(
            [(s["member"]["id"], s["note"]) for s in body["signatures"]],
            [(self.treasurer.pk, "Erste")],
        )
        # What the admin's message says in words: more signatures are due.
        steps = {c["name"]: c for c in body["constraints"]}
        self.assertTrue(steps["Kasse"]["satisfied"])
        self.assertFalse(steps["Vorstand"]["satisfied"])
        self.assertEqual(steps["Vorstand"]["missing"], 1)

    def test_confirm_records_the_first_signature(self):
        self.post(self.statement, "confirm", self.user)
        self.assertRecordedButUnconfirmed()

    def test_confirm_says_the_signature_is_recorded(self):
        # The admin flashes RECORDED; the API answers 200 with the statement,
        # still unconfirmed, and says the same in ``message``.
        r = self.post(self.statement, "confirm", self.user)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertRecordedButUnconfirmed()
        body = r.json()
        self.assertFalse(body["confirmed"])
        self.assertTrue(says(body["message"], RECORDED, name=str(self.statement)), r.content)

    def test_the_payee_may_not_confirm_their_own_payout(self):
        # Two others sign and the statement is paid out, then unconfirmed: the
        # quorum is still met. The payee, whom the rules exclude from signing,
        # was refused on ``/approve`` but paid it out again on ``/confirm``.
        _user, bernd = a_user("berta", permitted=True)
        _user, clara = a_user("clara", permitted=True)
        statement = a_payable_statement(self.treasurer, Decimal("1200.00"))
        statement.approve(bernd)
        self.assertTrue(Statement.objects.get(pk=statement.pk).approve(clara))
        Statement.objects.filter(pk=statement.pk).update(
            status=Statement.SUBMITTED, confirmed_date=None, confirmed_by=None
        )
        r = self.post(statement, "confirm", self.user)
        self.assertEqual(r.status_code, 422, r.content)
        self.assertTrue(says(detail(r), EXCLUDED_SIGNER), r.content)
        statement = Statement.objects.get(pk=statement.pk)
        self.assertFalse(statement.confirmed)
        self.assertFalse(statement.approval_set.filter(member=self.treasurer).exists())
        self.assertFalse(statement.confirm(self.treasurer))
        # Somebody the rules do not exclude still confirms it.
        self.assertTrue(statement.confirm(bernd))

    def test_confirm_and_send_mails_nothing_before_the_payout(self):
        with mock.patch.object(Statement, "send_summary") as send_summary:
            r = self.post(self.statement, "confirm?send=true", self.user)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertRecordedButUnconfirmed()
        send_summary.assert_not_called()


#: Rules with a step that applies only to large statements and a forbid that
#: leaves a member out of that step alone: the board signs from 1,000 euro on,
#: but not a statement one of them created.
BOARD_ABOVE_A_THOUSAND = '''
from kompass.rules import Constraint, Forbid, Ruleset, SECTION, PARTICIPANTS, Transfer


class BoardAboveAThousand(Ruleset):
    """The treasury signs, the board too from 1,000 euro on; nobody signs their own."""

    name = "board-above-a-thousand"
    permissions = (
        "finance.process_statementsubmitted",
        "finance.may_manage_confirmed_statements",
    )
    balance = (PARTICIPANTS, SECTION, "participant_contribution")

    def inputs(self, ctx):
        return []

    def transfers(self, ctx):
        transfers = []
        for bill in ctx.bills:
            if bill.covered and bill.payer is not None:
                transfers.append(
                    Transfer(SECTION, bill.payer, bill.amount, "bill", rule_id="bills")
                )
        return transfers, []

    def approval(self, ctx, transfers):
        board = ctx.permission_holders("finance.may_manage_confirmed_statements")
        treasury = [
            m for m in ctx.permission_holders("finance.process_statementsubmitted")
            if m not in board
        ]
        return (
            [
                Constraint(
                    name="Kasse",
                    description="Eine Unterschrift aus der Kasse",
                    applicable=True,
                    required=1,
                    eligible=treasury,
                ),
                Constraint(
                    name="Vorstand",
                    description="Eine Unterschrift aus dem Vorstand ab 1.000 Euro",
                    applicable=sum((t.amount for t in transfers), 0) >= 1000,
                    required=1,
                    eligible=board,
                ),
            ],
            [Forbid("Ersteller", applies_to=lambda m: m == ctx.statement.creator)],
        )


ruleset = BoardAboveAThousand()
'''


class ExcludedFromAStepThatDoesNotApplyTestCase(UpgradeParityApiTestCase):
    """A forbid on a step the statement does not need does not refuse a confirm."""

    def setUp(self):
        super().setUp()
        with TemporaryDirectory() as directory:
            (Path(directory) / "__init__.py").write_text(BOARD_ABOVE_A_THOUSAND, encoding="utf-8")
            _row, problems = import_from_directory(Path(directory), name="board-above-a-thousand")
        self.assertEqual(problems, [])
        _user, self.treasurer = a_user("kasse", permitted=True)
        self.board_user, self.board = a_user("vorstand", permitted=True)
        self.board_user.user_permissions.add(
            Permission.objects.get(
                content_type__app_label="finance", codename="may_manage_confirmed_statements"
            )
        )
        self.board_user.is_staff = True
        self.board_user.save()
        self.board_user = User.objects.get(pk=self.board_user.pk)

    def a_paid_out_then_unconfirmed_statement(self, amount, signers):
        # Created by the board member for somebody else; the signers pay it out
        # and an unconfirm hands it back with the quorum still met.
        statement = Statement.objects.create(short_description="Seil", created_by=self.board)
        Bill.objects.create(
            statement=statement,
            short_description="Seil",
            amount=amount,
            costs_covered=True,
            paid_by=self.payee,
        )
        statement.submit(submitter=self.payee)
        statement.generate_transactions()
        statement.transaction_set.update(ledger=Ledger.objects.get_or_create(name="Konto")[0])
        statement = Statement.objects.get(pk=statement.pk)
        for signer in signers:
            statement.approve(signer)
        statement = Statement.objects.get(pk=statement.pk)
        self.assertTrue(statement.confirmed)
        Statement.objects.filter(pk=statement.pk).update(
            status=Statement.SUBMITTED, confirmed_date=None, confirmed_by=None
        )
        return Statement.objects.get(pk=statement.pk)

    def test_the_board_member_confirms_below_a_thousand(self):
        # The board's step does not apply, so its forbid says nothing here.
        statement = self.a_paid_out_then_unconfirmed_statement(Decimal("10.00"), [self.treasurer])
        excluded = {s.name: s.excluded for s in statement.live_approval_states}
        self.assertEqual([e.member for e in excluded["Vorstand"]], [self.board.pk])
        self.assertFalse(statement.excludes_signer(self.board))
        r = self.post(statement, "confirm", self.board_user)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(Statement.objects.get(pk=statement.pk).confirmed)

    def test_the_board_member_is_refused_from_a_thousand_on(self):
        # Where the step applies, the forbid holds, as on ``/approve``.
        _user, other = a_user("berta", permitted=True)
        other.user.user_permissions.add(
            Permission.objects.get(
                content_type__app_label="finance", codename="may_manage_confirmed_statements"
            )
        )
        statement = self.a_paid_out_then_unconfirmed_statement(
            Decimal("1200.00"), [self.treasurer, other]
        )
        self.assertTrue(statement.excludes_signer(self.board))
        r = self.post(statement, "confirm", self.board_user)
        self.assertEqual(r.status_code, 422, r.content)
        self.assertTrue(says(detail(r), EXCLUDED_SIGNER), r.content)
        self.assertFalse(Statement.objects.get(pk=statement.pk).confirmed)
