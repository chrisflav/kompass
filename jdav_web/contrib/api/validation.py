"""Checks the admin forms ran on top of the models' own validation.

The admin forms validated a few fields with form-level rules that the models
don't carry (``members/admin.py`` and ``startpage/admin.py``, removed with the
admin in 3.0). The API repeats them here, so a record saved through it meets
the same rules.
"""

import re

from django.conf import settings
from django.core.exceptions import ValidationError


def check_url_name(value, field, message):
    """Raise a field error unless ``value`` matches ``STARTPAGE_URL_NAME_PATTERN``.

    The same rule as the admin's ``RegexField``s for the group name and the
    startpage ``urlname``: characters of the pattern only. An empty value is
    left to the model's own ``blank`` check.
    """
    if value and not re.fullmatch(rf"{settings.STARTPAGE_URL_NAME_PATTERN}+", value):
        raise ValidationError({field: [message]})
