"""The audit trail, read-only: the *Protokoll* for auditors, and the *Verlauf*
(history) of one object for those who may see it (``audit.permissions``).

There is no route that changes or deletes an entry.
"""

import datetime

from contrib.api.field_permissions import hidden_fields
from contrib.api.perms import Forbidden
from django.apps import apps
from django.core.exceptions import FieldDoesNotExist
from django.http import Http404
from django.utils.translation import gettext_lazy as _
from ninja import Field
from ninja import Query
from ninja import Router
from ninja import Schema

from .events import EVENTS
from .models import AuditEntry
from .permissions import guard_view_audit
from .permissions import history_object
from .permissions import may_view_audit
from .permissions import may_view_history

router = Router()

#: The labels of the actions that are no domain event.
ACTIONS = {
    "create": _("Created"),
    "update": _("Changed"),
    "delete": _("Deleted"),
    "bulk_update": _("Changed in bulk"),
    "read": _("Read"),
    "list": _("Listed"),
    "media": _("File opened"),
}

NO_HISTORY = _("You may not see the history of this object.")


class AuditEntryOut(Schema):
    id: int
    timestamp: datetime.datetime
    kind: str
    action: str
    model: str
    object_id: str
    actor_id: int | None
    actor_label: str
    client: str
    ip: str | None
    user_agent: str
    request_id: str
    path: str
    data: dict
    #: The changed fields' names as the forms show them (``verbose_name``).
    field_labels: dict[str, str] = {}


class AuditPage(Schema):
    items: list[AuditEntryOut]
    #: Whether there are older entries.
    more: bool
    #: The ``before_id`` of the next page: the last entry this page looked at,
    #: which is older than the last one shown where entries were left out.
    next_before_id: int | None = None


class ActionOut(Schema):
    name: str
    label: str
    kind: str


#: The deepest offset: further back, page with ``before_id``.
MAX_OFFSET = 1000


class AuditFilters(Schema):
    model: str = ""
    object_id: str = ""
    actor: int | None = None
    action: str = ""
    kind: str = ""
    request_id: str = ""
    since: datetime.datetime | None = None
    until: datetime.datetime | None = None
    #: The next page: entries older than this one (keyset paging, any depth).
    before_id: int | None = None
    #: Paging by offset, for the first pages only: a deeper offset is
    #: refused (422), page with ``before_id`` instead.
    offset: int = Field(0, ge=0, le=MAX_OFFSET)
    limit: int = 50


def _labels(model, names):
    """``{name: verbose_name}`` of ``model``'s fields among ``names``."""
    try:
        meta = apps.get_model(model)._meta
    except (LookupError, ValueError):
        return {}
    labels = {}
    for name in names:
        try:
            labels[name] = str(meta.get_field(name).verbose_name)
        except FieldDoesNotExist:
            continue
    return labels


def _changed_fields(entry):
    """The field names an entry's details mention."""
    data = entry.data if isinstance(entry.data, dict) else {}
    names = list(data.get("fields") or [])
    relation = data.get("relations") or {}
    if isinstance(relation, dict) and relation.get("field"):
        names.append(relation["field"])
    if data.get("field"):
        names.append(data["field"])
    return [n for n in names if isinstance(n, str)]


#: The keys of an entry's details a viewer who is no auditor sees: which fields
#: changed, of which related rows, how many. Anything else (an event's own
#: details, a key added later) stays with the auditors.
HISTORY_KEYS = {
    "fields",
    "relations",
    "inlines",
    "rows",
    "proxy",
    "field",
    "added",
    "removed",
    "reason",
    "count",
}


def _hide_fields(entry, hidden):
    """Leave out the names of ``hidden`` fields; ``False`` if nothing is left to show."""
    data = entry.data if isinstance(entry.data, dict) else {}
    data = {key: value for key, value in data.items() if key in HISTORY_KEYS}
    entry.data = data
    if not hidden or not _changed_fields(entry):
        return True
    if "fields" in data:
        data["fields"] = [f for f in data["fields"] if f not in hidden]
        if not data["fields"]:
            return False
    relation = data.get("relations")
    if isinstance(relation, dict) and relation.get("field") in hidden:
        return False
    if data.get("field") in hidden:
        return False
    entry.data = data
    return True


def _page(queryset, filters, user=None):
    """A page of ``queryset``, newest first. With ``user``, for a viewer who is
    no auditor: without where it came from, and without fields they may not see."""
    limit = max(1, min(filters.limit, 200))
    if filters.before_id is not None:
        queryset = queryset.filter(id__lt=filters.before_id)
        offset = 0
    else:
        offset = filters.offset
    rows = list(queryset.order_by("-id")[offset : offset + limit + 1])
    items = rows[:limit]
    # Filtering below may leave a page short, or empty: the next page starts
    # after the last entry looked at, not after the last one shown.
    next_before_id = items[-1].id if len(rows) > limit else None
    if user is not None:
        hidden = {}
        shown = []
        for entry in items:
            # Not the auditors': where and how the change came in stays with them.
            entry.ip, entry.user_agent, entry.client = None, "", ""
            entry.path, entry.request_id = "", ""
            if entry.model not in hidden:
                hidden[entry.model] = hidden_fields(user, entry.model)
            if _hide_fields(entry, hidden[entry.model]):
                shown.append(entry)
        items = shown
    for entry in items:
        entry.field_labels = _labels(entry.model, _changed_fields(entry))
    return {"items": items, "more": len(rows) > limit, "next_before_id": next_before_id}


def _filtered(filters):
    queryset = AuditEntry.objects.all()
    for field in ("model", "object_id", "action", "kind", "request_id"):
        value = getattr(filters, field)
        if value:
            queryset = queryset.filter(**{field: value})
    if filters.actor is not None:
        queryset = queryset.filter(actor_id=filters.actor)
    if filters.since is not None:
        queryset = queryset.filter(timestamp__gte=filters.since)
    if filters.until is not None:
        queryset = queryset.filter(timestamp__lt=filters.until)
    return queryset


@router.get("/entries", response=AuditPage)
def list_entries(request, filters: Query[AuditFilters]):
    """The audit log, newest first, filtered (auditors only)."""
    guard_view_audit(request)
    return _page(_filtered(filters), filters)


@router.get("/history/{model}/{object_id}", response=AuditPage)
def object_history(request, model: str, object_id: str, filters: Query[AuditFilters]):
    """The changes and events of one object, newest first.

    Auditors see everything, reads included; whoever may see the history
    (``may_view_history``) sees its changes and events, without addresses,
    clients, paths and request ids, and without the names of fields the
    object's schema hides from them (``contrib.api.field_permissions``).
    """
    obj = history_object(model, object_id)
    if obj is None:
        raise Http404
    if not may_view_history(request, model, obj):
        raise Forbidden(NO_HISTORY)
    filters.model, filters.object_id = model, object_id
    queryset = _filtered(filters)
    if may_view_audit(request.user):
        return _page(queryset, filters)
    return _page(queryset.exclude(kind=AuditEntry.READ), filters, user=request.user)


@router.get("/actions", response=list[ActionOut])
def list_actions(request):
    """The names of the actions and events, with their labels, for filters and display."""
    plain = [
        {
            "name": name,
            "label": str(label),
            "kind": AuditEntry.READ if name in ("read", "list", "media") else AuditEntry.WRITE,
        }
        for name, label in ACTIONS.items()
    ]
    events = [
        {"name": e.name, "label": str(e.label), "kind": AuditEntry.EVENT} for e in EVENTS.values()
    ]
    return plain + events
