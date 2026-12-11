"""Rate limits of the REST API, keyed by ``contrib.ratelimit.rate_key``.

django-ninja's own throttles take the client from the raw ``X-Forwarded-For``
unless configured otherwise, and their rate from the moment they are created.
They also keep a list of times in the cache, read and written back unlocked,
with the request at hand on the instance every request shares: requests at the
same time see the same list, and count once between them. These count in a
fixed window instead, with the cache's atomic ``add`` and ``incr``, and read the
rate from the settings on every request.

A fixed window lets through at most twice the rate across the turn of a window.
Should the cache be unavailable, nothing is counted and every request passes.

An operation's ``throttle`` replaces the API's rather than adding to it, so the
scoped lists below repeat the defaults.
"""

import hashlib
from functools import wraps

from django.conf import settings
from django.shortcuts import render
from ninja.throttling import AnonRateThrottle
from ninja.throttling import AuthRateThrottle
from ninja.throttling import SimpleRateThrottle

from ..ratelimit import rate_key


class _SettingsRate:
    def __init__(self, setting):
        self.setting = setting

    def get_ident(self, request):
        return rate_key(request)

    def _count_key(self, request):
        """The cache key of the current window and the limit, or ``None`` if not limited."""
        key = self.get_cache_key(request)
        if key is None:
            return None, None, None
        num_requests, duration = self.parse_rate(getattr(settings, self.setting))
        window = int(self.timer() // duration)
        # Hashed, as the address part is not necessarily fit for every cache.
        digest = hashlib.sha256(f"{key}\0{duration}\0{window}".encode()).hexdigest()
        return f"throttle_{digest}", num_requests, duration

    def _incr(self, key, duration):
        """Count a request, and return how many there are in the window so far."""
        self.cache.add(key, 0, duration)
        try:
            return self.cache.incr(key)
        except ValueError:
            # Expired since `add`, or the cache is unavailable.
            self.cache.set(key, 1, duration)
            return 1

    def allow_request(self, request):
        key, num_requests, duration = self._count_key(request)
        return key is None or self._incr(key, duration) <= num_requests

    def wait(self):
        # Nothing about the request at hand is kept on the shared instance.
        return None


class AnonThrottle(_SettingsRate, AnonRateThrottle):
    """Per address, for requests without a token."""


class AuthThrottle(_SettingsRate, AuthRateThrottle):
    """Per token, or per address for requests without one."""


class ScopedThrottle(_SettingsRate, SimpleRateThrottle):
    """Per address and scope, for every request, with or without a token."""

    def __init__(self, scope, setting):
        super().__init__(setting)
        self.scope = scope

    def get_cache_key(self, request):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}

    def record(self, request):
        """Count a request, for views that count only some (see ``throttle_posts``)."""
        key, _num_requests, duration = self._count_key(request)
        self._incr(key, duration)

    def exceeded(self, request):
        """Whether the window's count is used up, without counting this request."""
        key, num_requests, _duration = self._count_key(request)
        return (self.cache.get(key) or 0) >= num_requests


DEFAULT_THROTTLES = [
    AnonThrottle("API_ANON_THROTTLE_RATE"),
    AuthThrottle("API_AUTH_THROTTLE_RATE"),
]


PASSWORD_THROTTLE = ScopedThrottle("password", "API_PASSWORD_THROTTLE_RATE")

# Routes that check a guessable password (see settings/components/api.py).
PASSWORD_THROTTLES = [*DEFAULT_THROTTLES, PASSWORD_THROTTLE]
SECRET_KEY_THROTTLE = ScopedThrottle("secret_key", "API_SECRET_KEY_THROTTLE_RATE")
# Routes keyed by a secret sent by mail.
SECRET_KEY_THROTTLES = [*DEFAULT_THROTTLES, SECRET_KEY_THROTTLE]
# Forms anyone may submit.
PUBLIC_FORM_THROTTLE = ScopedThrottle("public_form", "API_PUBLIC_FORM_THROTTLE_RATE")
PUBLIC_FORM_THROTTLES = [*DEFAULT_THROTTLES, PUBLIC_FORM_THROTTLE]
# Routes that mail members on a leader's request (excursion invitations).
INVITATION_THROTTLE = ScopedThrottle("invitation", "API_INVITATION_THROTTLE_RATE")
INVITATION_THROTTLES = [*DEFAULT_THROTTLES, INVITATION_THROTTLE]


def too_many_requests(request):
    return render(request, "general/too_many_requests.html", status=429)


def throttle_posts(throttle, *, count=True):
    """Hold a plain Django view's POSTs to an API throttle.

    For the Django pages that check the same passwords, or do the same as the
    API: sharing the count means neither is a way around the other's limit.
    With ``count=False`` a POST is only refused once the count is used up, and
    the view counts what it wants counted with ``throttle.record(request)``.
    """

    def decorator(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if request.method == "POST":
                if count:
                    allowed = throttle.allow_request(request)
                else:
                    allowed = not throttle.exceeded(request)
                if not allowed:
                    return too_many_requests(request)
            return view(request, *args, **kwargs)

        return wrapped

    return decorator
