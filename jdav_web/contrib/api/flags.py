"""Per-object permission flags and capabilities for API responses.

A detail (and some list) response carries a ``permissions`` object that says
which actions the caller may take on it, so the client offers exactly those.
Each flag is answered by running the guard the corresponding endpoint runs
before it touches anything -- the same function, not a restatement of it --
so the flag and the endpoint cannot drift apart: a guard that raises
``PermissionDenied`` (403), ``Http404`` or a ``ValidationError`` for the
object's stage (422) makes the flag false.

What a flag does not cover is the request body: a field the caller may not set
(``group_ids`` without ``members.may_change_member_group``) or data the action
needs and the object lacks (an echo request without a birth date) is still
answered by the endpoint itself.

``contrib.tests_permission_flags`` checks every flag against its endpoint.
"""

from django.core.exceptions import PermissionDenied
from django.core.exceptions import ValidationError
from django.http import Http404
from ninja import Schema

REFUSALS = (PermissionDenied, ValidationError, Http404)


def allowed(guard, *args, **kwargs):
    """Whether ``guard(*args, **kwargs)`` lets the request through."""
    try:
        guard(*args, **kwargs)
    except REFUSALS:
        return False
    return True


def request_of(context):
    """The request a resolver's ``context`` carries, or ``None``."""
    return (context or {}).get("request")


def flags(context, compute, obj, schema):
    """``compute(request, obj)`` as a ``schema``, or every flag false without a request."""
    request = request_of(context)
    if request is None:
        return schema()
    return compute(request, obj)


def history_flag(request, model, obj):
    """``view_history``: what ``GET /api/audit/history/{model}/{id}`` lets through."""
    from audit.permissions import may_view_history

    return may_view_history(request, model, obj)


class ObjectPermissions(Schema):
    """Whether the caller may change or delete the object."""

    change: bool = False
    delete: bool = False
