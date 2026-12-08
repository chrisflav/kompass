"""Finance API routes.

Permission model reuse:

* ``Statement`` is a :class:`contrib.models.CommonModel`, so it carries the
  custom object-level rules permissions (``view_obj``/``change_obj``/
  ``delete_obj``) and is listed via :func:`contrib.permissions.scope_queryset`.
  The stateful actions reproduce the exact guards and global permissions the
  admin enforces (``process_statementsubmitted`` for submitted-stage actions,
  ``may_manage_confirmed_statements`` for unconfirming).
* ``Bill`` is a ``CommonModel`` too, but its object-level rules live only on the
  ``BillOn*Proxy`` proxies (the base ``Bill`` has none, and it is not handled by
  the member queryset filter). A bill's visibility/editability follows its parent
  statement, so bills are authorized through the statement's object permissions —
  reusing the same predicates rather than inventing new ones.
* ``Transaction`` is a plain model gated by the standard ``view_transaction``
  permission. ``TransactionAdmin`` is read-only; transactions are only changed
  through the inline on a submitted statement (see ``finance.api.inlines``).
"""

from contrib.api.perms import authorize
from contrib.api.perms import get_authorized
from contrib.api.perms import get_member
from contrib.api.perms import partial_clean
from contrib.api.perms import set_scalar_fields
from contrib.permissions import scope_queryset
from contrib.uploads import accept_upload
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Prefetch
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils.translation import gettext_lazy as _
from finance.inputs import clean as clean_inputs
from finance.inputs import party_keys
from finance.inputs import rendered as rendered_inputs
from finance.inputs import stored as stored_inputs
from finance.models import Bill
from finance.models import Ledger
from finance.models import Statement
from finance.models import Transaction
from members.models import Freizeit
from members.models import Member
from members.models import NewMemberOnList
from ninja import File
from ninja import Form
from ninja import Router
from ninja import Schema
from ninja.files import UploadedFile

from .approval import approval_payload
from .inlines import authorize_transaction_inline
from .schemas import ApprovalCreate
from .schemas import ApprovalOverride
from .schemas import BillBrief
from .schemas import BillCreate
from .schemas import BillOut
from .schemas import bills
from .schemas import BillUpdate
from .schemas import FinanceEnumsOut
from .schemas import FinanceOverviewOut
from .schemas import PreflightOut
from .schemas import StatementApprovalOut
from .schemas import StatementBrief
from .schemas import StatementConfirmOut
from .schemas import StatementCreate
from .schemas import StatementFormOut
from .schemas import StatementOut
from .schemas import StatementUpdate
from .schemas import TransactionBrief
from .schemas import TransactionOut
from .schemas import transactions

router = Router()

# Reproduces the ``RestrictedFileField`` constraints on ``Bill.proof``.
PROOF_CONTENT_TYPES = ["application/pdf", "image/jpeg", "image/png", "image/gif"]
PROOF_MAX_UPLOAD_SIZE_MB = 5


def validate_proof(upload):
    """Enforce the ``Bill.proof`` upload constraints (type by content + size)."""
    accept_upload(upload, PROOF_CONTENT_TYPES)
    limit = PROOF_MAX_UPLOAD_SIZE_MB * 1024 * 1024
    if upload.size > limit:
        raise ValidationError(
            _("Please keep filesize under %(mb)s MiB.") % {"mb": PROOF_MAX_UPLOAD_SIZE_MB}
        )


# Sentinel distinguishing "field omitted from the PATCH" from "set to null".
_UNSET = object()


def _authorize_bill_change(request, bill):
    """Authorize editing ``bill`` the way the admin's bill inline did.

    The admin required both the statement's change rule (the parent form) and
    ``BillOnStatementProxy.change_obj`` (the inline). On a draft the first one
    already covers whoever files the statement. Once it is submitted the
    statement rule leaves only ``change_global_statement``, and the inline adds
    ``process_statementsubmitted``: the finance officer reviewing it, who is
    the one person ``costs_covered`` and ``refunded`` are for. The inline's
    third condition, ``creator | leader | change_global_billonstatementproxy``,
    is not repeated:
    the default Finance group (``members/migrations/0045``) holds none of
    them, so in the admin it could not mark a bill covered at all.
    """
    statement = bill.statement
    authorize(request, "finance.change_obj_statement", statement)
    if statement.submitted:
        authorize(request, "finance.process_statementsubmitted")


# The bill fields still editable on a submitted statement: ``costs_covered``,
# the one the admin leaves editable (``BillOnSubmittedStatementInline``), and
# ``refunded``, which the finance department records until the statement is
# paid out (confirmed).
SUBMITTED_BILL_FIELDS = {"costs_covered", "refunded"}

# Bill fields stored as text; ``null`` for one of them is stored as ``""``
# (``set_scalar_fields``), so that is what it is compared as.
BILL_TEXT_FIELDS = {"short_description", "explanation"}


def _normalized_bill_data(data):
    """``data`` as it would be stored, so unchanged values compare equal.

    ``null`` for a text field becomes ``""``, and ``null`` for one of the
    non-nullable other fields means "leave it as it is" (storing it would
    violate the column).
    """
    return {
        field: "" if value is None and field in BILL_TEXT_FIELDS else value
        for field, value in data.items()
        if value is not None or field in BILL_TEXT_FIELDS or field == "paid_by"
    }


def _guard_costs_covered(request, covered, current=False):
    """Refuse deciding ``costs_covered`` without ``process_statementsubmitted``.

    The admin's draft bill inline has no ``costs_covered`` field: whoever files
    a statement never sets it. Only the finance officer does, reviewing the
    submitted statement. ``submit()`` freezes the covered bills into the
    obligations, so a covered draft bill would decide its own reimbursement.
    """
    if covered != current and not request.user.has_perm("finance.process_statementsubmitted"):
        raise ValidationError(
            {"costs_covered": _("Only the finance department decides which costs are covered.")}
        )


def _guard_bill_fields(request, bill, data):
    """Refuse bill changes the statement's stage no longer allows.

    Reproduces the admin: a confirmed statement is not editable at all
    (``StatementAdmin.has_change_permission``), and a submitted one shows its
    bills with everything but ``costs_covered`` read-only; ``refunded`` stays
    editable too, until the statement is paid out. Only *changes* are refused,
    so a client sending a bill's unchanged values back is not.
    """
    statement = bill.statement
    if not statement.submitted:
        if "costs_covered" in data:
            _guard_costs_covered(request, data["costs_covered"], bill.costs_covered)
        return
    if statement.confirmed:
        raise ValidationError(_("Bills of a confirmed statement can no longer be edited."))
    current = {
        "short_description": bill.short_description,
        "explanation": bill.explanation,
        "amount": bill.amount,
        "paid_by": bill.paid_by_id,
    }
    errors = {
        field: _("This field can no longer be changed once the statement is submitted.")
        for field, value in data.items()
        if field not in SUBMITTED_BILL_FIELDS and value != current[field]
    }
    if errors:
        raise ValidationError(errors)


def _guard_statement_draft(statement):
    """Refuse adding bills or proofs to a submitted statement.

    The admin adds bills only through the draft inline (``add_obj`` on
    ``BillOnStatementProxy`` requires ``not_submitted``) and shows ``proof``
    read-only once submitted. ``change_obj_statement`` alone does not encode
    this: ``change_global_statement`` grants it in every stage.
    """
    if statement.submitted:
        raise ValidationError(_("Submitted statements can no longer be edited."))


def _bindable_excursion(request, excursion_id, statement=None):
    """The excursion ``excursion_id`` names, if the caller may tie a statement to it.

    The admin never lets a statement's ``excursion`` be picked: it is read-only
    on the statement, and an excursion's statement is created on the excursion
    itself, by its youth leaders (``StatementOnExcursionProxy.add_obj``). The
    same rule is checked here, so nobody attaches a draft to somebody else's
    trip and reads its finance overview through it. ``Statement.excursion`` is
    unique, so a trip that already has another statement is refused too.
    """
    excursion = get_object_or_404(Freizeit, pk=excursion_id)
    if not request.user.has_perm("finance.add_obj_statementonexcursionproxy", excursion):
        raise ValidationError(
            {"excursion": _("You can only file statements for excursions you lead.")}
        )
    others = Statement.objects.filter(excursion=excursion)
    if statement is not None:
        others = others.exclude(pk=statement.pk)
    if others.exists():
        raise ValidationError({"excursion": _("This excursion already has a statement.")})
    return excursion


def _guard_excursion_release(request, statement):
    """Refuse moving a statement off its excursion unless the caller leads it.

    In the admin a statement's ``excursion`` never changes: it is read-only on
    the statement, and an excursion's statement lives in the excursion's
    inline, which only its youth leaders may change
    (``StatementOnExcursionProxy.change_obj``). The SPA's first step lets a
    draft's trip be corrected, so that is the rule asked here, of the trip being
    left: anybody else, such as the office user who created the trip and with it
    its statement, would leave its finance overview and LJP export without one.
    """
    old = statement.excursion
    if old is None:
        return
    if not request.user.has_perm("finance.change_obj_statementonexcursionproxy", old):
        raise ValidationError(
            {"excursion": _("Only the youth leaders of its excursion can move this statement.")}
        )


# --- enums / choices ------------------------------------------------------


@router.get("/enums", response=FinanceEnumsOut)
def finance_enums(request):
    """Labelled choices for the finance app's choice fields (any authenticated user).

    Lets the SPA render labelled ``<select>`` widgets. Currently the only choice
    field in the finance app is ``Statement.status``.
    """
    status = [
        {"value": value, "label": str(label)}
        for value, label in Statement._meta.get_field("status").choices
    ]
    return {"status": status}


# --- statements -----------------------------------------------------------


@router.get("/statements", response=list[StatementBrief])
def list_statements(request):
    """Statements the user may list, scoped by the shared permission filter."""
    # Every row computes its total from its bills, allowances and excursion, so
    # those relations are loaded in bulk rather than once per statement.
    queryset = (
        Statement.objects.select_related("created_by", "excursion", "excursion__ljpproposal")
        .prefetch_related(
            "bill_set",
            # A submitted statement's total is read off its frozen rows.
            "obligation_set",
            "excursion__jugendleiter",
            "excursion__membersonlist__member",
            "excursion__ljpproposal__intervention_set",
        )
        .order_by("-submitted_date")
    )
    # Each row reads its total twice; resolve it once.
    return [
        statement.pin_rule_result()
        for statement in scope_queryset(request.user, queryset, model=Statement)
    ]


def _statement_detail():
    """Statements with what :class:`StatementOut` resolves loaded in bulk.

    The figures read the bills, transactions and excursion over and over, and
    every bill and transaction names its members.
    """
    return Statement.objects.select_related(
        "created_by", "submitted_by", "confirmed_by", "excursion", "excursion__ljpproposal"
    ).prefetch_related(
        Prefetch("bill_set", queryset=bills()),
        Prefetch("transaction_set", queryset=transactions()),
        "obligation_set",
        "excursion__groups__leiters",
        Prefetch("excursion__jugendleiter", queryset=Member.objects.prefetch_related("group")),
        Prefetch(
            "excursion__membersonlist", queryset=NewMemberOnList.objects.select_related("member")
        ),
        "excursion__ljpproposal__intervention_set",
    )


def _statement_response(statement):
    """``statement`` read back for a :class:`StatementOut` response.

    The schema reads some 25 figures, each through
    :attr:`Statement.rule_result`, which resolves a draft anew on every read;
    and the resolution reads the bills, the excursion and its list. Read back
    with :func:`_statement_detail` and pinned, that is one resolution over
    prefetched rows instead of 25 over the database. Only for the response,
    after every change is saved: a pinned result does not follow later edits.
    """
    return _statement_detail().get(pk=statement.pk).pin_rule_result()


@router.post("/statements", response=StatementOut)
def create_statement(request, payload: StatementCreate):
    """Create a draft statement (requires the global add permission)."""
    authorize(request, "finance.add_global_statement")
    excursion = None
    if payload.excursion_id is not None:
        excursion = _bindable_excursion(request, payload.excursion_id)
    statement = Statement.objects.create(
        short_description=payload.short_description,
        explanation=payload.explanation,
        excursion=excursion,
        created_by=get_member(request),
    )
    # Read the row back so every field carries its database-native type before
    # the computed money properties run during serialization.
    return _statement_response(statement)


@router.get("/statements/{statement_id}", response=StatementOut)
def retrieve_statement(request, statement_id: int):
    """Full statement detail with computed figures, authorized per object."""
    statement = get_authorized(
        request, Statement, statement_id, "finance.view_obj_statement", queryset=_statement_detail()
    )
    # Every figure of the detail is read off the rules' result: resolve it once.
    return statement.pin_rule_result()


@router.get("/statements/{statement_id}/overview", response=FinanceOverviewOut)
def statement_finance_overview(request, statement_id: int):
    """The excursion finance overview (``FreizeitAdmin.finance_overview``).

    An estimate of the excursion's expenses vs. the association's contributions,
    mirroring ``admin/freizeit_finance_overview.html``. Requires the statement to
    be tied to an excursion (there is nothing to estimate otherwise).
    """
    statement = get_authorized(
        request, Statement, statement_id, "finance.view_obj_statement", queryset=_statement_detail()
    )
    excursion = statement.excursion
    if excursion is None:
        raise Http404(_("This statement is not tied to an excursion."))
    # Some 15 figures below read the rules' result; resolve it once.
    statement.pin_rule_result()

    def recipient(member):
        return {"name": member.name, "iban_valid": member.iban_valid} if member else None

    return {
        "statement_id": statement.pk,
        "excursion_name": excursion.name,
        "submitted": statement.submitted,
        "bills": [
            {
                "short_description": bill.short_description,
                "explanation": bill.explanation,
                "amount": bill.amount,
                "paid_by_name": bill.paid_by.name if bill.paid_by else None,
                "paid_by_iban_valid": bool(bill.paid_by and bill.paid_by.iban_valid),
            }
            for bill in statement.bill_set.all()
        ],
        "total_bills_theoretic": statement.total_bills_theoretic,
        "staff_count": statement.real_staff_count,
        "nights": excursion.night_count,
        "price_per_night": statement.real_night_cost,
        "nights_per_yl": statement.nights_per_yl,
        "duration": excursion.duration,
        "allowance_per_day": statement._get_setting("ALLOWANCE_PER_DAY"),
        "allowance_per_yl": statement.allowance_per_yl,
        "kilometers_traveled": excursion.kilometers_traveled,
        "means_of_transport": excursion.get_tour_approach(),
        "euro_per_km": statement.euro_per_km,
        "transportation_per_yl": statement.transportation_per_yl,
        "allowances_paid": statement.allowances_paid,
        "real_staff_count": statement.real_staff_count,
        "allowance_to": [recipient(m) for m in statement.allowance_to],
        "allowance_to_valid": statement.allowance_to_valid,
        "subsidy_to": recipient(statement.subsidy_to),
        "total_subsidies": statement.total_subsidies,
        "total_org_fee": statement.total_org_fee,
        "total_org_fee_theoretical": statement.total_org_fee_theoretical,
        "org_fee": statement._get_setting("EXCURSION_ORG_FEE"),
        "old_participant_count": excursion.old_participant_count,
        "ljp_to": recipient(statement.ljp_to),
        "ljp_contributions": excursion.payable_ljp_contributions,
        "total_seminar_days": excursion.total_seminar_days,
        "ljp_participant_count": excursion.ljp_participant_count,
        "theoretic_ljp_participant_count": excursion.theoretic_ljp_participant_count,
        "seminar_days": [
            {
                "day": str(day["day"]),
                "total_duration": day["total_duration"],
                "sum_days": day["sum_days"],
            }
            for day in excursion.seminar_time_per_day
        ],
        "total_relative_costs": excursion.total_relative_costs,
    }


@router.patch("/statements/{statement_id}", response=StatementOut)
def update_statement(request, statement_id: int, payload: StatementUpdate):
    """Update the editable subset of a draft statement, authorized per object."""
    statement = get_authorized(request, Statement, statement_id, "finance.change_obj_statement")
    # Match the admin, which freezes all fields once a statement is submitted
    # (StatementAdmin.get_readonly_fields / has_change_permission).
    if statement.submitted:
        raise ValidationError(_("Submitted statements can no longer be edited."))
    data = payload.dict(exclude_unset=True)
    excursion_id = data.pop("excursion_id", _UNSET)
    # The answers, by declaration key. There is no second language any more:
    # `allowance_to_ids`, `subsidy_to_id`, `ljp_to_id` and `night_cost` were
    # four fields here because they were four columns there, and a section
    # whose rules ask a fifth question had no way to be asked it.
    answers = data.pop("inputs", _UNSET)
    # The excursion is applied to the in-memory instance FIRST, because the
    # declarations are derived from it: who may be named is who leads *this*
    # trip. Validating before the swap would check an answer against the
    # outgoing excursion and accept a youth leader who doesn't lead the
    # incoming one.
    excursion_changed = False
    if excursion_id is not _UNSET:
        excursion_changed = (excursion_id or None) != statement.excursion_id
        if excursion_changed:
            _guard_excursion_release(request, statement)
            statement.excursion = (
                _bindable_excursion(request, excursion_id, statement) if excursion_id else None
            )
    # Validate everything BEFORE writing anything, and wrap the writes in a
    # transaction, so a rejected answer never leaves a partial update behind
    # (mirrors the admin form validating in ``clean``).
    cleaned = clean_inputs(statement, answers) if answers is not _UNSET and answers else {}
    kept = statement.answers
    if excursion_changed:
        # An answer naming somebody belonged to the previous trip and is not
        # admissible against this one, so it goes unless this request restated
        # it. Which answers those are is the declarations' business, not a list
        # of three keys the API happens to know.
        kept = {key: value for key, value in kept.items() if key not in party_keys(statement)}
    with transaction.atomic():
        set_scalar_fields(statement, data, list(data.keys()))
        statement.inputs = dict(kept, **stored_inputs(cleaned))
        statement.save()
    return _statement_response(statement)


@router.delete("/statements/{statement_id}", response={204: None})
def delete_statement(request, statement_id: int):
    """Delete a draft statement (the rules guard forbids submitted ones)."""
    statement = get_authorized(request, Statement, statement_id, "finance.delete_obj_statement")
    statement.delete()
    return 204, None


# --- statement actions ----------------------------------------------------


@router.post("/statements/{statement_id}/submit", response=StatementOut)
def submit_statement(request, statement_id: int):
    """Submit a draft statement to the finance department."""
    statement = get_authorized(request, Statement, statement_id, "finance.change_obj_statement")
    if statement.submitted:
        raise ValidationError(_("Statement is already submitted."))
    # Reproduce the excursion finance-overview submit guards (FreizeitAdmin.
    # finance_overview): valid allowance recipients, and a proof for every bill
    # when LJP contributions are claimed.
    if statement.excursion is not None:
        if not statement.allowance_to_valid:
            raise ValidationError(
                _(
                    "The configured recipients of the allowance don't match the "
                    "regulations. Please correct this and try again."
                )
            )
        if statement.ljp_to and len(statement.bills_without_proof) > 0:
            raise ValidationError(
                _(
                    "The excursion is configured to claim LJP contributions. In that "
                    "case, a proof must be uploaded for every bill."
                )
            )
    statement.submit(get_member(request))
    return _statement_response(statement)


@router.post("/statements/{statement_id}/generate-transactions", response=StatementOut)
def generate_transactions(request, statement_id: int):
    """Generate the payout transactions for a submitted statement."""
    statement = get_object_or_404(Statement, pk=statement_id)
    authorize(request, "finance.process_statementsubmitted")
    if not statement.submitted or statement.confirmed:
        raise ValidationError(_("Only submitted, unconfirmed statements can be processed."))
    if statement.transaction_set.count() > 0:
        raise ValidationError(_("Statement already has transactions."))
    if not statement.generate_transactions():
        raise ValidationError(
            _("Could not generate transactions. Ensure every covered bill has a payer.")
        )
    return _statement_response(statement)


@router.post("/statements/{statement_id}/reduce-transactions", response=StatementOut)
def reduce_transactions(request, statement_id: int):
    """Bundle transactions to the same member/ledger to reduce bank transfers."""
    statement = get_object_or_404(Statement, pk=statement_id)
    authorize(request, "finance.process_statementsubmitted")
    if not statement.submitted or statement.confirmed:
        raise ValidationError(_("Only submitted, unconfirmed statements can be processed."))
    statement.reduce_transactions()
    return _statement_response(statement)


@router.post("/statements/{statement_id}/confirm", response=StatementConfirmOut)
def confirm_statement(request, statement_id: int, send: bool = False):
    """Confirm (pay out) a submitted statement, optionally mailing the summary."""
    statement = get_object_or_404(Statement, pk=statement_id)
    authorize(request, "finance.process_statementsubmitted")
    # The rules are asked before the account is: "nobody may sign this step"
    # is the answer that tells an administrator without a member record what
    # to do, and it holds whoever asks. Only then does signing need a member.
    refusal = statement.confirm_refusal()
    if refusal is not None:
        raise ValidationError(refusal)
    member = get_member(request)
    if not statement.confirm(member, user=request.user):
        # The signature is in and the rules ask for more, as with ``/approve``:
        # a 200 with ``confirmed`` still false, and nothing is mailed yet.
        out = StatementConfirmOut.from_orm(_statement_response(statement))
        out.message = _(
            "Your signature on %(name)s is recorded. It is paid out once "
            "the remaining signatures are in."
        ) % {"name": str(statement)}
        return out
    if send:
        statement.send_summary(cc=[member.email])
    return _statement_response(statement)


@router.post("/statements/{statement_id}/reject", response=StatementOut)
def reject_statement(request, statement_id: int):
    """Reject a submitted statement, returning it to the draft state."""
    statement = get_object_or_404(Statement, pk=statement_id)
    authorize(request, "finance.process_statementsubmitted")
    # A confirmed statement must go back through unconfirm (which requires the
    # stronger may_manage_confirmed_statements gate); reject only reverts drafts
    # that are still in the submitted stage.
    if not statement.submitted or statement.confirmed:
        raise ValidationError(_("Only submitted, unconfirmed statements can be rejected."))
    statement.status = Statement.UNSUBMITTED
    statement.save()
    return _statement_response(statement)


@router.post("/statements/{statement_id}/unconfirm", response=StatementOut)
def unconfirm_statement(request, statement_id: int):
    """Revert a confirmed statement back to the submitted state."""
    statement = get_object_or_404(Statement, pk=statement_id)
    authorize(request, "finance.may_manage_confirmed_statements")
    if not statement.confirmed:
        raise ValidationError(_("Statement is not confirmed."))
    statement.status = Statement.SUBMITTED
    statement.confirmed_date = None
    statement.confirmed_by = None
    statement.save()
    return _statement_response(statement)


# --- bills ----------------------------------------------------------------


@router.get("/bills", response=list[BillBrief])
def list_bills(request):
    """Bills belonging to statements the user may list.

    A statement may be listed without being viewable; its bills' receipts are
    then served to the caller as ``404``, so ``proof_url`` is left out.
    """
    user = request.user
    statements = scope_queryset(user, Statement.objects.all(), model=Statement)
    rows = list(bills().filter(statement__in=statements).order_by("-id"))
    # Only ``list_global`` lists statements ``view_obj`` does not grant: the
    # scoped list is the caller's own and their excursions' statements, which
    # it does. ``jdav_web.views.OWNED_MEDIA`` asks the same before serving.
    if user.has_perm("finance.list_global_statement") and not user.has_perm(
        "finance.view_global_statement"
    ):
        viewable = {}
        for bill in rows:
            if bill.statement_id not in viewable:
                viewable[bill.statement_id] = user.has_perm(
                    "finance.view_obj_statement", bill.statement
                )
            bill.hide_proof = not viewable[bill.statement_id]
    return rows


@router.post("/bills", response=BillOut)
def create_bill(
    request,
    payload: BillCreate = Form(...),
    proof: UploadedFile | None = File(None),
):
    """Create a bill on a statement the user may change."""
    statement = get_object_or_404(Statement, pk=payload.statement_id)
    authorize(request, "finance.change_obj_statement", statement)
    _guard_statement_draft(statement)
    _guard_costs_covered(request, payload.costs_covered)
    if proof is not None:
        validate_proof(proof)
    paid_by = None
    if payload.paid_by_id is not None:
        paid_by = get_object_or_404(Member, pk=payload.paid_by_id)
    bill = Bill(
        statement=statement,
        short_description=payload.short_description,
        explanation=payload.explanation,
        amount=payload.amount,
        paid_by=paid_by,
        costs_covered=payload.costs_covered,
    )
    if proof is not None:
        bill.proof = proof
    bill.save()
    return bill


@router.get("/bills/{bill_id}", response=BillOut)
def retrieve_bill(request, bill_id: int):
    """Bill detail, authorized through its parent statement."""
    bill = get_object_or_404(Bill, pk=bill_id)
    authorize(request, "finance.view_obj_statement", bill.statement)
    return bill


@router.patch("/bills/{bill_id}", response=BillOut)
def update_bill(request, bill_id: int, payload: BillUpdate):
    """Update a bill's scalar fields (proof is uploaded via the proof endpoint).

    File uploads are handled by the dedicated ``/bills/{id}/proof`` POST endpoint;
    Django only populates ``request.FILES`` for POST, so a JSON PATCH is used for
    the remaining fields.
    """
    bill = get_object_or_404(Bill, pk=bill_id)
    _authorize_bill_change(request, bill)
    data = payload.dict(exclude_unset=True)
    if "paid_by_id" in data:
        data["paid_by"] = data.pop("paid_by_id")
    data = _normalized_bill_data(data)
    _guard_bill_fields(request, bill, data)
    if "paid_by" in data:
        paid_by_id = data.pop("paid_by")
        bill.paid_by = get_object_or_404(Member, pk=paid_by_id) if paid_by_id is not None else None
    set_scalar_fields(bill, data, list(data.keys()))
    bill.save()
    return bill


@router.post("/bills/{bill_id}/proof", response=BillOut)
def upload_bill_proof(request, bill_id: int, proof: UploadedFile = File(...)):
    """Attach/replace a bill's proof file on a statement the user may change."""
    bill = get_object_or_404(Bill, pk=bill_id)
    authorize(request, "finance.change_obj_statement", bill.statement)
    _guard_statement_draft(bill.statement)
    validate_proof(proof)
    bill.proof = proof
    bill.save()
    return bill


@router.delete("/bills/{bill_id}", response={204: None})
def delete_bill(request, bill_id: int):
    """Delete a bill on a statement the user may change."""
    bill = get_object_or_404(Bill, pk=bill_id)
    authorize(request, "finance.delete_obj_statement", bill.statement)
    bill.delete()
    return 204, None


# --- transactions --------------------------------------------------------


@router.get("/transactions", response=list[TransactionBrief])
def list_transactions(request):
    """List transactions (read-only; standard ``view_transaction`` perm)."""
    authorize(request, "finance.view_transaction")
    return transactions().order_by("-id")


@router.get("/transactions/{transaction_id}", response=TransactionOut)
def retrieve_transaction(request, transaction_id: int):
    """Transaction detail including its EPC-QR (``code``) payload."""
    authorize(request, "finance.view_transaction")
    return get_object_or_404(transactions(), pk=transaction_id)


class TransactionInlineUpdate(Schema):
    """Editable fields of the submitted-statement transaction inline.

    Mirrors ``TransactionOnSubmittedStatementInline.fields`` (amount, member,
    reference, ledger). All optional for PATCH; ``member``/``ledger`` set by id.
    """

    amount: float | None = None
    reference: str | None = None
    member_id: int | None = None
    ledger_id: int | None = None


@router.patch("/transactions/{transaction_id}", response=TransactionOut)
def update_transaction(request, transaction_id: int, payload: TransactionInlineUpdate):
    """Edit a transaction's inline fields (amount/member/reference/ledger).

    Reproduces ``TransactionOnSubmittedStatementInline`` (only reachable from a
    submitted statement): gated on ``finance.process_statementsubmitted`` and
    only while the parent statement is submitted-and-not-confirmed. Declared on
    this router (not the inlines router) so it shares the ``/transactions/{id}``
    path with the GET — a second router on the same path would 405.
    """
    authorize(request, "finance.process_statementsubmitted")
    transaction = get_object_or_404(Transaction, pk=transaction_id)
    statement = transaction.statement
    if not statement.submitted or statement.confirmed:
        raise ValidationError(
            _("Transactions can only be edited on submitted, unconfirmed statements.")
        )
    data = payload.dict(exclude_unset=True)
    changed = []
    if "amount" in data:
        transaction.amount = data["amount"]
        changed.append("amount")
    if "reference" in data:
        transaction.reference = data["reference"]
        changed.append("reference")
    if "member_id" in data:
        transaction.member = get_object_or_404(Member, pk=data["member_id"])
        changed.append("member")
    if "ledger_id" in data:
        ledger_id = data["ledger_id"]
        transaction.ledger = (
            get_object_or_404(Ledger, pk=ledger_id) if ledger_id is not None else None
        )
        changed.append("ledger")
    partial_clean(transaction, changed)
    transaction.save()
    return transaction


@router.delete("/transactions/{transaction_id}", response={204: None})
def delete_transaction(request, transaction_id: int):
    """Delete one transaction of a submitted, unconfirmed statement.

    The inline's delete checkbox; gated like it (see
    ``finance.api.inlines.authorize_transaction_inline``).
    """
    transaction = get_object_or_404(Transaction, pk=transaction_id)
    authorize_transaction_inline(request, transaction.statement, "finance.delete_transaction")
    transaction.delete()
    return 204, None


# --- the form, the preflight and the signatures ---------------------------


@router.get("/statements/{statement_id}/form", response=StatementFormOut)
def statement_form(request, statement_id: int):
    """The questions the section's rules ask about this statement.

    Derived from the rules rather than written beside them, so a section that
    reimburses something else gets a different form without a release. The
    answers go back through ``PATCH /statements/{id}`` as ``inputs``, and each
    one is validated against the declaration it belongs to.

    ``answers`` is what the statement carries today, restricted to the keys
    this form asks for — so one request is a whole form, questions and answers
    together, and an answer the rules have since stopped asking for is not
    handed back to be re-submitted.
    """
    statement = get_authorized(request, Statement, statement_id, "finance.view_obj_statement")
    declarations = rendered_inputs(statement)
    carried = statement.answers
    return {
        "statement_id": statement.pk,
        "inputs": declarations,
        "answers": {
            declaration["key"]: carried.get(declaration["key"]) for declaration in declarations
        },
    }


@router.get("/statements/{statement_id}/preflight", response=PreflightOut)
def statement_preflight(request, statement_id: int):
    """What stands between this statement and being handed in.

    The ruleset's own checks, plus anything its ``transfers`` reported — the
    two lists ``submit`` refuses on — so a client can show them before somebody
    presses the button rather than after.
    """
    statement = get_authorized(request, Statement, statement_id, "finance.view_obj_statement")
    result = statement.rule_result
    checks = [{"ok": check.ok, "message": str(check.message)} for check in result.checks]
    failing = [check for check in checks if not check["ok"]]
    return {
        "statement_id": statement.pk,
        "ok": not failing and not result.errors,
        "checks": checks,
        "failing": failing,
        "errors": [str(error) for error in result.errors],
    }


@router.get("/statements/{statement_id}/approval", response=StatementApprovalOut)
def statement_approval(request, statement_id: int):
    """Who has to sign this statement off, and who has."""
    statement = get_authorized(request, Statement, statement_id, "finance.view_obj_statement")
    return approval_payload(statement, get_member(request))


@router.post("/statements/{statement_id}/approve", response=StatementApprovalOut)
def approve_statement(request, statement_id: int, payload: ApprovalCreate):
    """Sign a submitted statement off; pay it out once the last signature is in.

    The capability is the global permission, as it always was; whether this
    person still has anything to sign is the section's rules' business, and the
    object permission asks them both.
    """
    statement = get_object_or_404(Statement, pk=statement_id)
    authorize(request, "finance.approve_obj_statement", statement)
    member = get_member(request)
    # The account goes on the row beside the member: a signature from an
    # administrator with no member record is one signature from one person.
    statement.approve(member, note=payload.note, user=request.user)
    statement.refresh_from_db()
    return approval_payload(statement, member)


@router.post("/statements/{statement_id}/override-approval", response=StatementApprovalOut)
def override_statement_approval(request, statement_id: int, payload: ApprovalOverride):
    """Sign a constraint off without its quorum, with who and why recorded."""
    # Every refusal answers 422, so that a 200 means the override is on the
    # record whether or not it was the last signature the payout needed. They
    # used to be restated here, one `raise` per refusal beside the model's own
    # `return False`, and the two lists drifted the first time one was added:
    # a step the rules are not asking for was refused by the model and
    # answered 200 here, with `overridden: false` in a body that also said
    # `approved: true`, which reads as success. `override_refusal` is the one
    # list, and it says which refusal it was.
    #
    # The docstring stays one line on purpose: it is the operation's
    # `description` in `frontend/openapi.json` and in the generated
    # `schema.d.ts`, both pinned byte for byte, and none of the above is
    # something a client reads.
    statement = get_object_or_404(Statement, pk=statement_id)
    authorize(request, "finance.process_statementsubmitted")
    if not payload.reason.strip():
        raise ValidationError(_("An override has to say why."))
    member = get_member(request)
    refusal = statement.override_refusal(payload.name, member)
    if refusal is not None:
        raise ValidationError(refusal)
    statement.override_approval(payload.name, member, payload.reason)
    statement.refresh_from_db()
    return approval_payload(statement, member)
