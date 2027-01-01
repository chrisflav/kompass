"""The guards of the statement and bill endpoints, and the permission flags read off them.

Each ``guard_*`` raises what its endpoint answers before it changes anything
(403, or 422 for the statement's stage). The endpoint calls it, and the
``*_permissions`` functions ask it through :func:`contrib.api.flags.allowed`.
See :mod:`contrib.api.flags`.
"""

from access.policy import can
from access.policy import can_all
from contrib.api.flags import allowed
from contrib.api.flags import history_flag
from contrib.api.flags import ObjectPermissions
from contrib.api.perms import authorize
from contrib.api.perms import get_member
from contrib.api.perms import requires
from contrib.api.perms import requires_on
from django.core.exceptions import PermissionDenied
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _
from finance.models import Statement


class StatementPermissions(ObjectPermissions):
    """The actions on a statement.

    ``change``: edit the draft (and its trip). ``submit``: hand it in; the
    rules' checks (allowance recipients, proofs) are the preflight's business.
    ``add_bill``: add bills and upload proofs. ``process``: generate and
    bundle its transactions, and reject it. ``add_transactions``,
    ``delete_transactions`` and ``edit_transactions``: add a transaction, delete
    one or all of them, and edit one; these are the admin's transaction inline,
    with permissions of their own (see :func:`guard_transaction_inline`). ``confirm``: pay it out, or add a
    signature towards that; the approval endpoint says whose is still missing.
    ``unconfirm`` and ``summary``: the confirmed statement.
    """

    view: bool = False
    submit: bool = False
    add_bill: bool = False
    process: bool = False
    add_transactions: bool = False
    delete_transactions: bool = False
    edit_transactions: bool = False
    confirm: bool = False
    unconfirm: bool = False
    summary: bool = False
    view_history: bool = False


class StatementRowPermissions(ObjectPermissions):
    view: bool = False


class BillPermissions(ObjectPermissions):
    """``change``: edit the bill; once its statement is submitted only
    ``costs_covered`` and ``refunded``. ``upload_proof``: attach a proof."""

    upload_proof: bool = False


# --- statements -------------------------------------------------------------


guard_view_statement = requires_on("statements.view")

#: Same check, for a bill: visibility follows its parent statement.
guard_view_bill = requires_on("statements.view", "statement")


def guard_create_statement(request, excursion=None):
    """Who may create a statement and, with ``excursion``, file it for that trip.

    ``statements.create`` at its widest (``own`` and ``led_excursions``, what
    ``add_global_statement`` granted) says someone may create statements at
    all; which trips they may file one for is the leadership
    :func:`check_bindable_excursion` asks for.
    """
    authorize(request, "statements.create")
    if excursion is not None:
        check_bindable_excursion(request, excursion)
    get_member(request)


def check_bindable_excursion(request, excursion, statement=None):
    """Refuse tying a statement to ``excursion`` unless the caller may.

    The admin never lets a statement's ``excursion`` be picked: it is read-only
    on the statement, and an excursion's statement is created on the excursion
    itself, by its youth leaders (``StatementOnExcursionProxy.add_obj``). The
    same rule is checked here, so nobody attaches a draft to somebody else's
    trip and reads its finance overview through it. ``Statement.excursion`` is
    unique, so a trip that already has another statement is refused too.
    """
    if not can(request.user, "statements.move_excursion", excursion):
        raise ValidationError(
            {"excursion": _("You can only file statements for excursions you lead.")}
        )
    others = Statement.objects.filter(excursion=excursion)
    if statement is not None:
        others = others.exclude(pk=statement.pk)
    if others.exists():
        raise ValidationError({"excursion": _("This excursion already has a statement.")})


def guard_statement_draft(statement):
    """Refuse editing a submitted statement, its bills or proofs.

    The admin freezes all fields once a statement is submitted and adds bills
    only through the draft inline (``add_obj`` on ``BillOnStatementProxy``
    requires ``not_submitted``). ``change_obj_statement`` alone does not
    encode this: ``change_global_statement`` grants it in every stage.
    """
    if statement.submitted:
        raise ValidationError(_("Submitted statements can no longer be edited."))


def authorize_change(request, statement):
    """May the caller change ``statement`` in its stage at all.

    A draft with ``statements.edit`` on it (the creator, the excursion's
    leaders, or at scope ``all``); a submitted statement only with
    ``statements.edit_submitted``, whatever the scope of ``statements.edit``
    (decision D10). What the stage then allows is each guard's business.
    """
    if statement.submitted:
        authorize(request, "statements.edit_submitted")
    else:
        authorize(request, "statements.edit", statement)


def guard_change_statement(request, statement):
    authorize_change(request, statement)
    guard_statement_draft(statement)


def guard_delete_statement(request, statement):
    """Deleting a draft, for whoever holds ``statements.delete`` on it.

    A submitted statement is refused, and so is anyone without a member
    record: as before, when the rule said so, a superuser is exempt from both.
    """
    authorize(request, "statements.delete", statement)
    if request.user.is_superuser:
        return
    if statement.submitted or getattr(request.user, "member", None) is None:
        raise PermissionDenied("statements.delete")


def guard_submit_statement(request, statement):
    authorize_change(request, statement)
    if statement.submitted:
        raise ValidationError(_("Statement is already submitted."))


def guard_process_statement(request, statement, refusal=None):
    """Processing a submitted statement: generating and bundling its
    transactions, and rejecting it."""
    authorize(request, "statements.process")
    if not statement.submitted or statement.confirmed:
        raise ValidationError(
            refusal or _("Only submitted, unconfirmed statements can be processed.")
        )


TRANSACTIONS_STAGE = _("Transactions can only be edited on submitted, unconfirmed statements.")


def guard_transaction_inline(request, statement, perm):
    """Reproduce what saving ``TransactionOnSubmittedStatementInline`` needs.

    For adding (``perm`` is ``finance.add_transaction``), deleting
    (``finance.delete_transaction``) and editing (``finance.change_transaction``)
    transactions. The inline is saved through
    the statement change view, so the statement's ``change_obj`` is needed too
    -- on a submitted statement only ``change_global_statement`` grants it, so
    ``process_statementsubmitted`` alone is not enough. The inline is only
    shown on a submitted statement and a confirmed one cannot be changed.
    """
    authorize(request, perm)
    authorize_change(request, statement)
    if not statement.submitted or statement.confirmed:
        raise ValidationError(TRANSACTIONS_STAGE)


def guard_edit_transaction(request, statement):
    """Editing a transaction of ``statement`` (``PATCH /transactions/{id}``).

    The inline's fields are saved through the statement change view, like
    adding and deleting: ``change_transaction`` plus the statement's
    ``change_obj`` (see :func:`guard_transaction_inline`).
    ``process_statementsubmitted`` alone does not open that view.
    """
    guard_transaction_inline(request, statement, "transactions.edit")


def guard_confirm_statement(request, statement):
    """Confirming: the capability, and a confirm that can get anywhere.

    The rules are asked before the account is: "nobody may sign this step" is
    the answer that tells an administrator without a member record what to
    do, and it holds whoever asks. Only then does signing need a member.
    """
    authorize(request, "statements.process")
    refusal = statement.confirm_refusal()
    if refusal is not None:
        raise ValidationError(refusal)
    if statement.excludes_signer(get_member(request)):
        raise ValidationError(_("The section's rules exclude you from signing this statement."))


def guard_approve_statement(request, statement):
    """Signing ``statement`` off: ``statements.process``, and the section's
    rules still leaving the caller something to sign. A superuser signs
    whatever the rules say, as before."""
    authorize(request, "statements.process")
    if request.user.is_superuser:
        return
    member = getattr(request.user, "member", None)
    if member is None or not statement.may_be_approved_by(member):
        raise PermissionDenied("statements.process")


def confirm_refusal(request, statement):
    """Why ``request`` cannot confirm ``statement``, in words, or ``None``.

    The message the confirm endpoint would answer with, from
    :func:`guard_confirm_statement` itself: a stage, the rules' validity or an
    approval step nobody may sign, or the missing member record. It is only
    told to a caller who may view the statement and process submitted
    statements; for anybody else, and when the confirm would go ahead, it is
    ``None``. A missing permission is the ``confirm`` flag's business.
    """
    if not allowed(guard_view_statement, request, statement) or not can_all(
        request.user, "statements.process"
    ):
        return None
    try:
        guard_confirm_statement(request, statement)
    except ValidationError as e:
        return e.messages[0]
    except PermissionDenied as e:
        # Only get_member is left to refuse: a ``Forbidden`` written for the user.
        return str(e)
    return None


def guard_confirmed_statement(request, statement, refusal=None):
    """Reverting a confirmed statement, and its summary PDF."""
    authorize(request, "statements.manage_paid")
    if not statement.confirmed:
        raise ValidationError(refusal or _("Statement is not confirmed."))


def statement_permissions(request, statement):
    change = allowed(guard_change_statement, request, statement)
    confirmed = allowed(guard_confirmed_statement, request, statement)
    return {
        "view_history": history_flag(request, "finance.statement", statement),
        "view": allowed(guard_view_statement, request, statement),
        "change": change,
        "delete": allowed(guard_delete_statement, request, statement),
        "submit": allowed(guard_submit_statement, request, statement),
        # Adding a bill is changing the draft: the same two checks.
        "add_bill": change,
        "process": allowed(guard_process_statement, request, statement),
        "add_transactions": allowed(
            guard_transaction_inline, request, statement, "transactions.edit"
        ),
        "delete_transactions": allowed(
            guard_transaction_inline, request, statement, "transactions.edit"
        ),
        "edit_transactions": allowed(guard_edit_transaction, request, statement),
        "confirm": allowed(guard_confirm_statement, request, statement),
        "unconfirm": confirmed,
        "summary": confirmed,
    }


def statement_row_permissions(request, statement):
    return {
        "view": allowed(guard_view_statement, request, statement),
        "change": allowed(guard_change_statement, request, statement),
        "delete": allowed(guard_delete_statement, request, statement),
    }


guard_view_transactions = requires("transactions.view")


# --- bills ------------------------------------------------------------------


def guard_change_bill(request, bill):
    """Authorize editing ``bill`` the way the admin's bill inline did.

    The admin required both the statement's change rule (the parent form) and
    ``BillOnStatementProxy.change_obj`` (the inline). On a draft the first one
    already covers whoever files the statement. Once it is submitted the
    statement rule leaves only ``change_global_statement``, and the inline adds
    ``process_statementsubmitted``: the finance officer reviewing it, who is
    the one person ``costs_covered`` and ``refunded`` are for. The inline's
    third condition, ``creator | leader | change_global_billonstatementproxy``,
    is not repeated: the default Finance group (``members/migrations/0045``)
    holds none of them, so in the admin it could not mark a bill covered at
    all. A confirmed statement is not editable at all
    (``StatementAdmin.has_change_permission``).
    """
    statement = bill.statement
    authorize_change(request, statement)
    if statement.submitted:
        authorize(request, "statements.process")
    if statement.confirmed:
        raise ValidationError(_("Bills of a confirmed statement can no longer be edited."))


def guard_upload_proof(request, bill):
    authorize_change(request, bill.statement)
    guard_statement_draft(bill.statement)


def guard_delete_bill(request, bill):
    guard_delete_statement(request, bill.statement)


def bill_permissions(request, bill):
    return {
        "change": allowed(guard_change_bill, request, bill),
        "delete": allowed(guard_delete_bill, request, bill),
        "upload_proof": allowed(guard_upload_proof, request, bill),
    }
