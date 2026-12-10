"""Recording reads through the API: who saw which object, and which downloads.

Every successful ``GET`` of the API is recorded once, after its answer is
built (``Operation._result_to_response`` is wrapped):

- a route answering one object (a model instance) records a ``read`` of it;
- a route answering a list records a ``list`` with the ids it returned, read
  off the rows the answer was built from (no query, no work per row beyond
  taking its id); more than ``[audit] max_list_ids`` of them record the count
  instead. A list's filters are recorded by their names only
  (``{"filters": ["group", "search"]}``), never what was searched for, and
  only the query parameters the route declares (:func:`filter_names`): a
  client's other query keys are not kept. Rows that name a member (a participant, an
  attendee, a youth leader: a ``member`` or ``member_id``) record the member
  ids, as the members are whom the list was about;
- anything else (a figure, a summary) records a ``read`` of the route.

A route answering a file (a document, PDF or Excel export, whatever its HTTP
method: most documents are made by a ``POST``) records the event
``export.downloaded`` with the kind of document (``{"document": "<route name>"}``,
the name of the route's function), never the file name: that can hold a
member's name.

A refused request (403) for a route about one object records the security
event ``access.denied`` (see :func:`denied`); a 404 records nothing, as it
says nothing about anybody's data and would mostly record typos and crawlers.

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
from .capture import label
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
    """The model instance, or the list of rows, an answer was built from, or ``None``."""
    if isinstance(result, QuerySet):
        # The rows the answer was serialised from: loaded already, no query.
        return result._result_cache
    if isinstance(result, Model):
        return result
    if isinstance(result, list) and result:
        return result
    return None


def _member_id(row):
    """The id of the member ``row`` names (``member_id``, or a ``member`` with an id), or ``None``."""
    if isinstance(row, dict):
        found, member = row.get("member_id"), row.get("member")
    else:
        found, member = getattr(row, "member_id", None), getattr(row, "member", None)
    if found is None and member is not None:
        found = member.get("id") if isinstance(member, dict) else getattr(member, "id", None)
    return found if isinstance(found, (int, str)) else None


def _subjects(rows):
    """``(model, ids, via)`` for a list's rows: whom it was about.

    Rows naming a member are about the member (``via`` the row's model); model
    rows otherwise about themselves; other rows (dicts, schemas) about nobody
    known, ``(None, [], None)``.
    """
    if not rows:
        return None, [], None
    members = [_member_id(row) for row in rows]
    first = rows[0]
    via = first._meta.label_lower if isinstance(first, Model) else None
    if all(member is not None for member in members):
        return "members.member", members, via
    if all(isinstance(row, Model) for row in rows):
        return label(type(first)), [row.pk for row in rows], None
    return None, [], None


def _from_path(entry, request):
    params = getattr(request.resolver_match, "kwargs", {}) or {}
    for name, value in params.items():
        model = PARAM_MODELS.get(name)
        if model:
            entry.model, entry.object_id = model, str(value)[:64]
            return


def document(request):
    """The kind of document a route answers: the name of its function
    (``registration_form``), the same for every member and every file."""
    match = getattr(request, "resolver_match", None)
    return (getattr(match, "url_name", None) or getattr(match, "route", None) or "")[:100]


def is_file(response):
    """Whether ``response`` is a file: an attachment, or a document shown inline."""
    disposition = response.get("Content-Disposition", "").lower()
    return disposition.startswith(("attachment", "inline"))


#: At most this many filter names are kept per list, each cut to this length.
MAX_FILTERS = 20
MAX_FILTER_LENGTH = 50


def filter_names(operation):
    """The query parameters ``operation`` (a django-ninja route) declares."""
    names = getattr(operation, "_audit_filter_names", None)
    if names is None:
        names = frozenset(
            name
            for model in operation.signature.models
            if model.__ninja_param_source__ == "query"
            for name in model.__ninja_flatten_map__
        )
        operation._audit_filter_names = names
    return names


def record(request, result, response, filters=frozenset()):
    """Record the read ``request`` answered with ``response``, built from ``result``.

    A ``GET`` that succeeded, or a file answered to any method. ``filters``
    are the query parameters the route declares (:func:`filter_names`).
    """
    if response.status_code >= 400:
        return
    if request.path.startswith(public_cache.PREFIX):
        # The public website's pages, the same for everyone: nobody's data.
        return
    if is_file(response):
        entry = AuditEntry(kind=AuditEntry.EVENT, action="export.downloaded")
        entry.data = {"document": document(request)}
        _from_path(entry, request)
        context.add(entry)
        return
    if request.method != "GET" or isinstance(result, HttpResponseBase):
        return
    rows = _rows(result)
    if isinstance(rows, Model):
        context.add(_entry("read", rows, kind=AuditEntry.READ))
        return
    entry = AuditEntry(kind=AuditEntry.READ, action="read" if rows is None else "list")
    _from_path(entry, request)
    if rows is not None:
        model, ids, via = _subjects(rows)
        entry.model = model or entry.model
        if len(ids) > settings.AUDIT_MAX_LIST_IDS:
            entry.data = {"count": len(ids)}
        elif ids:
            entry.data = {"ids": ids}
        else:
            entry.data = {"count": len(rows)}
        if via:
            entry.data["via"] = via
    # Which filters, not their values: a search can be a name. Only the ones
    # the route declares: any other key is the client's, and could be anything.
    used = sorted(name[:MAX_FILTER_LENGTH] for name in request.GET if name in filters)
    if used:
        entry.data["filters"] = used[:MAX_FILTERS]
    context.add(entry)


def denied(request, response):
    """Record a request refused (403) for a route about one object as ``access.denied``."""
    if response.status_code != 403:
        return
    entry = AuditEntry(kind=AuditEntry.EVENT, action="access.denied")
    _from_path(entry, request)
    if entry.object_id:
        context.add(entry)


def media(request, path, owners):
    """Record that a protected file of ``owners`` (model instances) was served.

    The owner names it, by model and id; the file's path is not kept, as it can
    hold a member's name (and is left out of the entry's endpoint too).
    """
    entry = AuditEntry(kind=AuditEntry.READ, action="media")
    if owners:
        owner = owners[0]
        entry.model, entry.object_id = label(type(owner)), str(owner.pk)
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
        record(request, _body(result), response, filter_names(self))
        return response

    return wrapper


def install():
    """Wrap django-ninja's answer to every route; once, from ``AuditConfig.ready``."""
    Operation._result_to_response = _wrap_result_to_response(Operation._result_to_response)
