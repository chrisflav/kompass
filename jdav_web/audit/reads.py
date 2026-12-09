"""Recording reads through the API: who saw which object, and which downloads.

Every successful ``GET`` of the API is recorded once, after its answer is
built (``Operation._result_to_response`` is wrapped):

- a route answering one object (a model instance) records a ``read`` of it;
- a route answering a list records a ``list`` with the ids it returned, read
  off the rows the answer was built from (no query, no work per row beyond
  taking its id); more than ``[audit] max_list_ids`` of them record the count
  and the query string instead;
- a route answering a file (a document, PDF or Excel export) records the event
  ``export.downloaded`` with its file name;
- anything else (a figure, a summary) records a ``read`` of the route.

The public website's routes (``startpage.public_cache.PREFIX``) are left out: they
answer every visitor alike and hold nobody's data.

Where the answer holds no model instance, the object is taken from the path
(``/members/{member_id}`` reads member ``member_id``, see :data:`PARAM_MODELS`).
"""

import functools

from django.conf import settings
from django.db.models import Model
from django.db.models import QuerySet
from django.http import HttpResponseBase
from ninja.operation import Operation
from ninja.responses import Status
from startpage import public_cache

from . import context
from .capture import _entry
from .models import AuditEntry

#: Path parameters naming the object a route is about.
PARAM_MODELS = {
    "member_id": "members.member",
    "registration_id": "members.member",
    "waiter_id": "members.memberwaitinglist",
    "group_id": "members.group",
    "excursion_id": "members.freizeit",
    "freizeit_id": "members.freizeit",
    "training_id": "members.membertraining",
    "statement_id": "finance.statement",
    "bill_id": "finance.bill",
    "transaction_id": "finance.transaction",
    "message_id": "mailer.message",
    "user_id": "auth.user",
}


def _rows(result):
    """The model instance, or the list of them, an answer was built from, or ``None``."""
    if isinstance(result, QuerySet):
        # The rows the answer was serialised from: loaded already, no query.
        return result._result_cache
    if isinstance(result, Model):
        return result
    if isinstance(result, list) and result and all(isinstance(row, Model) for row in result):
        return result
    return None


def _from_path(entry, request):
    params = getattr(request.resolver_match, "kwargs", {}) or {}
    for name, value in params.items():
        model = PARAM_MODELS.get(name)
        if model:
            entry.model, entry.object_id = model, str(value)[:64]
            return


def _file_name(response):
    return response["Content-Disposition"].rpartition("filename=")[2].strip('"')[:200]


def record(request, result, response):
    """Record the successful ``GET`` ``request`` answered with ``response``, built from ``result``."""
    if request.method != "GET" or response.status_code >= 400:
        return
    if request.path.startswith(public_cache.PREFIX):
        # The public website's pages, the same for everyone: nobody's data.
        return
    if isinstance(result, HttpResponseBase):
        if response.has_header("Content-Disposition"):
            entry = AuditEntry(kind=AuditEntry.EVENT, action="export.downloaded")
            entry.data = {"file": _file_name(response)}
            _from_path(entry, request)
            context.add(entry)
        return
    rows = _rows(result)
    if isinstance(rows, Model):
        context.add(_entry("read", rows, kind=AuditEntry.READ))
        return
    if rows is None:
        entry = AuditEntry(kind=AuditEntry.READ, action="read")
        _from_path(entry, request)
    else:
        entry = AuditEntry(kind=AuditEntry.READ, action="list")
        if rows:
            entry.model = rows[0]._meta.label_lower
        if len(rows) <= settings.AUDIT_MAX_LIST_IDS:
            entry.data = {"ids": [row.pk for row in rows]}
        else:
            entry.data = {"count": len(rows)}
        _from_path(entry, request)
    if request.GET:
        entry.data["query"] = request.GET.urlencode()[:500]
    context.add(entry)


def media(request, path, owners):
    """Record that a protected file of ``owners`` (model instances) was served."""
    entry = AuditEntry(kind=AuditEntry.READ, action="media", data={"file": path[:200]})
    if owners:
        owner = owners[0]
        entry.model, entry.object_id = owner._meta.label_lower, str(owner.pk)
    context.add(entry)


def _body(result):
    """The body of a route's result, without the status code it may come with."""
    if isinstance(result, Status):
        return result.value
    if isinstance(result, tuple) and len(result) == 2:
        return result[1]
    return result


def _wrap_result_to_response(result_to_response):
    @functools.wraps(result_to_response)
    def wrapper(self, request, result, temporal_response):
        response = result_to_response(self, request, result, temporal_response)
        record(request, _body(result), response)
        return response

    return wrapper


def install():
    """Wrap django-ninja's answer to every route; once, from ``AuditConfig.ready``."""
    Operation._result_to_response = _wrap_result_to_response(Operation._result_to_response)
