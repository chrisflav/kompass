"""A member's DAV membership number: its format, that it is one of the
section's, and the office's confirmation of it.

A new or changed number must have the form ``NNN/NN/NNNNNN`` (section,
local group, member). ``[section] dav_number_prefix`` is the start every
number of the section has (e.g. ``114/``), and a new or changed number must
start with it too, unless the member is a guest from another section
(``Member.dav_other_section``). A number a member already has is left alone,
so the members imported before these checks keep saving.

``[section] dav_confirmation_mail`` is the office that confirms the numbers.
Once a day it gets one mail listing every number that is unconfirmed and not
listed before, each with a link carrying a random key stored on the member.
The key expires after ``dav_confirmation_days``. ``Member.save`` drops it,
together with the confirmation and the note that the number was listed, when
the number changes, so a new number is listed again. Whoever may edit the
member can also confirm the number, or take a confirmation back, on the
member's page.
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
from django.utils.translation import ngettext
from mailer.mailutils import flow_link
from mailer.mailutils import send as send_mail

from .models import is_blank_key
from .models import Member

#: A complete number: the section's, the local group's and the member's part.
PATTERN = re.compile(r"\d{3}/\d{2}/\d{6}")


def prefilled(number):
    """``number``, or the section's prefix for a member who has none yet."""
    return number or settings.SEKTION_DAV_NUMBER_PREFIX


def normalise(number):
    """``number`` without surrounding blanks and without blanks around ``/``."""
    return re.sub(r"\s*/\s*", "/", (number or "").strip())


def changed(number, previous):
    """Whether ``number`` differs from ``previous``, once both are normalised."""
    return normalise(number) != normalise(previous)


def clean_number(number, previous="", other_section=False):
    """The number to store when ``number`` is entered over ``previous``.

    A new or changed number is normalised, must have the form
    ``NNN/NN/NNNNNN`` and, unless the member is from ``other_section``, be one
    of the section's. The number the member already has is kept as it is,
    whatever its format, and so is an empty one: the field may be blank, and
    the forms that need it say so themselves.
    """
    if not changed(number, previous):
        return previous
    number = normalise(number)
    if not number:
        return number
    prefix = settings.SEKTION_DAV_NUMBER_PREFIX
    if prefix and not other_section and not number.startswith(prefix):
        message = _(
            "The DAV membership number must be one of the section's and start with %(prefix)s."
        ) % {"prefix": prefix}
    elif not PATTERN.fullmatch(number):
        message = _("The DAV membership number must have the form 123/45/678901.")
    else:
        return number
    raise ValidationError({"dav_badge_no": [message]})


def pending():
    """The members whose number the office has not confirmed and not been asked about."""
    return (
        Member.all_objects.exclude(dav_badge_no="")
        .filter(
            dav_badge_confirmed_date__isnull=True,
            dav_confirmation_requested__isnull=True,
            dav_other_section=False,
        )
        .order_by("lastname", "prename", "pk")
    )


def send_digest():
    """Mail the office the numbers to confirm, each with its own link, in one mail.

    Each member is listed once: the listing is noted on the member, and only a
    new number is listed again. The mail goes out once the transaction commits,
    so a run that is rolled back mails nobody and notes nothing. Returns the
    number of members listed; nothing is done without an office.
    """
    recipient = settings.SEKTION_DAV_CONFIRMATION_MAIL
    if not recipient:
        return 0
    days = settings.SEKTION_DAV_CONFIRMATION_DAYS
    now = timezone.now()
    entries = []
    with transaction.atomic():
        members = list(pending().select_for_update())
        for member in members:
            member.dav_confirmation_key = uuid.uuid4().hex
            member.dav_confirmation_key_expire = now + timedelta(days=days)
            member.dav_confirmation_requested = now
            member.save(
                update_fields=[
                    "dav_confirmation_key",
                    "dav_confirmation_key_expire",
                    "dav_confirmation_requested",
                ]
            )
            audit.event("member.dav_confirmation_requested", obj=member)
            entries.append(
                "{}, {}\n{}".format(
                    member.name,
                    member.dav_badge_no,
                    flow_link("/dav/bestaetigen", member.dav_confirmation_key),
                )
            )
        if not members:
            return 0
        subject = ngettext(
            "Please confirm %(count)d DAV membership",
            "Please confirm %(count)d DAV memberships",
            len(members),
        ) % {"count": len(members)}
        text = settings.DAV_CONFIRMATION_DIGEST_TEXT.format(
            members="\n\n".join(entries), count=len(members), days=days
        )
        transaction.on_commit(
            lambda: send_mail(subject, text, settings.DEFAULT_SENDING_MAIL, recipient)
        )
    return len(members)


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


def unconfirm(member):
    """Take the confirmation of the member's number back. Returns whether there was one.

    The office is not asked again; entering a new number asks it.
    """
    if member.dav_badge_confirmed_date is None:
        return False
    member.dav_badge_confirmed_date = None
    member.save(update_fields=["dav_badge_confirmed_date"])
    audit.event("member.dav_membership_unconfirmed", obj=member)
    return True
