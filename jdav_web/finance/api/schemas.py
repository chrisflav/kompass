"""Read/write schemas for the finance API.

Money figures are surfaced as ``float`` to keep the JSON contract simple for the
TypeScript frontend; the underlying model stores them as ``Decimal``. Write
schemas keep money as ``Decimal`` so a client-supplied amount is never assigned
to a ``DecimalField`` as a float — the in-memory instance would then mix the two
types and every computed money property would raise ``Decimal + float``. The rich
``StatementOut`` mirrors the values that ``Statement.template_context`` and the
computed money properties expose, while ``StatementBrief`` carries only the
identity/status a list row needs.
"""

from datetime import datetime
from decimal import Decimal
from typing import Any

from contrib.api.field_permissions import field_permission
from contrib.api.flags import flags
from contrib.api.flags import request_of
from contrib.api.resolvers import may_view_field
from finance.models import Bill
from finance.models import Statement
from finance.models import Transaction
from members.api.schemas import ExcursionBrief
from members.api.schemas import MemberRef
from ninja import ModelSchema
from ninja import Schema

from .guards import bill_permissions
from .guards import BillPermissions
from .guards import confirm_refusal
from .guards import statement_permissions
from .guards import statement_row_permissions
from .guards import StatementPermissions
from .guards import StatementRowPermissions


class LedgerBrief(Schema):
    id: int
    name: str


class TransactionIssueOut(Schema):
    """A per-recipient mismatch between the planned transactions and the costs.

    Resolves off ``finance.models.TransactionIssue`` (``member`` / ``current`` /
    ``target`` / ``difference``); surfaced by ``StatementOut.transaction_issues``
    so the SPA can render the soll/ist comparison from the submitted-statement
    review screen.
    """

    member: MemberRef
    current: float
    target: float
    difference: float


class TransferPartyOut(Schema):
    """One end of a transfer: a member, the section, or the participants.

    ``member`` is filled only for ``kind == "member"``; the other two parties
    are the section's own money and the participants' contributions, which
    have no bank account of their own in Kompass.
    """

    kind: str
    member: MemberRef | None = None


class TransferOut(Schema):
    """One movement of money the section's rules resolved.

    The payout list, as the rules see it rather than as the statement's
    columns happen to be shaped: who owes whom how much, under which rule, and
    in which category. The last transfer of a statement is the engine's
    balancing one — what the participants' contributions have to cover — so the
    list adds up to zero by construction.

    ``reference`` is the text the generated bank transaction carries.
    """

    source: TransferPartyOut
    destination: TransferPartyOut
    amount: float
    category: str
    rule_id: str
    label: str = ""
    explanation: str = ""
    reference: str = ""


def bills():
    """Bills with their payer, named by :class:`MemberRef`."""
    return Bill.objects.select_related("paid_by")


def transactions():
    """Transactions with what :class:`TransactionOut` resolves loaded in bulk.

    Recipient and confirmer are named by :class:`MemberRef`.
    """
    return Transaction.objects.select_related("member", "ledger", "confirmed_by")


class BillBrief(ModelSchema):
    id: int
    amount: float
    costs_covered: bool
    refunded: bool
    statement_id: int
    paid_by: MemberRef | None = None
    # Proof info is carried on the brief (not just ``BillOut``) so the statement
    # flow can flag bills without a receipt and the review screen can show the
    # evidence without fetching every bill individually.
    proof_url: str | None = None
    has_proof: bool

    class Meta:
        model = Bill
        fields = ["short_description", "explanation"]

    @staticmethod
    def resolve_proof_url(obj) -> str | None:
        # ``GET /bills`` lists bills whose receipt the caller may not open.
        if obj.proof and not getattr(obj, "hide_proof", False):
            return obj.proof.url
        return None

    @staticmethod
    def resolve_has_proof(obj) -> bool:
        return bool(obj.proof)


class BillOut(ModelSchema):
    id: int
    amount: float
    statement_id: int
    paid_by: MemberRef | None = None
    proof_url: str | None = None
    has_proof: bool
    permissions: BillPermissions

    class Meta:
        model = Bill
        fields = ["short_description", "explanation", "costs_covered", "refunded"]

    @staticmethod
    def resolve_permissions(obj, context) -> BillPermissions:
        return flags(context, bill_permissions, obj, BillPermissions)

    @staticmethod
    def resolve_proof_url(obj) -> str | None:
        if obj.proof:
            return obj.proof.url
        return None

    @staticmethod
    def resolve_has_proof(obj) -> bool:
        return bool(obj.proof)


class StatementBrief(ModelSchema):
    # Declared explicitly so the response contract types it as a required
    # non-null int (ModelSchema would otherwise mark the AutoField optional).
    id: int
    title: str
    status_display: str
    submitted: bool
    confirmed: bool
    excursion_id: int | None = None
    created_by: MemberRef | None = None
    total: float
    total_pretty: str
    permissions: StatementRowPermissions

    class Meta:
        model = Statement
        fields = ["short_description", "status", "submitted_date", "confirmed_date"]

    @staticmethod
    def resolve_permissions(obj, context) -> StatementRowPermissions:
        return flags(context, statement_row_permissions, obj, StatementRowPermissions)

    @staticmethod
    def resolve_status_display(obj) -> str:
        return obj.get_status_display()

    @staticmethod
    def resolve_total(obj) -> float:
        return obj.total

    @staticmethod
    def resolve_total_pretty(obj) -> str:
        return obj.total_pretty()


class StatementOut(ModelSchema):
    id: int
    title: str
    status_display: str
    submitted: bool
    confirmed: bool
    is_valid: bool
    validity: int
    validity_display: str
    transaction_issues: list[TransactionIssueOut] = []
    excursion: ExcursionBrief | None = None
    created_by: MemberRef | None = None
    submitted_by: MemberRef | None = None
    confirmed_by: MemberRef | None = None
    # The three party-valued answers, resolved to people. They are a *reading*
    # of ``inputs``, not fields: the record view and the excursion's finance
    # overview narrate the Heidelberg payout and name its recipients, and the
    # answers they name are the ones the section's rules asked for. Writing one
    # is ``PATCH`` with ``inputs``, which checks it against its declaration.
    subsidy_to: MemberRef | None = None
    ljp_to: MemberRef | None = None
    allowance_to: list[MemberRef] = []
    night_cost: float
    bills: list[BillBrief] = []
    # The payout, as the rules resolved it. Every money figure below is a
    # summary of these, so a client that wants the breakdown reads them
    # instead of re-deriving it from the named totals.
    transfers: list[TransferOut] = []
    # Computed money figures (mirroring ``template_context`` / the properties).
    total: float
    total_bills: float
    total_bills_theoretic: float
    total_bills_not_covered: float
    total_theoretic: float
    total_allowance: float
    allowance_per_yl: float
    allowances_paid: int
    total_subsidies: float
    subsidies_paid: float
    total_transportation: float
    transportation_per_yl: float
    total_nights: float
    nights_per_yl: float
    real_night_cost: float
    euro_per_km: float
    total_per_yl: float
    total_staff: float
    total_staff_paid: float
    theoretical_total_staff: float
    real_staff_count: int
    total_org_fee: float
    total_org_fee_theoretical: float
    paid_ljp_contributions: float
    permissions: StatementPermissions
    # Why the caller cannot confirm (``permissions.confirm`` is false), for a
    # caller who may view the statement and process submitted statements;
    # ``None`` otherwise. See :func:`finance.api.guards.confirm_refusal`.
    confirm_refusal: str | None = None

    class Meta:
        model = Statement
        fields = [
            "short_description",
            "explanation",
            "status",
            "submitted_date",
            "confirmed_date",
        ]

    @staticmethod
    def resolve_status_display(obj) -> str:
        return obj.get_status_display()

    @staticmethod
    def resolve_is_valid(obj) -> bool:
        return obj.is_valid()

    @staticmethod
    def resolve_validity_display(obj) -> str:
        return str(obj.validity_display)

    @staticmethod
    def resolve_transaction_issues(obj):
        return obj.transaction_issues

    @staticmethod
    def resolve_allowance_to(obj):
        return obj.allowance_to

    @staticmethod
    def resolve_night_cost(obj) -> float:
        return obj.night_cost

    @staticmethod
    def resolve_bills(obj):
        return obj.bill_set.all()

    @staticmethod
    def resolve_transfers(obj):
        return obj.transfer_payload()

    @staticmethod
    def resolve_permissions(obj, context) -> StatementPermissions:
        return flags(context, statement_permissions, obj, StatementPermissions)

    @staticmethod
    def resolve_confirm_refusal(obj, context) -> str | None:
        request = request_of(context)
        if request is None:
            return None
        return confirm_refusal(request, obj)


class StatementConfirmOut(StatementOut):
    """The statement after a confirm.

    Under rules that ask for more than one signature a confirm can record a
    signature without paying out: ``confirmed`` is then still false and
    ``message`` says that the signature is in. It is empty after a payout.
    """

    message: str | None = None


class TransactionBrief(ModelSchema):
    id: int
    amount: float
    confirmed: bool
    confirmed_date: datetime | None = None
    statement_id: int
    member: MemberRef
    ledger: LedgerBrief | None = None
    confirmed_by: MemberRef | None = None

    class Meta:
        model = Transaction
        fields = ["reference"]


class TransactionOut(ModelSchema):
    id: int
    amount: float
    confirmed: bool
    confirmed_date: datetime | None = None
    statement_id: int
    member: MemberRef
    ledger: LedgerBrief | None = None
    confirmed_by: MemberRef | None = None
    # The payout screen lists the account each transfer goes to and renders
    # ``code`` (the EPC-QR payload, which carries the IBAN) as a QR code,
    # mirroring the admin's confirm view. That view is the only place the admin
    # shows bank details, and it is gated on ``process_statementsubmitted``
    # (``StatementAdmin.overview_view``, ``admin/confirmed_statement.html``), so
    # both are null for anyone else. ``iban_valid`` is a flag the admin shows to
    # every statement viewer (``submit_statement.html``), so it stays.
    code: str | None = None
    iban: str | None = None
    iban_valid: bool = False

    class Meta:
        model = Transaction
        fields = ["reference"]

    @staticmethod
    def resolve_code(obj, context) -> str | None:
        if not may_view_field(context, field_permission("finance.transaction", "code")):
            return None
        return obj.code()

    @staticmethod
    def resolve_iban(obj, context) -> str | None:
        if not may_view_field(context, field_permission("finance.transaction", "iban")):
            return None
        return obj.member.iban or ""

    @staticmethod
    def resolve_iban_valid(obj) -> bool:
        return obj.member.iban_valid


class StatementCreate(Schema):
    """A new draft. The answers come afterwards, through ``inputs``.

    ``night_cost`` used to be here, because it used to be a column; a create
    now says what the statement is for and nothing a section's rules might not
    ask about.
    """

    short_description: str
    explanation: str = ""
    excursion_id: int | None = None


class StatementUpdate(Schema):
    """Editable draft fields; PATCH semantics (only supplied fields applied).

    ``inputs`` is the answers by declaration key, validated against what the
    section's rules actually ask for (``GET .../form``). It replaces the four
    fields that were here — ``night_cost``, ``allowance_to_ids``,
    ``subsidy_to_id`` and ``ljp_to_id`` — which were four fields because they
    were four columns on ``Statement``, and so a section whose rules ask a
    fifth question had no way to be asked it. A key the rules do not ask for is
    refused; a key left out is unchanged.
    """

    short_description: str | None = None
    explanation: str | None = None
    # The associated excursion stays editable while the statement is a draft, so
    # picking the wrong one in the submission flow is a correction rather than a
    # delete-and-start-over. ``update_statement`` refuses any edit once submitted.
    # Changing it drops every answer that named a person, because the people the
    # rules offer are the incoming trip's.
    excursion_id: int | None = None
    inputs: dict[str, Any] | None = None


class BillCreate(Schema):
    statement_id: int
    short_description: str
    explanation: str = ""
    amount: Decimal = Decimal(0)
    paid_by_id: int | None = None
    costs_covered: bool = False


class BillUpdate(Schema):
    short_description: str | None = None
    explanation: str | None = None
    amount: Decimal | None = None
    paid_by_id: int | None = None
    costs_covered: bool | None = None
    refunded: bool | None = None


class ChoiceOut(Schema):
    """A single ``{value, label}`` option for a Django choice field."""

    value: int
    label: str


class FinanceEnumsOut(Schema):
    """Labelled choices for the finance app's choice fields (for SPA selects)."""

    status: list[ChoiceOut]


# --- excursion finance overview (the admin's "Finance overview" estimate) ---


class OverviewRecipient(Schema):
    """A contribution recipient shown with its bank-account validity."""

    name: str
    iban_valid: bool


class OverviewBill(Schema):
    """A bill row in the finance overview's expenses table."""

    short_description: str
    explanation: str
    amount: float
    paid_by_name: str | None = None
    paid_by_iban_valid: bool = False


class OverviewSeminarDay(Schema):
    """A single seminar day derived from the LJP interventions."""

    day: str
    total_duration: float
    sum_days: float


class FinanceOverviewOut(Schema):
    """The excursion's estimated cost / contribution overview.

    Mirrors ``admin/freizeit_finance_overview.html`` (built from
    ``Statement.template_context`` plus the excursion's LJP / cost properties).
    An estimate, not a guaranteed cost plan.
    """

    statement_id: int
    excursion_name: str
    submitted: bool

    # Expenses
    bills: list[OverviewBill] = []
    total_bills_theoretic: float

    # Per-youth-leader contribution breakdown
    staff_count: int
    nights: int
    price_per_night: float
    nights_per_yl: float
    duration: float
    allowance_per_day: float
    allowance_per_yl: float
    kilometers_traveled: float
    means_of_transport: str
    euro_per_km: float
    transportation_per_yl: float

    # Allowance / subsidy recipients
    allowances_paid: int
    real_staff_count: int
    allowance_to: list[OverviewRecipient] = []
    allowance_to_valid: bool
    subsidy_to: OverviewRecipient | None = None
    total_subsidies: float

    # Org fee
    total_org_fee: float
    total_org_fee_theoretical: float
    org_fee: float
    old_participant_count: int

    # LJP contributions
    ljp_to: OverviewRecipient | None = None
    ljp_contributions: float
    total_seminar_days: float
    ljp_participant_count: int
    theoretic_ljp_participant_count: int
    seminar_days: list[OverviewSeminarDay] = []

    # Summary
    total_relative_costs: float


# --- the form, the preflight and the signatures (derived from the rules) ---


class InputOptionOut(Schema):
    """One person a party-valued answer may name."""

    id: int
    name: str


class InputDeclarationOut(Schema):
    """One question the section's rules ask about a statement.

    Derived from :meth:`kompass.rules.Ruleset.inputs`, so a section that asks
    for something else gets a different form without anybody editing the API.
    ``type`` is the widget vocabulary — ``money``, ``int``, ``bool``, ``text``,
    ``choice``, ``member``, ``member_set`` — and ``options`` is the domain a
    party-valued answer may be picked from, resolved to names here because the
    rules themselves never see them.
    """

    key: str
    label: str
    type: str
    required: bool
    help: str = ""
    max: int | None = None
    options: list[InputOptionOut] = []


class StatementFormOut(Schema):
    """The questions this statement still has to answer, and its answers.

    ``relevant_inputs`` is asked, not ``inputs``, so a ruleset may retire a
    question once an earlier answer makes it moot — and ``answers`` is
    restricted to the keys that survived that, so a retired answer is not
    handed back to a client to re-submit. The values are as
    ``Statement.inputs`` holds them: money as a string, a person as an id, a
    set of people as a list of ids.
    """

    statement_id: int
    inputs: list[InputDeclarationOut] = []
    answers: dict[str, Any] = {}


class CheckOut(Schema):
    """One precondition for handing a statement in, and whether it holds."""

    ok: bool
    message: str


class PreflightOut(Schema):
    """What stands between this statement and being handed in."""

    statement_id: int
    ok: bool
    checks: list[CheckOut] = []
    failing: list[CheckOut] = []
    errors: list[str] = []


class ExclusionOut(Schema):
    """One person a forbid (or the permission check) removed from a constraint."""

    member: MemberRef | None = None
    forbid: str


class ApprovalConstraintOut(Schema):
    """One signature the rules asked for, and where it stands.

    ``applicable`` and ``satisfied`` are separate states, and an override is a
    third: a constraint that was waved through stays in the list with who did
    it and why, rather than disappearing.
    """

    name: str
    description: str = ""
    applicable: bool
    required: int
    satisfied: bool
    overridden: bool
    open: bool
    missing: int
    state_display: str
    eligible: list[MemberRef] = []
    signed_by: list[MemberRef] = []
    excluded: list[ExclusionOut] = []
    overridden_by: MemberRef | None = None
    override_reason: str = ""


class SignatureOut(Schema):
    """One signature on a statement."""

    member: MemberRef | None = None
    at: datetime
    note: str = ""


class StatementApprovalOut(Schema):
    """Who has to sign a statement off, and who has.

    Routing runs on the resolved transfers rather than on the statement's
    fields, which is what lets a rule say "nobody who receives money from this
    statement" — so this list is frozen at submission, beside the payout.
    """

    statement_id: int
    approved: bool
    may_approve: bool
    constraints: list[ApprovalConstraintOut] = []
    signatures: list[SignatureOut] = []


class ApprovalCreate(Schema):
    """A signature, with an optional note for the record."""

    note: str = ""


class ApprovalOverride(Schema):
    """Signing a constraint off without its quorum, on the record."""

    name: str
    reason: str
