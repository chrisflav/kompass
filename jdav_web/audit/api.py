"""The audit trail, read-only: the *Protokoll* for auditors, and the *Verlauf*
(history) of one object for those who may see it (``audit.permissions``).

There is no route that changes or deletes an entry.
"""

import datetime

from contrib.api.perms import Forbidden
from django.http import Http404
from django.utils.translation import gettext_lazy as _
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
    object_repr: str
    actor_id: int | None
    actor_label: str
    client: str
    ip: str | None
    user_agent: str
    request_id: str
    path: str
    data: dict


class AuditPage(Schema):
    items: list[AuditEntryOut]
    #: Whether there are older entries (``offset + limit`` onwards).
    more: bool


class ActionOut(Schema):
    name: str
    label: str
    kind: str


class AuditFilters(Schema):
    model: str = ""
    object_id: str = ""
    actor: int | None = None
    action: str = ""
    kind: str = ""
    request_id: str = ""
    since: datetime.datetime | None = None
    until: datetime.datetime | None = None
    offset: int = 0
    limit: int = 50


def _page(queryset, filters, private=False):
    limit = max(1, min(filters.limit, 200))
    offset = max(0, filters.offset)
    rows = list(queryset.order_by("-id")[offset : offset + limit + 1])
    items = rows[:limit]
    if private:
        # Not the auditors': where the change came from stays with them.
        for entry in items:
            entry.ip, entry.user_agent, entry.client = None, "", ""
    return {"items": items, "more": len(rows) > limit}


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

    Auditors see everything, reads included; whoever may change the object
    sees its changes and events, without addresses and clients.
    """
    obj = history_object(model, object_id)
    if obj is None:
        raise Http404
    if not may_view_history(request, model, obj):
        raise Forbidden(NO_HISTORY)
    filters.model, filters.object_id = model, object_id
    queryset = _filtered(filters)
    auditor = may_view_audit(request.user)
    if not auditor:
        queryset = queryset.exclude(kind=AuditEntry.READ)
    return _page(queryset, filters, private=not auditor)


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
