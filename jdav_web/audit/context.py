"""Collecting audit entries and writing them, one bulk insert per scope.

A *scope* is one request, one Celery task run or one management command run.
Entries are collected in memory while it runs and written with a single bulk
insert when it ends (``Scope.close``), so a request pays one ``INSERT`` for its
whole trail, however many rows it touched. A long run (a command creating
thousands of rows) writes every :data:`FLUSH_SIZE` entries.

Writes are recorded with ``transactional=True``: the entry is only collected
once the transaction it happened in commits (``transaction.on_commit``), so a
write that was rolled back leaves no entry. Reads and events are collected at
once, as the attempt is worth keeping even if the request failed later.

Outside any scope (a shell, a test calling code directly), an entry is written
on its own right away.
"""

import atexit
import contextlib
import logging
import os
import re
import threading
import time
import uuid
from contextvars import ContextVar

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connections
from django.db import DatabaseError
from django.db import transaction
from django.utils import timezone
from django.utils.functional import empty
from django.utils.functional import SimpleLazyObject

logger = logging.getLogger(__name__)

#: Entries collected before a long-running scope writes what it has.
FLUSH_SIZE = 1000

_scope = ContextVar("audit_scope", default=None)
_suspended = ContextVar("audit_suspended", default=False)


def suspended():
    """Whether capturing is switched off (while migrating, see ``capture``)."""
    return _suspended.get()


@contextlib.contextmanager
def suspend():
    """Record nothing inside the block."""
    token = _suspended.set(True)
    try:
        yield
    finally:
        _suspended.reset(token)


def write(entries):
    """Insert ``entries`` in one query. A failure is logged, never raised:
    the trail must not take the request down with it."""
    from .models import AuditEntry

    try:
        AuditEntry.objects.bulk_create(entries)
    except DatabaseError:
        logger.exception("Could not write %d audit entries.", len(entries))


class ReadBuffer:
    """Reads of all requests of this process, written together.

    A read is by far the most frequent entry, and the one a request would
    otherwise pay its insert for. They are kept here and written with one
    insert once ``[audit] read_buffer_size`` have come together, once the
    oldest is ``[audit] read_buffer_seconds`` old (checked whenever a request
    ends, and by a timer thread, so that a quiet worker does not hold them),
    at the end of a Celery task, and when the process exits. The price: reads
    of a process that is killed (``SIGKILL``, uwsgi's ``harakiri``, the OOM
    killer) rather than stopped are lost, at most one buffer's worth.
    """

    def __init__(self):
        self.lock = threading.Lock()
        self.entries = []
        self.since = None
        # The timer thread, and the process it runs in: a forked worker
        # starts its own.
        self.timer = None
        self.timer_pid = None

    def add(self, entries):
        size = settings.AUDIT_READ_BUFFER_SIZE
        if size <= 1:
            write(entries)
            return
        with self.lock:
            self.entries.extend(entries)
            if self.since is None:
                self.since = time.monotonic()
            due = len(self.entries) >= size
            if self.timer is None or self.timer_pid != os.getpid() or not self.timer.is_alive():
                # The first read of this process, or the timer died.
                self.timer_pid = os.getpid()
                self.timer = threading.Thread(target=self.tick, name="audit-reads", daemon=True)
                self.timer.start()
        if due:
            self.flush()

    def tick(self):
        """Write what is due every ``[audit] read_buffer_seconds``, until the process ends."""
        while self.timer_pid == os.getpid():
            # At least a second: 0 seconds would spin.
            time.sleep(max(1, settings.AUDIT_READ_BUFFER_SECONDS))
            try:
                try:
                    self.flush_if_due()
                finally:
                    # The thread's own database connection: closed between writes.
                    connections.close_all()
            except Exception:
                # Whatever failed (a lost connection is an ``InterfaceError``,
                # which ``write`` does not catch), the timer keeps running.
                logger.exception("The audit read timer could not write.")

    def flush_if_due(self):
        since = self.since
        if since is not None and time.monotonic() - since >= settings.AUDIT_READ_BUFFER_SECONDS:
            self.flush()

    def flush(self):
        with self.lock:
            entries, self.entries, self.since = self.entries, [], None
        if entries:
            write(entries)


reads = ReadBuffer()
atexit.register(reads.flush)


def _resolved_user(request):
    """The request's user if it is known already, without loading the session.

    ``AuthenticationMiddleware`` sets a lazy ``request.user``; evaluating it
    costs a session query that the request may never have made. A user that
    has not been looked at by the time the request ends counts as unknown.
    """
    user = request.__dict__.get("user")
    if isinstance(user, SimpleLazyObject):
        user = user._wrapped
        if user is empty:
            return None
    if user is None or not user.is_authenticated:
        return None
    return user


def client_of(request, user):
    """How ``request`` was authenticated: its token, or the session."""
    personal = getattr(request, "personal_token", None)
    if personal is not None:
        return f"token:{personal.pk}"
    access_token = getattr(request, "access_token", None)
    if access_token is not None:
        application = access_token.application
        return f"oauth:{application.client_id}"[:100] if application else "oauth"
    return "session" if user is not None else ""


#: Names of path parameters holding a secret (a link's key), or a file's path
#: (``/media/<path>``, which can hold a member's name).
SECRET_PARAM = re.compile(r"(^|_)(key|token|secret|password|code)$|^path$", re.IGNORECASE)

REDACTED = "***"


def redacted_path(request):
    """``request.path`` with the values of secret path parameters as ``***``."""
    path = request.path
    match = getattr(request, "resolver_match", None)
    for name, value in (getattr(match, "kwargs", None) or {}).items():
        if SECRET_PARAM.search(name) and value:
            path = path.replace(str(value), REDACTED)
    return path


def set_actor(entry, actor):
    """Attribute ``entry`` to ``actor``: a user, or a label such as ``system``."""
    if isinstance(actor, get_user_model()):
        entry.actor_id = actor.pk
        entry.actor_label = actor.get_username()[:150]
    else:
        entry.actor_label = str(actor)[:150]


class Scope:
    """The entries of one request, task run or command run."""

    def __init__(self, request=None, actor=None, origin=None):
        self.request = request
        self.actor = actor
        # A task started from a request: who started it, and that request's id.
        self.started_by = origin
        self.request_id = origin["request_id"] if origin else uuid.uuid4().hex
        self.entries = []
        self.closed = False
        self.ip = None
        self.user_agent = ""
        if request is not None:
            from contrib.ratelimit import client_ip

            self.ip = client_ip(request) or None
            self.user_agent = request.META.get("HTTP_USER_AGENT", "")[:255]

    @property
    def path(self):
        """Method and path, a secret in the path (a link's key) as ``***``.

        Asked once the URL is resolved, which knows the path's parameters.
        """
        if self.request is None:
            return ""
        return f"{self.request.method} {redacted_path(self.request)}"[:255]

    def add(self, entry):
        if self.closed:
            # Committed after its scope ended (an outer transaction).
            self._complete([entry])
            write([entry])
            return
        self.entries.append(entry)
        if len(self.entries) >= FLUSH_SIZE:
            self.flush()

    def flush(self):
        entries, self.entries = self.entries, []
        if entries:
            from .models import AuditEntry

            self._complete(entries)
            others = [e for e in entries if e.kind != AuditEntry.READ]
            if len(others) < len(entries):
                reads.add([e for e in entries if e.kind == AuditEntry.READ])
            if others:
                write(others)

    def close(self):
        self.flush()
        self.closed = True
        reads.flush_if_due()

    def origin(self):
        """Who acts in this scope, for a task started from it, or ``None``."""
        if self.started_by:
            return self.started_by
        actor = self.actor if self.request is None else _resolved_user(self.request)
        if actor is None:
            return None
        from .models import AuditEntry

        entry = AuditEntry()
        set_actor(entry, actor)
        return {
            "actor_id": entry.actor_id,
            "actor_label": entry.actor_label,
            "request_id": self.request_id,
        }

    def _complete(self, entries):
        """Fill in what the scope knows: who, from where, which request."""
        actor = self.actor
        client = ""
        if self.request is not None:
            actor = _resolved_user(self.request)
            client = client_of(self.request, actor)
        elif self.started_by:
            # The task acts for whoever started it; it is the client.
            client = str(self.actor)[:100]
        path = self.path
        for entry in entries:
            if not entry.actor_label and self.started_by:
                entry.actor_id = self.started_by["actor_id"]
                entry.actor_label = self.started_by["actor_label"]
            elif not entry.actor_label and actor is not None:
                set_actor(entry, actor)
            entry.client = entry.client or client
            entry.ip = entry.ip or self.ip
            entry.user_agent = self.user_agent
            entry.request_id = self.request_id
            entry.path = entry.path or path


def current():
    """The scope entries are collected in, or ``None``."""
    return _scope.get()


@contextlib.contextmanager
def scope(request=None, actor=None, origin=None):
    """Collect the entries recorded inside the block and write them at its end."""
    new = Scope(request=request, actor=actor, origin=origin)
    token = _scope.set(new)
    try:
        yield new
    finally:
        _scope.reset(token)
        new.close()


def _collect(scope, entry):
    if scope is None:
        write([entry])
    else:
        scope.add(entry)


def add(entry, transactional=False):
    """Collect ``entry``; with ``transactional``, only once its transaction commits."""
    if suspended():
        return
    entry.timestamp = timezone.now()
    target = current()
    if transactional:
        transaction.on_commit(lambda: _collect(target, entry))
    else:
        _collect(target, entry)
