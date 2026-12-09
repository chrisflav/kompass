"""Recording every write, wherever it comes from.

The model signals cover saves and deletes made through the ORM by anything:
the API, the legacy views, Celery tasks, management commands and other
signal handlers. ``QuerySet.update``, ``bulk_update`` and ``bulk_create``
send no signals, so they are wrapped here.

Only the *names* of the fields that changed are stored, never a value: the
trail says who changed which fields of which object when, and holds no personal
data beyond that. A create or delete stores no fields at all.

Knowing which fields changed needs the values a row had when it was loaded.
``post_init`` keeps a shallow copy of its concrete field values (no query, no
deep copy) in memory, and a save compares against it. Only audited models
(``AUDIT_EXCLUDED_MODELS`` aside) get the receivers at all, so the others keep
Django's fast paths (a bulk delete of sessions or delivery attempts stays one
query).

A ``QuerySet.update`` selects the primary keys it is about to change first (one
query per call, not per row), so the change appears in each object's history.

Limits, by design: a field changed in place (a JSON dict mutated) or deferred
when loaded is not noticed.
"""

import functools
from contextvars import ContextVar

from celery import signals as celery_signals
from django.apps import apps
from django.conf import settings
from django.contrib.auth import signals as auth_signals
from django.core.exceptions import ObjectDoesNotExist
from django.core.management.base import BaseCommand
from django.db.models import QuerySet
from django.db.models import signals

from . import context
from .models import AuditEntry

#: Commands that run while the audit table may not exist yet (or is being
#: rebuilt) record nothing.
SUSPENDING_COMMANDS = {"migrate", "makemigrations", "flush", "squashmigrations", "loaddata"}

#: Long-running commands record without a scope (each entry written at once),
#: as a scope would only write when they stop.
#: The LMTP server records one scope per message instead (``mailer.lmtp``).
UNSCOPED_COMMANDS = {"runserver", "run_lmtp", "shell", "dbshell", "testserver", "test"}

#: Fields whose change alone is not worth an entry: on every model, or on one
#: (``app_label.model_name.field``). The second-factor counters move at every
#: sign-in, which the sign-in event records already.
IGNORED_FIELDS = {
    "last_login",
    "logindata.totpdevice.last_counter",
    "logindata.totpdevice.last_used",
    "logindata.webauthncredential.sign_count",
    "logindata.webauthncredential.last_used",
}

#: Above this many rows, a ``QuerySet.update`` is recorded as one entry (fields
#: and row count) instead of one per object.
MAX_UPDATE_IDS = 10000

_audited = set()
_m2m_fields = {}
_attnames = {}
_in_bulk = ContextVar("audit_in_bulk", default=False)


def label(model):
    """``app_label.model_name`` of the concrete model: a proxy's rows are its rows."""
    return model._meta.concrete_model._meta.label_lower


def is_audited(model):
    return model in _audited


def _entry(action, instance=None, data=None, kind=AuditEntry.WRITE, model=None):
    entry = AuditEntry(kind=kind, action=action, data=data or {})
    model = model or instance._meta.model
    entry.model = label(model)
    if model._meta.proxy:
        entry.data["proxy"] = model._meta.label_lower
    if instance is not None and instance.pk is not None:
        entry.object_id = str(instance.pk)[:64]
    return entry


def _tracked(model):
    """The attribute names of ``model``'s concrete fields a change is noticed in."""
    try:
        return _attnames[model]
    except KeyError:
        concrete = model._meta.concrete_model._meta.label_lower
        _attnames[model] = names = {
            f.attname: f.name
            for f in model._meta.concrete_fields
            if not getattr(f, "auto_now", False)
            and f.name not in IGNORED_FIELDS
            and f"{concrete}.{f.name}" not in IGNORED_FIELDS
        }
        return names


def _snapshot(instance, names=None):
    """Remember the values of the tracked fields (``names`` only, if given) as saved."""
    current = instance.__dict__
    attnames = _tracked(type(instance))
    if names is not None:
        names = set(names)
        attnames = [a for a, n in attnames.items() if a in names or n in names]
    initial = current.get("_audit_initial")
    if initial is None or names is None:
        initial = {}
    initial.update({a: current[a] for a in attnames if a in current})
    current["_audit_initial"] = initial


def on_init(sender, instance, **kwargs):
    # Right after loading, ``__dict__`` holds the field values and ``_state``
    # only: a copy of it (at C speed, as every loaded row pays it) is the
    # baseline. ``changes`` looks at the tracked fields only.
    initial = instance.__dict__.copy()
    initial.pop("_state", None)
    instance.__dict__["_audit_initial"] = initial


def changes(instance, names=None):
    """The names of the fields that differ from when it was loaded, sorted."""
    initial = instance.__dict__.get("_audit_initial", {})
    current = instance.__dict__
    tracked = _tracked(type(instance))
    if names is not None:
        names = set(names)
    changed = []
    for attname, name in tracked.items():
        if names is not None and attname not in names and name not in names:
            continue
        if attname in initial and attname in current and initial[attname] != current[attname]:
            changed.append(name)
    return sorted(changed)


def on_save(sender, instance, created, raw, update_fields, **kwargs):
    if raw:
        return
    if created:
        entry = _entry("create", instance)
    else:
        changed = changes(instance, update_fields)
        if not changed:
            _snapshot(instance, update_fields)
            return
        entry = _entry("update", instance, {"fields": changed})
    # Only what was saved: a field changed but left out of ``update_fields``
    # is still unsaved, and noticed by the next save.
    _snapshot(instance, None if created else update_fields)
    context.add(entry, transactional=True)
    if not created and "password" in changed and label(type(instance)) == "auth.user":
        from . import event

        event("auth.password_changed", obj=instance)


def _wrap_refresh(refresh_from_db):
    @functools.wraps(refresh_from_db)
    def wrapper(self, *args, **kwargs):
        refresh_from_db(self, *args, **kwargs)
        if type(self) in _audited:
            # The values are the database's again; a deferred field loaded
            # on first access becomes known.
            fields = kwargs.get("fields", args[1] if len(args) > 1 else None)
            _snapshot(self, fields)

    return wrapper


def describe(instance):
    """``str(instance)``, or ``""`` where that needs a row already gone (a cascade)."""
    try:
        # `__str__()` itself: some return a lazy translation, which `str()` refuses.
        return str(instance.__str__())[:200]
    except ObjectDoesNotExist:
        return ""


def on_delete(sender, instance, **kwargs):
    entry = _entry("delete", instance)
    entry.object_repr = describe(instance)
    context.add(entry, transactional=True)


#: m2m relations recorded as domain events rather than as plain writes.
M2M_EVENTS = {
    "auth.user.groups": "auth.groups_changed",
    "auth.user.user_permissions": "auth.permissions_changed",
    "auth.group.permissions": "auth.permissions_changed",
}


def _related_ids(sender, field, instance, reverse):
    """The ids ``instance`` is related to through ``sender``: what a clear removes."""
    source, target = field.m2m_field_name(), field.m2m_reverse_field_name()
    if reverse:
        source, target = target, source
    return sorted(
        sender._default_manager.filter(**{f"{source}_id": instance.pk}).values_list(
            f"{target}_id", flat=True
        )
    )


def on_m2m(sender, instance, action, reverse, model, pk_set, **kwargs):
    """Record which related ids were added or removed: references, no values."""
    field = _m2m_fields[sender]
    if action == "pre_clear":
        if not context.suspended():
            cleared = instance.__dict__.setdefault("_audit_cleared", {})
            cleared[sender] = _related_ids(sender, field, instance, reverse)
        return
    if action not in ("post_add", "post_remove", "post_clear"):
        return
    if action == "post_clear":
        pk_set = instance.__dict__.get("_audit_cleared", {}).pop(sender, [])
    if not pk_set:
        return
    change = "added" if action == "post_add" else "removed"
    ids = sorted(pk_set)
    event = M2M_EVENTS.get(f"{label(field.model)}.{field.name}")
    if event and reverse:
        # From the other side (``group.user_set.add(user)``): the event is
        # about each account, as if it had been made from there.
        for pk in ids:
            entry = _entry(event, data={"field": field.name, change: [instance.pk]}, model=model)
            entry.kind = AuditEntry.EVENT
            entry.object_id = str(pk)[:64]
            context.add(entry, transactional=True)
        return
    name = field.remote_field.get_accessor_name() if reverse else field.name
    detail = {"field": name, change: ids}
    if event:
        entry = _entry(event, instance, detail, kind=AuditEntry.EVENT)
    else:
        entry = _entry("update", instance, {"relations": detail})
    context.add(entry, transactional=True)


def _field_names(model, names):
    """The field names among ``names`` (field or attribute names) a change is noticed in."""
    tracked = _tracked(model)
    return sorted({tracked.get(n, n) for n in names if n in tracked or n in tracked.values()})


def _wrap_update(update):
    @functools.wraps(update)
    def wrapper(self, **kwargs):
        if self.model not in _audited or _in_bulk.get() or context.suspended():
            return update(self, **kwargs)
        fields = _field_names(self.model, kwargs)
        if not fields:
            return update(self, **kwargs)
        # Which rows, before they change (the filter may not match them after).
        pks = list(self.values_list("pk", flat=True)[: MAX_UPDATE_IDS + 1])
        rows = update(self, **kwargs)
        if not rows:
            return rows
        if len(pks) > MAX_UPDATE_IDS:
            data = {"fields": fields, "rows": rows}
            context.add(_entry("bulk_update", data=data, model=self.model), transactional=True)
            return rows
        for pk in pks:
            entry = _entry("update", data={"fields": fields}, model=self.model)
            entry.object_id = str(pk)[:64]
            context.add(entry, transactional=True)
        return rows

    return wrapper


def _wrap_bulk_update(bulk_update):
    @functools.wraps(bulk_update)
    def wrapper(self, objs, fields, *args, **kwargs):
        objs = list(objs)
        token = _in_bulk.set(True)
        try:
            rows = bulk_update(self, objs, fields, *args, **kwargs)
        finally:
            _in_bulk.reset(token)
        if self.model in _audited:
            for obj in objs:
                changed = changes(obj, fields)
                _snapshot(obj, fields)
                if changed:
                    context.add(_entry("update", obj, {"fields": changed}), transactional=True)
        return rows

    return wrapper


def _wrap_bulk_create(bulk_create):
    @functools.wraps(bulk_create)
    def wrapper(self, objs, *args, **kwargs):
        created = bulk_create(self, objs, *args, **kwargs)
        if self.model in _audited:
            for obj in created:
                _snapshot(obj)
                context.add(_entry("create", obj), transactional=True)
        return created

    return wrapper


def _wrap_execute(execute):
    @functools.wraps(execute)
    def wrapper(self, *args, **options):
        name = type(self).__module__.rsplit(".", 1)[-1]
        if name in SUSPENDING_COMMANDS:
            with context.suspend():
                return execute(self, *args, **options)
        if name in UNSCOPED_COMMANDS:
            return execute(self, *args, **options)
        with context.scope(actor=f"command:{name}"):
            return execute(self, *args, **options)

    return wrapper


_task_scopes = {}

#: The header a task carries the request it was started from in.
ORIGIN_HEADER = "audit_origin"


def origin():
    """Who started what is running now, for a task queued from it: ``None`` or
    ``{"actor_id", "actor_label", "request_id"}``."""
    scope = context.current()
    if scope is None:
        return None
    return scope.origin()


def on_task_publish(headers=None, **kwargs):
    found = origin()
    if headers is not None and found is not None:
        headers[ORIGIN_HEADER] = found


def on_task_start(task_id, task, **kwargs):
    # Queued from a request: the header. Run eagerly inside one: its scope.
    started_by = getattr(task.request, ORIGIN_HEADER, None) or origin()
    manager = context.scope(actor=f"task:{task.name}", origin=started_by)
    manager.__enter__()
    _task_scopes[task_id] = manager


def on_task_end(task_id, **kwargs):
    manager = _task_scopes.pop(task_id, None)
    if manager is not None:
        manager.__exit__(None, None, None)
    # A worker child ends with ``os._exit``, which runs no exit hooks.
    context.reads.flush()


def on_login(sender, request, user, **kwargs):
    from . import event

    event("auth.login", obj=user, actor=user, transactional=False)


def on_logout(sender, request, user, **kwargs):
    from . import event

    if user is not None:
        event("auth.logout", obj=user, actor=user, transactional=False)


def on_login_failed(sender, credentials, request=None, **kwargs):
    from . import event

    username = str(credentials.get("username", ""))[:150]
    event("auth.login_failed", actor=username or "", transactional=False)


def on_app_authorized(sender, request, token, **kwargs):
    """An OAuth access token was issued (code exchange, or another grant)."""
    from . import event

    if token.user is not None:
        client = token.application.client_id if token.application else ""
        event("auth.oauth_token_issued", obj=token.user, actor=token.user, client=client)


def on_grant(sender, instance, created, raw=False, **kwargs):
    """An account authorised an OAuth application (consent, or skipped consent)."""
    from . import event

    if created and not raw:
        client = instance.application.client_id
        event("auth.oauth_authorized", obj=instance.user, actor=instance.user, client=client)


def audited_models():
    """Every model whose rows are recorded: all but ``AUDIT_EXCLUDED_MODELS``.

    Proxies are included (their signals are sent with the proxy as sender),
    unless their concrete model is excluded; their entries name the concrete
    model, so that an object's history is one whatever it was saved as.
    """
    excluded = {name.lower() for name in settings.AUDIT_EXCLUDED_MODELS}
    for model in apps.get_models():
        meta = model._meta
        names = {meta.label_lower, meta.app_label, meta.concrete_model._meta.label_lower}
        if not names & excluded:
            yield model


def install():
    """Connect the receivers and wrap the methods; once, from ``AuditConfig.ready``."""
    if _audited:
        return
    for model in audited_models():
        _audited.add(model)
        uid = f"audit:{label(model)}"
        signals.post_init.connect(on_init, sender=model, dispatch_uid=uid)
        signals.post_save.connect(on_save, sender=model, dispatch_uid=uid)
        signals.post_delete.connect(on_delete, sender=model, dispatch_uid=uid)
        for field in model._meta.local_many_to_many:
            through = field.remote_field.through
            _m2m_fields[through] = field
            signals.m2m_changed.connect(on_m2m, sender=through, dispatch_uid=f"audit:{field}")
    from django.db.models import Model
    from oauth2_provider.models import get_grant_model
    from oauth2_provider.signals import app_authorized

    Model.refresh_from_db = _wrap_refresh(Model.refresh_from_db)
    QuerySet.update = _wrap_update(QuerySet.update)
    QuerySet.bulk_update = _wrap_bulk_update(QuerySet.bulk_update)
    QuerySet.bulk_create = _wrap_bulk_create(QuerySet.bulk_create)
    BaseCommand.execute = _wrap_execute(BaseCommand.execute)
    celery_signals.before_task_publish.connect(on_task_publish, dispatch_uid="audit")
    celery_signals.task_prerun.connect(on_task_start, dispatch_uid="audit")
    celery_signals.task_postrun.connect(on_task_end, dispatch_uid="audit")
    auth_signals.user_logged_in.connect(on_login, dispatch_uid="audit")
    auth_signals.user_logged_out.connect(on_logout, dispatch_uid="audit")
    auth_signals.user_login_failed.connect(on_login_failed, dispatch_uid="audit")
    app_authorized.connect(on_app_authorized, dispatch_uid="audit")
    signals.post_save.connect(on_grant, sender=get_grant_model(), dispatch_uid="audit:grant")
