"""Choice options shared by the members API's ``/enums`` routes.

The SPA renders every members-app ``<select>`` from these lists instead of
mirroring ``members.models`` choice fields in TypeScript.
"""

from contrib.api.choices import choice_options
from members.models import ActivityCategory
from members.models import Freizeit
from members.models import Group
from members.models import LJPProposal
from members.models import Member

# Group/Freizeit/ActivityCategory/LJPProposal choice fields whose
# ``{value, label, default}`` options are surfaced by ``GET /activities/enums``
# so the SPA can render labelled selects for them.
ACTIVITY_CHOICE_FIELDS = (
    (Group, "weekday"),
    (Freizeit, "difficulty"),
    (Freizeit, "tour_type"),
    (Freizeit, "tour_approach"),
    (ActivityCategory, "ljp_category"),
    (LJPProposal, "category"),
    (LJPProposal, "goal"),
    (LJPProposal, "not_bw_reason"),
)


def activity_choice_options():
    """``{field: [{"value": …, "label": …, "default": …}, …]}`` per choice field."""
    return {
        name: choice_options(model._meta.get_field(name)) for model, name in ACTIVITY_CHOICE_FIELDS
    }


def member_choice_options():
    """``{field: [{"value": …, "label": …, "default": …}, …]}`` for every
    choice field of the ``Member`` model (currently just ``gender``)."""
    result = {}
    for field in Member._meta.get_fields():
        if getattr(field, "choices", None):
            result[field.name] = choice_options(field)
    return result


def gender_choice_options():
    """``{"gender": [{"value": …, "label": …, "default": …}, …]}``.

    Served without authentication too: the waiting-list, registration and echo
    forms are public, and the gender select is model metadata, not data about
    anyone.
    """
    return {"gender": member_choice_options()["gender"]}
