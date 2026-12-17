"""Notifications (#28): "when X happens, mail a configured set of people".

The events are declared in code (``notify.triggers``), the rules in the
database (``notify.models``). Code reports an event with :func:`emit`::

    import notify

    notify.emit("statement.submitted", statement)

After the transaction commits, ``notify.tasks.dispatch`` mails everybody the
active rules of that trigger reach; see
``docs/source/development_manual/design-mail-notifications-registration.rst``,
section 3.
"""


def emit(name, obj):
    """Notify the rules of trigger ``name`` about ``obj``, once the transaction commits.

    An unknown trigger or an object of another model is an error, so a typo
    fails in the tests rather than staying silent. A rolled-back transaction
    notifies nobody, and the request does not wait for any mail.

    For a duty trigger the text's values and the recipients are taken now:
    the object, an invitation of a waiter who leaves the waiting list for
    example, may be gone by the time the mails are sent.
    """
    import uuid

    from django.db import transaction

    from . import delivery
    from . import tasks
    from .triggers import get

    trigger = get(name)
    if not isinstance(obj, trigger.model):
        raise TypeError(f"{name!r} is about {trigger.model.__name__}, not {type(obj).__name__}")
    captured = delivery.capture(trigger, obj) if trigger.duty else None
    # Each call is an event of its own: dispatching it twice sends nothing
    # twice, calling ``emit`` again notifies again.
    label, pk, event = trigger.model._meta.label, obj.pk, uuid.uuid4().hex
    transaction.on_commit(lambda: tasks.dispatch.delay(name, label, pk, event, captured))
