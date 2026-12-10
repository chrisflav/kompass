"""
Error reports to the admins from outside a request: failed Celery tasks and the
LMTP mail router.

Django mails the admins about errors in requests (the ``django`` logger). The
Celery worker and ``run_lmtp`` are processes of their own, and errors there used
to reach only their console. ``AdminErrorEmailHandler`` mails them as well; the
``LOGGING`` setting attaches it to the loggers below.

Two things make this different from Django's ``AdminEmailHandler``:

- It sends synchronously, through a backend that does not go through Celery
  (``[logging] email_admins`` picks it, see the logging settings). Otherwise a
  failing mail task would queue a report mail, which fails the same way and is
  reported again, for as long as the relay is down.
- It sends at most one mail per kind of error and interval (one hour by
  default). An error that repeats, a relay that stays down, fills nobody's
  inbox; the console still logs every one of them.

A report holds the logged message and the traceback. Neither the local variables
of the traceback nor the settings are included, and task arguments are
shortened: a report should say where to look, not copy the data.
"""

import hashlib
import logging
import reprlib
import threading
import time
import traceback

from django.conf import settings
from django.core import mail
from django.core.cache import cache

TASK_LOGGER = "jdav_web.tasks"

task_logger = logging.getLogger(TASK_LOGGER)

# Containers within the arguments (such as ``backend_kwargs``, which may hold
# credentials) show as ``{...}``: the report names them but does not copy them.
_shorten = reprlib.Repr()
_shorten.maxlevel = 1
_shorten.maxstring = 40
_shorten.maxother = 40
_shorten.maxlist = _shorten.maxtuple = _shorten.maxdict = _shorten.maxset = 4

# Signatures reported by this process, with the time they were. Covers the
# deduplication when the shared cache is unreachable.
_reported = {}
_reported_lock = threading.Lock()
# A report mail that cannot be delivered must not hold up the process for long:
# the LMTP router logs on its event loop.
SMTP_TIMEOUT = 10
# Set while this thread sends a report, so that an error logged on the way
# does not start another one.
_sending = threading.local()


def shorten(value):
    """A short ``repr`` of ``value``, for task arguments in a report."""
    return _shorten.repr(value)


def signature(record):
    """What makes two log records the same error, for the deduplication.

    The message template rather than the message, so that the same failure for
    another recipient or task id counts as the same error; the exception's type
    and the line it was raised from, so that different failures behind the same
    message do not.
    """
    explicit = getattr(record, "error_signature", None)
    if explicit:
        return explicit
    parts = [record.name, str(record.msg)]
    if record.exc_info and record.exc_info[1] is not None:
        exc = record.exc_info[1]
        parts.append(type(exc).__qualname__)
        frames = traceback.extract_tb(exc.__traceback__)
        if frames:
            parts.append("{}:{}".format(frames[-1].filename, frames[-1].lineno))
    return "|".join(parts)


def first_in_interval(sig, interval):
    """Whether ``sig`` was not reported in the last ``interval`` seconds.

    The cache makes this hold across processes (each Celery worker process
    reports on its own). Should the cache be down, the process's own record
    still limits the mails to one per process: the cache backend does not raise
    then (``ignore_exc``), ``add`` returns False as for a key that exists, and
    ``get`` tells the two apart.
    """
    now = time.monotonic()
    with _reported_lock:
        for key, at in list(_reported.items()):
            if now - at >= interval:
                del _reported[key]
        if sig in _reported:
            return False
        _reported[sig] = now
    key = "error-report:" + hashlib.sha256(sig.encode()).hexdigest()
    try:
        return bool(cache.add(key, 1, interval)) or cache.get(key) is None
    except Exception:
        return True


def duration(seconds):
    """``seconds`` in words, for the report."""
    if seconds < 60:
        return "{} second{}".format(seconds, "" if seconds == 1 else "s")
    minutes = seconds // 60
    return "{} minute{}".format(minutes, "" if minutes == 1 else "s")


class AdminErrorEmailHandler(logging.Handler):
    """Mail ``ERROR`` records to ``ADMINS``, synchronously and deduplicated."""

    def __init__(self, email_backend=None, interval=3600):
        super().__init__(logging.ERROR)
        self.email_backend = email_backend
        self.interval = interval
        self.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s\n\n%(message)s"))

    def emit(self, record):
        if not settings.ADMINS or getattr(_sending, "active", False):
            return
        try:
            if not first_in_interval(signature(record), self.interval):
                return
            _sending.active = True
            subject = " ".join(record.getMessage().split())
            if len(subject) > 150:
                subject = subject[:149] + "…"
            body = self.format(record)
            body += (
                "\n\nThe same error is reported again at the earliest in {};"
                " the log has every occurrence.".format(duration(self.interval))
            )
            mail.mail_admins(
                "{}: {}".format(record.levelname, subject),
                body,
                fail_silently=True,
                connection=mail.get_connection(
                    self.email_backend,
                    fail_silently=True,
                    timeout=SMTP_TIMEOUT,
                ),
            )
        except Exception:
            self.handleError(record)
        finally:
            _sending.active = False


def report_task_failure(sender=None, task_id=None, exception=None, args=None, kwargs=None, **rest):
    """``task_failure`` receiver: log the failure for the admins.

    Celery logs a failure on its own loggers too, but only to the worker's
    console; this record says which task and arguments it was, and is the one
    the report handler is attached to.
    """
    name = getattr(sender, "name", repr(sender))
    task_logger.error(
        "Task %s failed: %s\n\nTask id: %s\nArguments: %s\nKeyword arguments: %s",
        name,
        shorten(exception),
        task_id,
        shorten(tuple(args or ())),
        shorten(dict(kwargs or {})),
        exc_info=(type(exception), exception, rest.get("traceback") or exception.__traceback__),
        extra={"error_signature": "task|{}|{}".format(name, type(exception).__qualname__)},
    )
