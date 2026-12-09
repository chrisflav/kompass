"""Termin choice options, shared by the authenticated and the public ``/enums``.

The SPA renders every Termin ``<select>`` from these lists instead of mirroring
``ludwigsburgalpin.models`` in TypeScript. The public submission form needs the
same options without a bearer token, so both routers serve one helper rather
than each building the payload itself.
"""

from contrib.api.choices import choice_options
from ludwigsburgalpin.models import Termin

# Termin choice fields whose ``{value, label, default}`` options are surfaced
# by ``GET /enums`` so the SPA can render labelled selects for them.
TERMIN_CHOICE_FIELDS = (
    "group",
    "category",
    "condition",
    "technik",
    "saison",
    "eventart",
    "klassifizierung",
)


def termin_choice_options():
    """``{field: [{"value": …, "label": …, "default": …}, …]}`` per choice field."""
    return {name: choice_options(Termin._meta.get_field(name)) for name in TERMIN_CHOICE_FIELDS}
