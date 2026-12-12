"""Fields a deployment hides (``[fields] <model>_exclude``, issue #179).

The hidden fields are left out of the Kompass's forms, detail pages and list
columns. They stay in the database and the API still reads and writes them, so
hiding a field loses nothing and showing it again brings its values back.
"""

from django.conf import settings

from .models import Freizeit
from .models import Group
from .models import Member

#: The models whose fields may be hidden, by the key in ``[fields]``.
MODELS = {"member": Member, "excursion": Freizeit, "group": Group}

#: Fields the model does not require, but the Kompass cannot do without: a
#: member's name, mail address and groups, an excursion's name, dates and
#: groups, a group's name.
ESSENTIAL = {
    "member": {"prename", "lastname", "email", "group"},
    "excursion": {"name", "date", "end", "groups"},
    "group": {"name"},
}

#: Bookkeeping the Kompass never shows as a field (keys of mailed links, their
#: expiry, the crisis intervention list's sent flags): neither hideable nor
#: required, so naming one is refused as unknown.
INTERNAL = {
    "member": {
        "confirm_mail_key",
        "confirm_alternative_mail_key",
        "unsubscribe_key",
        "unsubscribe_expire",
        "upload_registration_form_key",
        "echo_key",
        "echo_expire",
        "echo_password_failures",
        "invite_as_user_key",
    },
    "excursion": {"crisis_intervention_list_sent", "notification_crisis_intervention_list_sent"},
    "group": set(),
}


def hideable_fields(key):
    """``(hideable, required)``: the field names of ``key``'s model, split in two.

    A field is required if the model needs a value it has no default for, or it
    is in :data:`ESSENTIAL`. Non-editable fields and reverse relations are in
    neither, nor is :data:`INTERNAL` bookkeeping.
    """
    hideable, required = set(), set()
    for field in MODELS[key]._meta.get_fields():
        if field.auto_created or not (field.concrete or field.many_to_many):
            continue
        if not field.editable or field.name in INTERNAL[key]:
            continue
        if (not field.blank and not field.has_default()) or field.name in ESSENTIAL[key]:
            required.add(field.name)
        else:
            hideable.add(field.name)
    return hideable, required


def configured(key):
    """The names configured for ``key``, or ``None`` unless a list of strings."""
    value = settings.FIELDS_EXCLUDE.get(key, [])
    if not isinstance(value, list) or not all(isinstance(name, str) for name in value):
        return None
    return value


def excluded_fields(key):
    """The hidden fields of ``key``'s model, sorted; invalid names are left out."""
    hideable, _ = hideable_fields(key)
    return sorted(set(configured(key) or []) & hideable)
