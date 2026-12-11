"""A member's DAV membership number: that it is one of the section's, and the
office's confirmation of it.

``[section] dav_number_prefix`` is the start every number of the section has
(e.g. ``114/``). A number entered or changed must start with it; a number a
member already has is left alone, so the members imported before the setting
keep saving. ``[section] dav_confirmation_mail`` is the office that confirms a
new number: it gets a mail with a link carrying a random key stored on the
member. The key expires after ``dav_confirmation_days``, and ``Member.save``
drops it, together with the confirmation, when the number changes.
"""

import re
import uuid
from datetime import timedelta

import audit
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import Http404
from django.utils import timezone
from django.utils.translation import gettext as _
from mailer.mailutils import flow_link
from mailer.mailutils import send as send_mail

from .models import is_blank_key
from .models import Member


def prefilled(number):
    """``number``, or the section's prefix for a member who has none yet."""
    return number or settings.SEKTION_DAV_NUMBER_PREFIX


def normalise(number):
    """``number`` without surrounding blanks and without blanks around ``/``."""
    return re.sub(r"\s*/\s*", "/", (number or "").strip())


def changed(number, previous):
    """Whether ``number`` differs from ``previous``, once both are normalised."""
    return normalise(number) != normalise(previous)


def clean_number(number, previous=""):
    """The number to store when ``number`` is entered over ``previous``.

    A new or changed number is normalised and must be one of the section's.
    The number the member already has is kept as it is, whatever its format,
    and so is an empty one: the field may be blank, and the forms that need it
    say so themselves.
    """
    if not changed(number, previous):
        return previous
    number = normalise(number)
    prefix = settings.SEKTION_DAV_NUMBER_PREFIX
    if not prefix or not number:
        return number
    if not number.startswith(prefix):
        message = _(
            "The DAV membership number must be one of the section's and start with %(prefix)s."
        ) % {"prefix": prefix}
    elif number == prefix.strip():
        message = _("Please enter the complete DAV membership number.")
    else:
        return number
    raise ValidationError({"dav_badge_no": [message]})


def needs_confirmation(number, previous):
    """Whether the office should confirm ``number``, saved over ``previous``."""
    return bool(number) and number != previous


def request_confirmation(member):
    """Ask the section's office to confirm the member's number, if one is configured.

    The mail goes out once the transaction commits, so a save that is rolled
    back mails nobody.
    """
    recipient = settings.SEKTION_DAV_CONFIRMATION_MAIL
    if not recipient:
        return
    days = settings.SEKTION_DAV_CONFIRMATION_DAYS
    member.dav_confirmation_key = uuid.uuid4().hex
    member.dav_confirmation_key_expire = timezone.now() + timedelta(days=days)
    member.save(update_fields=["dav_confirmation_key", "dav_confirmation_key_expire"])
    subject = _("Please confirm the DAV membership of %(name)s") % {"name": member.name}
    text = settings.DAV_CONFIRMATION_REQUEST_TEXT.format(
        name=member.name,
        number=member.dav_badge_no,
        link=flow_link("/dav/bestaetigen", member.dav_confirmation_key),
        days=days,
    )
    transaction.on_commit(
        lambda: send_mail(subject, text, settings.DEFAULT_SENDING_MAIL, recipient)
    )
    audit.event("member.dav_confirmation_requested", obj=member)


def confirmation_member(key):
    """The member a confirmation link was sent for.

    An unknown key is ``404``; so is the key of a number that has changed since,
    as the change drops it. An expired one is refused (``422``).
    """
    if is_blank_key(key):
        raise Http404("No confirmation matches the given key.")
    member = Member.all_objects.filter(dav_confirmation_key=key).first()
    if member is None:
        raise Http404("No confirmation matches the given key.")
    if timezone.now() >= member.dav_confirmation_key_expire:
        raise ValidationError(_("This confirmation link has expired."))
    return member


def confirm(member):
    """Mark the member's number as confirmed. Returns whether it was not already."""
    if member.dav_badge_confirmed_date is not None:
        return False
    member.dav_badge_confirmed_date = timezone.localdate()
    member.save(update_fields=["dav_badge_confirmed_date"])
    audit.event("member.dav_membership_confirmed", obj=member)
    return True
