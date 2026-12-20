"""System checks for the hidden fields (see ``members.field_config``) and the anonymised tables."""

from django.conf import settings
from django.core import checks

from .field_config import configured
from .field_config import hideable_fields
from .field_config import MODELS


@checks.register()
def check_field_exclude(app_configs, **kwargs):
    """Refuse a ``[fields] <model>_exclude`` that names no hideable field.

    A misspelt name, of a field or of a key in ``[fields]``, would otherwise
    hide nothing without a word, and hiding a required field would leave forms
    that can never be saved.
    """
    errors = []
    known = [f"{key}_exclude" for key in MODELS]
    unknown_keys = [key for key in settings.FIELDS_KEYS if key not in known]
    if unknown_keys:
        errors.append(
            checks.Error(
                "[fields] has unknown keys: {}.".format(", ".join(unknown_keys)),
                hint="Known keys: {}.".format(", ".join(known)),
                id="members.E004",
            )
        )
    for key in MODELS:
        setting = f"[fields] {key}_exclude"
        names = configured(key)
        if names is None:
            errors.append(
                checks.Error(
                    f"{setting} must be a list of field names.",
                    hint=f'For example {key}_exclude = ["comments"].',
                    id="members.E001",
                )
            )
            continue
        hideable, required = hideable_fields(key)
        unknown = [name for name in names if name not in hideable | required]
        if unknown:
            errors.append(
                checks.Error(
                    "{} names unknown fields: {}.".format(setting, ", ".join(unknown)),
                    hint="Fields that can be hidden: {}.".format(", ".join(sorted(hideable))),
                    id="members.E002",
                )
            )
        needed = [name for name in names if name in required]
        if needed:
            errors.append(
                checks.Error(
                    "{} names required fields: {}.".format(setting, ", ".join(needed)),
                    hint="Required fields cannot be hidden: {}.".format(
                        ", ".join(sorted(required))
                    ),
                    id="members.E003",
                )
            )
    return errors


#: The smallest threshold of the anonymised tables; official statistics use 3.
MIN_CELL_SIZE_FLOOR = 3


@checks.register()
def check_anonymised_min_cell_size(app_configs, **kwargs):
    """Refuse a threshold *k* of the anonymised tables below 3 (see ``members.anonymised``)."""
    k = settings.API_ANONYMISED_MIN_CELL_SIZE
    if k >= MIN_CELL_SIZE_FLOOR:
        return []
    return [
        checks.Error(
            f"[api] anonymised_min_cell_size is {k}, below {MIN_CELL_SIZE_FLOOR}.",
            hint="Cells counting fewer persons would identify them; 5 is the default.",
            id="members.E005",
        )
    ]
