"""Recording every write, wherever it comes from.

The model signals cover saves and deletes made through the ORM by anything:
the API, the legacy views, Celery tasks, management commands and other
signal handlers. ``QuerySet.update``, ``bulk_update`` and ``bulk_create``
send no signals, so they are wrapped here.

A diff needs the values a row had when it was loaded. ``post_init`` keeps a
shallow copy of the instance's ``__dict__`` (no query, no deep copy), and a save
compares against it. Only audited models (``AUDIT_EXCLUDED_MODELS`` aside) get
the receivers at all, so the others keep Django's fast paths (a bulk delete of
sessions or delivery attempts stays one query).

Limits, by design: a ``QuerySet.update`` is recorded by model, values and row
count, not per row (that would cost a query); a field changed in place (a JSON
dict mutated) or deferred when loaded is not diffed.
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
from .values import stored

#: Commands that run while the audit table may not exist yet (or is being
#: rebuilt) record nothing.
SUSPENDING_COMMANDS = {"migrate", "makemigrations", "flush", "squashmigrations", "loaddata"}

#: Long-running commands record without a scope (each entry written at once),
#: as a scope would only write when they stop.
UNSCOPED_COMMANDS = {"runserver", "run_lmtp", "shell", "dbshell", "testserver", "test"}

#: Fields whose change alone is not worth an entry.
IGNORED_FIELDS = {"last_login"}

_audited = set()
_m2m_fields = {}
_in_bulk = ContextVar("audit_in_bulk", default=False)


def label(model):
    return model._meta.label_lower


def is_audited(model):
    return model in _audited


def _entry(action, instance=None, data=None, kind=AuditEntry.WRITE, model=None):
    entry = AuditEntry(kind=kind, action=action, data=data or {})
    model = model or instance._meta.model
    entry.model = label(model)
    if instance is not None and instance.pk is not None:
        entry.object_id = str(instance.pk)[:64]
    return entry


def _snapshot(instance):
    initial = instance.__dict__.copy()
    initial.pop("_audit_initial", None)
    instance._audit_initial = initial


def on_init(sender, instance, **kwargs):
    instance._audit_initial = instance.__dict__.copy()


def _fields(model, names=None):
    fields = model._meta.concrete_fields
    if names is not None:
        names = set(names)
        fields = [f for f in fields if f.name in names or f.attname in names]
    return [f for f in fields if not getattr(f, "auto_now", False) and f.name not in IGNORED_FIELDS]


def values(instance):
    """Every concrete field of ``instance``, as stored."""
    return {f.name: stored(f.name, getattr(instance, f.attname)) for f in _fields(type(instance))}


def changes(instance, names=None):
    """``{field: [before, after]}`` for the fields that differ from when it was loaded."""
    initial = getattr(instance, "_audit_initial", {})
    current = instance.__dict__
    diff = {}
    for field in _fields(type(instance), names):
        attname = field.attname
        if attname not in initial or attname not in current:
            continue
        before, after = initial[attname], current[attname]
        if before != after:
            diff[field.name] = [stored(field.name, before), stored(field.name, after)]
    return diff


def on_save(sender, instance, created, raw, update_fields, **kwargs):
    if raw:
        return
    if created:
        entry = _entry("create", instance, {"values": values(instance)})
    else:
        diff = changes(instance, update_fields)
        if not diff:
            _snapshot(instance)
            return
        entry = _entry("update", instance, {"changes": diff})
    _snapshot(instance)
    context.add(entry, transactional=True)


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


def on_m2m(sender, instance, action, reverse, model, pk_set, **kwargs):
    if action not in ("post_add", "post_remove", "post_clear"):
        return
    field = _m2m_fields[sender]
    name = field.remote_field.get_accessor_name() if reverse else field.name
    change = {"post_add": "added", "post_remove": "removed", "post_clear": "cleared"}[action]
    detail = {"field": name, change: sorted(pk_set) if pk_set is not None else True}
    event = None if reverse else M2M_EVENTS.get(f"{label(field.model)}.{field.name}")
    if event:
        entry = _entry(event, instance, detail, kind=AuditEntry.EVENT)
    else:
        entry = _entry("update", instance, {"relations": detail})
    context.add(entry, transactional=True)


def _wrap_update(update):
    @functools.wraps(update)
    def wrapper(self, **kwargs):
        rows = update(self, **kwargs)
        if rows and self.model in _audited and not _in_bulk.get():
            data = {"values": {k: stored(k, v) for k, v in kwargs.items()}, "rows": rows}
            context.add(_entry("bulk_update", data=data, model=self.model), transactional=True)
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
                diff = changes(obj, fields)
                _snapshot(obj)
                if diff:
                    context.add(_entry("update", obj, {"changes": diff}), transactional=True)
        return rows

    return wrapper


def _wrap_bulk_create(bulk_create):
    @functools.wraps(bulk_create)
    def wrapper(self, objs, *args, **kwargs):
        created = bulk_create(self, objs, *args, **kwargs)
        if self.model in _audited:
            for obj in created:
                _snapshot(obj)
                context.add(_entry("create", obj, {"values": values(obj)}), transactional=True)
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


def on_task_start(task_id, task, **kwargs):
    manager = context.scope(actor=f"task:{task.name}")
    manager.__enter__()
    _task_scopes[task_id] = manager


def on_task_end(task_id, **kwargs):
    manager = _task_scopes.pop(task_id, None)
    if manager is not None:
        manager.__exit__(None, None, None)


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
    event("auth.login_failed", actor=username or "", transactional=False, username=username)


def audited_models():
    """Every model whose rows are recorded: all but ``AUDIT_EXCLUDED_MODELS``.

    Proxies are included (their signals are sent with the proxy as sender),
    unless their concrete model is excluded.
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
    QuerySet.update = _wrap_update(QuerySet.update)
    QuerySet.bulk_update = _wrap_bulk_update(QuerySet.bulk_update)
    QuerySet.bulk_create = _wrap_bulk_create(QuerySet.bulk_create)
    BaseCommand.execute = _wrap_execute(BaseCommand.execute)
    celery_signals.task_prerun.connect(on_task_start, dispatch_uid="audit")
    celery_signals.task_postrun.connect(on_task_end, dispatch_uid="audit")
    auth_signals.user_logged_in.connect(on_login, dispatch_uid="audit")
    auth_signals.user_logged_out.connect(on_logout, dispatch_uid="audit")
    auth_signals.user_login_failed.connect(on_login_failed, dispatch_uid="audit")
