"""Editable admin-inline REST routes for the finance app.

The ``TransactionAdmin`` site is fully read-only (add/change/delete all disabled)
— transactions are only ever edited through the
``TransactionOnSubmittedStatementInline`` that ``StatementAdmin`` shows on a
*submitted* statement (``get_inlines``). That inline exposes exactly
``amount``, ``member``, ``reference`` and ``ledger`` and is reachable only from
the ``StatementSubmitted`` change view, which is gated on the global
``finance.process_statementsubmitted`` permission and only offered while the
statement is submitted-and-not-confirmed (mirroring ``overview_view``'s
condition ``obj.submitted and not obj.confirmed``).

These routes reproduce that surface precisely:

* ``GET /statements/{id}/transactions`` lists a statement's transactions for the
  inline display, authorized through the parent statement's object-level view
  permission (the inline lives inside the statement change view).
* ``POST /statements/{id}/transactions`` adds a transaction and
  ``DELETE /statements/{id}/transactions`` / ``DELETE /transactions/{id}``
  delete them — the inline's add row and delete checkboxes. Saving the inline
  needs the statement change view, i.e. ``change_obj_statement`` (on a
  submitted statement only ``change_global_statement`` grants it, and
  ``StatementAdmin`` refuses changes to a confirmed one), plus Django's
  ``add_transaction``/``delete_transaction`` inline permission.
  Deleting the generated transactions is how the admin regenerates them.
* ``PATCH /transactions/{id}`` edits the four inline fields, gated on the same
  ``process_statementsubmitted`` global permission AND guarded so it only
  succeeds while the parent statement is submitted-and-not-confirmed —
  reproducing the admin inline's editability rather than the always-read-only
  standalone ``TransactionAdmin``. ``full_clean`` validates the changed fields
  (→ 422).

Mounted at ``/api/finance`` (same prefix as ``finance.api.router``); its GET/PATCH
paths do not collide with that router's operations.
"""

from contrib.api.perms import authorize
from contrib.api.perms import partial_clean
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404
from django.utils.translation import gettext_lazy as _
from finance.models import Ledger
from finance.models import Statement
from finance.models import Transaction
from members.models import Member
from ninja import Router
from ninja import Schema

from .schemas import TransactionOut
from .schemas import transactions

router = Router()


# --- transaction inline (list-by-statement) -------------------------------
# NOTE: the editable PATCH /transactions/{id} lives in finance/api/router.py
# (same router as GET /transactions/{id}); a second router on that same path
# returns 405 for the other method rather than falling through.


@router.get("/statements/{statement_id}/transactions", response=list[TransactionOut])
def list_statement_transactions(request, statement_id: int):
    """List a submitted statement's transactions for the inline display.

    Authorized through the parent statement's object-level view permission — the
    inline is rendered inside the statement change view, so visibility follows
    the statement, not the always-read-only standalone transaction perm.
    """
    statement = get_object_or_404(Statement, pk=statement_id)
    authorize(request, "finance.view_obj_statement", statement)
    return transactions().filter(statement=statement).order_by("id")


def authorize_transaction_inline(request, statement, perm):
    """Reproduce what saving ``TransactionOnSubmittedStatementInline`` needs.

    ``perm`` is the inline's Django permission (``finance.add_transaction`` or
    ``finance.delete_transaction``). The inline is saved through the statement
    change view, so the statement's ``change_obj`` is needed too; the inline is
    only shown on a submitted statement and a confirmed one cannot be changed.
    """
    authorize(request, perm)
    authorize(request, "finance.change_obj_statement", statement)
    if not statement.submitted or statement.confirmed:
        raise ValidationError(
            _("Transactions can only be edited on submitted, unconfirmed statements.")
        )


class TransactionCreate(Schema):
    """The inline's add row: amount, member, reference and ledger, all required."""

    amount: float
    reference: str
    member_id: int
    ledger_id: int


@router.post("/statements/{statement_id}/transactions", response=TransactionOut)
def create_statement_transaction(request, statement_id: int, payload: TransactionCreate):
    """Add a transaction to a submitted, unconfirmed statement."""
    statement = get_object_or_404(Statement, pk=statement_id)
    authorize_transaction_inline(request, statement, "finance.add_transaction")
    new = Transaction(
        statement=statement,
        amount=payload.amount,
        reference=payload.reference,
        member=get_object_or_404(Member, pk=payload.member_id),
        ledger=get_object_or_404(Ledger, pk=payload.ledger_id),
    )
    # Like the inline's form: only its fields are validated (``confirmed_date``
    # is blank=False but filled in on confirmation only).
    partial_clean(new, ["amount", "reference", "member", "ledger", "statement"])
    new.save()
    return transactions().get(pk=new.pk)


@router.delete("/statements/{statement_id}/transactions", response={204: None})
def delete_statement_transactions(request, statement_id: int):
    """Delete all transactions of a submitted, unconfirmed statement.

    Ticking every delete box of the inline: afterwards the transactions can be
    generated again.
    """
    statement = get_object_or_404(Statement, pk=statement_id)
    authorize_transaction_inline(request, statement, "finance.delete_transaction")
    statement.transaction_set.all().delete()
    return 204, None
