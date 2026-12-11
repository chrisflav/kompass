from celery import shared_task

from . import delivery


@shared_task
def dispatch(trigger, model, pk):
    """Mail the rules of ``trigger`` about the object ``model`` (``app.Model``) ``pk``."""
    delivery.dispatch(trigger, model, pk)


@shared_task
def send_digests():
    """Every morning: the daily digests, and what the flood guard held back."""
    return delivery.send_digests()


@shared_task
def prune_deliveries():
    """Every night: forget deliveries older than ninety days."""
    return delivery.prune()
