from celery import shared_task

from . import delivery


@shared_task
def dispatch(trigger, model, pk, event=None, captured=None):
    """Mail the rules of ``trigger`` about the object ``model`` (``app.Model``) ``pk``.

    ``event`` identifies the ``notify.emit``; a task queued before it existed
    has none and counts as an event of its own. ``captured`` is what
    ``notify.emit`` took of a duty trigger's object (``delivery.capture``).
    """
    delivery.dispatch(trigger, model, pk, event, captured)


@shared_task
def send_digests():
    """Every morning: the daily digests, and what the flood guard held back."""
    return delivery.send_digests()


@shared_task
def prune_deliveries():
    """Every night: forget deliveries older than ninety days."""
    return delivery.prune()
