"""Public (unauthenticated) mailer endpoints.

Mirrors the former :func:`mailer.views.unsubscribe`: a newsletter recipient unsubscribes by
following an emailed link carrying their per-member ``unsubscribe_key``. The
legacy view verifies *and* consumes the key in a single GET; the API splits this
into a non-destructive verify (GET) and the destructive confirm (POST) so a
client can present a confirmation screen first.

Someone who has no such link (the ``List-Unsubscribe`` header of every mail
carries none) asks for one by address: ``POST /unsubscribe/request`` mails it
to a member with that address, and answers the same whether or not there is
one, so it tells nobody who is a member. A member is sent at most one such
mail an hour (``Member.may_request_unsubscribe_link``).

Every route takes ``auth=None`` — the caller is an email recipient with no
Kompass account — and the secret key is validated manually, exactly as the view
does (matching ``unsubscribe_key`` and honoring the ``unsubscribe_expire``
deadline).
"""

from contrib.api.throttling import PUBLIC_FORM_THROTTLES
from contrib.api.throttling import SECRET_KEY_THROTTLES
from django.conf import settings
from django.core.exceptions import ValidationError
from django.http import Http404
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from members.models import is_blank_key
from members.models import Member
from ninja import Router

from ..mailutils import get_unsubscribe_link
from ..mailutils import send as send_mail
from .schemas import UnsubscribeIn
from .schemas import UnsubscribeInfo
from .schemas import UnsubscribeRequestIn
from .schemas import UnsubscribeRequestOut

router = Router()


def _member_for_unsubscribe_key(key):
    """Return the member for a valid, unexpired ``unsubscribe_key`` or raise 404.

    Mirrors the guard in the former ``mailer.views.unsubscribe``. An empty or whitespace
    key is rejected outright: the field default is ``""``, so it must never
    resolve a member.
    """
    if is_blank_key(key):
        raise Http404(_("Can't verify this link. Try again!"))
    try:
        member = Member.objects.get(unsubscribe_key=key)
    except (Member.DoesNotExist, Member.MultipleObjectsReturned):
        raise Http404(_("Can't verify this link. Try again!"))
    if timezone.now() >= member.unsubscribe_expire:
        raise Http404(_("Can't verify this link. Try again!"))
    return member


@router.get("/unsubscribe", auth=None, response=UnsubscribeInfo, throttle=SECRET_KEY_THROTTLES)
def verify_unsubscribe_key(request, key: str):
    """Verify an unsubscribe key without consuming it (non-destructive)."""
    return _member_for_unsubscribe_key(key)


@router.post("/unsubscribe", auth=None, response=UnsubscribeInfo, throttle=SECRET_KEY_THROTTLES)
def confirm_unsubscribe(request, payload: UnsubscribeIn):
    """Unsubscribe the member behind the key from the newsletter.

    Delegates to ``Member.unsubscribe`` (which clears the newsletter flag for
    every member sharing the address and invalidates the key), never
    reimplementing the unsubscribe logic here.
    """
    member = _member_for_unsubscribe_key(payload.key)
    if not member.unsubscribe(payload.key):  # pragma: no cover
        # Belt and braces: `_member_for_unsubscribe_key` has already matched the
        # key and checked its expiry, which is everything `unsubscribe` tests,
        # so there is no input that reaches here. Kept so the two cannot drift.
        raise Http404(_("Can't verify this link. Try again!"))
    return member


def send_unsubscribe_link(email):
    """Mail an unsubscribe link to the member with ``email``, if there is one.

    Nothing tells the caller whether there was: the answer to a request must
    not reveal who is a member. A member who was sent a link within the last
    hour is sent none, so nobody can flood a member's inbox through this.
    """
    member = Member.objects.filter(email=email).first()
    if member is None or not member.may_request_unsubscribe_link():
        return
    send_mail(
        _("Unsubscription confirmation"),
        settings.UNSUBSCRIBE_CONFIRMATION_TEXT.format(link=get_unsubscribe_link(member)),
        settings.DEFAULT_SENDING_MAIL,
        member.email,
    )


@router.post(
    "/unsubscribe/request",
    auth=None,
    response=UnsubscribeRequestOut,
    throttle=PUBLIC_FORM_THROTTLES,
)
def request_unsubscribe_link(request, payload: UnsubscribeRequestIn):
    """Mail an unsubscribe link to ``email``, answering the same either way."""
    email = payload.email.strip()
    if not email:
        raise ValidationError({"email": [_("Please fill in every field")]})
    send_unsubscribe_link(email)
    return {"email": email}
