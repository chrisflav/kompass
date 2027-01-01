"""The list scoping of the REST API.

A list shows the rows the caller may list, each annotated with whether the
caller may also open it, both from the caller's grants (:mod:`access.policy`).
"""

from access.policy import grants_of
from django.db import models
from django.db.models import Case
from django.db.models import When

#: The area whose ``.list`` and ``.view`` capabilities scope a model's lists.
AREAS = {
    "members.member": "members",
    "members.freizeit": "excursions",
    "members.membertraining": "trainings",
    "members.memberwaitinglist": "waitinglist",
    "finance.statement": "statements",
    "mailer.message": "messages",
}


def scope_queryset(user, queryset, model=None):
    """Restrict ``queryset`` to the objects ``user`` may list.

    ``<area>.list`` puts a row into the list; ``<area>.view`` (which implies
    ``list``) opens it. Unless the caller may view every row, the rows carry
    ``_viewable``: whether the caller may open that one. Who may list only
    (``list_global_<model>`` before) sees every row with ``_viewable`` false
    where nothing else lets them open it.
    """
    model = model or queryset.model
    area = AREAS[model._meta.concrete_model._meta.label_lower]
    grants = grants_of(user)
    listed = queryset.filter(grants.q(f"{area}.list", model))
    if grants.can_all(f"{area}.view"):
        return listed
    viewable = grants.q(f"{area}.view", model)
    return listed.annotate(
        _viewable=Case(
            When(viewable, then=models.Value(True)),
            default=models.Value(False),
            output_field=models.BooleanField(),
        )
    )
