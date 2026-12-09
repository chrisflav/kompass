"""The audit trail. Record a domain event with :func:`event`::

    import audit

    audit.event("member.echo_requested", obj=member)

Writes are recorded on their own (``audit.capture``); reads by the API layer.
"""


def _entry(kind, action, obj=None, actor=None, data=None):
    from .capture import _entry as entry
    from .capture import describe
    from .context import set_actor
    from .models import AuditEntry

    if obj is not None:
        made = entry(action, obj, data, kind=kind)
        made.object_repr = describe(obj)
    else:
        made = AuditEntry(kind=kind, action=action, data=data or {})
    if actor is not None:
        set_actor(made, actor)
    return made


def event(name, obj=None, actor=None, transactional=True, **data):
    """Record the domain event ``name`` (a key of ``audit.events.EVENTS``).

    ``obj`` is the object it happened to, ``actor`` who did it: a user, or a
    label such as ``"system"``; left out, it is the request's user (or the
    task or command running). ``data`` is stored with it and must be JSON.

    By default the event follows the transaction it is recorded in, and is
    lost if that rolls back. Pass ``transactional=False`` for an attempt that
    is worth keeping even then, such as a failed sign-in.
    """
    from . import context
    from .events import get
    from .models import AuditEntry

    get(name)
    context.add(_entry(AuditEntry.EVENT, name, obj, actor, data), transactional=transactional)
