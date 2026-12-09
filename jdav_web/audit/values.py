"""Turning field values into what an audit entry stores.

Secrets (passwords, keys, tokens) are never stored, only that they changed.
Files are stored by name, binary data by size, and long text cut short, so a
diff stays small whatever the row holds.
"""

import datetime
import decimal
import uuid

from django.conf import settings
from django.db import models

REDACTED = "***"

#: Longest text stored as it is; longer text is cut and its length noted.
MAX_TEXT = 500


def is_secret(name):
    """Whether a field called ``name`` holds a secret (see ``[audit] redacted_fields``)."""
    name = name.lower()
    return name in settings.AUDIT_REDACTED_FIELDS or name.endswith(settings.AUDIT_REDACTED_SUFFIXES)


def plain(value):
    """``value`` as JSON: dates as ISO strings, files by name, long text cut."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        if len(value) > MAX_TEXT:
            return f"{value[:MAX_TEXT]}… ({len(value)} characters)"
        return value
    if isinstance(value, models.fields.files.FieldFile):
        return value.name or ""
    if isinstance(value, (bytes, bytearray, memoryview)):
        return f"<{len(value)} bytes>"
    if isinstance(value, (datetime.date, datetime.time)):
        return value.isoformat()
    if isinstance(value, (decimal.Decimal, uuid.UUID)):
        return str(value)
    if isinstance(value, (list, tuple, dict)):
        text = str(value)
        return value if len(text) <= MAX_TEXT else f"<{len(text)} characters>"
    return plain(str(value))


def stored(name, value):
    """What is stored for the value of the field ``name``: redacted if secret."""
    if is_secret(name):
        return REDACTED if value not in (None, "") else ""
    return plain(value)
