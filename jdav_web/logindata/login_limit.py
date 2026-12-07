"""A limit on wrong passwords at the sign-in form.

Failures are counted per username and address (an IPv6 address by its /64, see
``contrib.ratelimit.rate_key``), and separately per address for any usernames:
the first stops guessing one account's password, the second trying a few common
passwords on many accounts. Either count reaching its limit
refuses every further attempt it covers, without checking the password, until
``LOGIN_LOCKOUT_SECONDS`` have passed since the last failure. A correct password
clears its username's count, not the address's, so signing in to one's own
account does not reset the guessing on others.

Only the password form needs this. The second factor has its own lockout (see
``two_factor.claim_attempt``), a passkey cannot be guessed, and with OIDC there
is no form at all.

The counts live in the cache. Should it be unavailable, nothing is counted and
signing in keeps working.
"""

import hashlib

from contrib.ratelimit import rate_key
from django.conf import settings
from django.contrib.auth.forms import AuthenticationForm
from django.core.cache import cache
from django.core.exceptions import ValidationError

from .login_views import LOCKED


def _keys(request, username):
    address = rate_key(request)
    by_username = hashlib.sha256(f"{username.casefold()}\0{address}".encode()).hexdigest()
    by_address = hashlib.sha256(address.encode()).hexdigest()
    return (
        (f"login_failures_user_{by_username}", settings.LOGIN_FAILURE_LIMIT),
        (f"login_failures_ip_{by_address}", settings.LOGIN_FAILURE_IP_LIMIT),
    )


def locked(request, username):
    keys = _keys(request, username)
    counts = cache.get_many([key for key, _ in keys])
    return any(counts.get(key, 0) >= limit for key, limit in keys)


def record_failure(request, username):
    timeout = settings.LOGIN_LOCKOUT_SECONDS
    for key, _ in _keys(request, username):
        cache.add(key, 0, timeout)
        try:
            cache.incr(key)
        except ValueError:
            # Expired since `add`, or the cache is unavailable.
            cache.set(key, 1, timeout)
        cache.touch(key, timeout)


def record_success(request, username):
    (key, _), _by_address = _keys(request, username)
    cache.delete(key)


class LimitedAuthenticationForm(AuthenticationForm):
    error_messages = {**AuthenticationForm.error_messages, "locked": LOCKED}

    def clean(self):
        username = self.cleaned_data.get("username")
        if username is None or not self.cleaned_data.get("password"):
            # Nothing is checked without both.
            return super().clean()
        if locked(self.request, username):
            raise ValidationError(self.error_messages["locked"], code="locked")
        try:
            cleaned_data = super().clean()
        except ValidationError as error:
            if error.code == "invalid_login":
                record_failure(self.request, username)
            raise
        record_success(self.request, username)
        return cleaned_data
