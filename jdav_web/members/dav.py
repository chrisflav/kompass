"""A member's DAV membership number: that it is one of the section's, and the
office's confirmation of it.

``[section] dav_number_prefix`` is the start every number of the section has
(e.g. ``114/``). A number entered or changed must start with it; a number a
member already has is left alone, so the members imported before the setting
keep saving. ``[section] dav_confirmation_mail`` is the office that confirms a
new number: it gets a mail with a signed link that expires after
``dav_confirmation_days``, and the link is only good for the number it was sent
for.
"""

from datetime import timedelta

import audit
from django.conf import settings
from django.core import signing
from django.core.exceptions import ValidationError
from django.http import Http404
from django.utils import timezone
from django.utils.translation import gettext as _
from mailer.mailutils import flow_link
from mailer.mailutils import send as send_mail

from .models import Member

CONFIRMATION_SALT = "members.dav_badge_confirmation"


def prefilled(number):
    """``number``, or the section's prefix for a member who has none yet."""
    return number or settings.SEKTION_DAV_NUMBER_PREFIX


def changed(number, previous):
    """Whether ``number`` differs from ``previous``, ignoring surrounding blanks."""
    return (number or "").strip() != (previous or "").strip()


def check_number(number, previous=""):
    """Refuse a new or changed number that is not one of the section's.

    The number the member already has passes as it is, and so does an empty
    one: the field may be blank, and the forms that need it say so themselves.
    """
    prefix = settings.SEKTION_DAV_NUMBER_PREFIX
    number = (number or "").strip()
    if not prefix or not number or not changed(number, previous):
        return
    if not number.startswith(prefix):
        message = _(
            "The DAV membership number must be one of the section's and start with %(prefix)s."
        ) % {"prefix": prefix}
    elif number == prefix.strip():
        message = _("Please enter the complete DAV membership number.")
    else:
        return
    raise ValidationError({"dav_badge_no": [message]})


def unconfirm_if_changed(member, number, previous):
    """Before saving ``number`` over ``previous``: a changed number is no longer confirmed.

    Returns whether the office should be asked to confirm the new number, once
    it is saved.
    """
    if not changed(number, previous):
        return False
    member.dav_badge_confirmed_date = None
    return bool((number or "").strip())


def request_confirmation(member):
    """Ask the section's office to confirm the member's number, if one is configured."""
    recipient = settings.SEKTION_DAV_CONFIRMATION_MAIL
    if not recipient:
        return
    key = signing.dumps([member.pk, member.dav_badge_no], salt=CONFIRMATION_SALT)
    send_mail(
        _("Please confirm the DAV membership of %(name)s") % {"name": member.name},
        settings.DAV_CONFIRMATION_REQUEST_TEXT.format(
            name=member.name,
            number=member.dav_badge_no,
            link=flow_link("/dav/bestaetigen", key),
            days=settings.SEKTION_DAV_CONFIRMATION_DAYS,
        ),
        settings.DEFAULT_SENDING_MAIL,
        recipient,
    )
    audit.event("member.dav_confirmation_requested", obj=member)


def confirmation_member(key):
    """The member a confirmation link was sent for.

    A key that was not signed by us is unknown (``404``). An expired one, or
    one for a number the member no longer has, is refused (``422``).
    """
    try:
        pk, number = signing.loads(
            key,
            salt=CONFIRMATION_SALT,
            max_age=timedelta(days=settings.SEKTION_DAV_CONFIRMATION_DAYS),
        )
    except signing.SignatureExpired:
        raise ValidationError(_("This confirmation link has expired."))
    except signing.BadSignature:
        raise Http404("No confirmation matches the given key.")
    member = Member.all_objects.filter(pk=pk).first()
    if member is None or member.dav_badge_no != number:
        raise ValidationError(
            _("The DAV membership number has changed since, so this link is no longer valid.")
        )
    return member


def confirm(member):
    """Mark the member's number as confirmed. Returns whether it was not already."""
    if member.dav_badge_confirmed_date is not None:
        return False
    member.dav_badge_confirmed_date = timezone.localdate()
    member.save(update_fields=["dav_badge_confirmed_date"])
    audit.event("member.dav_membership_confirmed", obj=member)
    return True
