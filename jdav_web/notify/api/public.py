"""The opt-out link at the foot of every notification (no login).

The key is the stored ``NotificationOptOut.key`` of one member and one rule,
as the newsletter's unsubscribe key is (:mod:`mailer.api.public`). The GET
only reads, the POST opts out, or back in.
"""

from contrib.api.perms import Forbidden
from contrib.api.throttling import SECRET_KEY_THROTTLES
from django.http import Http404
from django.utils.translation import gettext_lazy as _
from members.models import is_blank_key
from ninja import Router

from ..models import NotificationOptOut
from .router import may_opt_out
from .router import set_opted_out
from .schemas import OptOutIn
from .schemas import OptOutInfo

router = Router()


def _row(key):
    row = None
    if not is_blank_key(key):
        row = NotificationOptOut.objects.select_related("rule", "member").filter(key=key).first()
    if row is None:
        raise Http404(_("Can't verify this link. Try again!"))
    return row


def _info(row):
    allowed = may_opt_out(row.rule)
    return {
        "rule": str(row.rule.label),
        "name": row.member.prename,
        "opt_out_allowed": allowed,
        "opted_out": allowed and row.opted_out,
    }


@router.get("/opt-out", auth=None, response=OptOutInfo, throttle=SECRET_KEY_THROTTLES)
def verify_opt_out_key(request, key: str):
    """The notification behind an opt-out key, changing nothing."""
    return _info(_row(key))


@router.post("/opt-out", auth=None, response=OptOutInfo, throttle=SECRET_KEY_THROTTLES)
def opt_out(request, payload: OptOutIn):
    """Opt out of the notification behind the key, or back in."""
    row = _row(payload.key)
    if not may_opt_out(row.rule):
        raise Forbidden(_("This notification cannot be opted out of."))
    return _info(set_opted_out(row.rule, row.member, payload.opted_out))
