"""Rate limits of the REST API, keyed by ``contrib.ratelimit.client_ip``.

django-ninja's own throttles take the client from the raw ``X-Forwarded-For``
unless configured otherwise, and their rate from the moment they are created.
These read both from the settings on every request.

An operation's ``throttle`` replaces the API's rather than adding to it, so the
scoped lists below repeat the defaults.
"""

from functools import wraps

from django.conf import settings
from django.http import HttpResponse
from django.utils.translation import gettext as _
from ninja.throttling import AnonRateThrottle
from ninja.throttling import AuthRateThrottle
from ninja.throttling import SimpleRateThrottle

from ..ratelimit import client_ip


class _SettingsRate:
    def __init__(self, setting):
        self.setting = setting

    def allow_request(self, request):
        self.rate = getattr(settings, self.setting)
        self.num_requests, self.duration = self.parse_rate(self.rate)
        return super().allow_request(request)

    def get_ident(self, request):
        return client_ip(request)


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


DEFAULT_THROTTLES = [
    AnonThrottle("API_ANON_THROTTLE_RATE"),
    AuthThrottle("API_AUTH_THROTTLE_RATE"),
]


PASSWORD_THROTTLE = ScopedThrottle("password", "API_PASSWORD_THROTTLE_RATE")

# Routes that check a guessable password (see settings/components/api.py).
PASSWORD_THROTTLES = [*DEFAULT_THROTTLES, PASSWORD_THROTTLE]
# Routes keyed by a secret sent by mail.
SECRET_KEY_THROTTLES = [
    *DEFAULT_THROTTLES,
    ScopedThrottle("secret_key", "API_SECRET_KEY_THROTTLE_RATE"),
]
# Forms anyone may submit.
PUBLIC_FORM_THROTTLES = [
    *DEFAULT_THROTTLES,
    ScopedThrottle("public_form", "API_PUBLIC_FORM_THROTTLE_RATE"),
]


def throttle_posts(throttle):
    """Count a plain Django view's POSTs against an API throttle.

    For the Django pages that check the same passwords as the API: sharing the
    count means neither is a way around the other's limit.
    """

    def decorator(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if request.method == "POST" and not throttle.allow_request(request):
                return HttpResponse(
                    _("Too many attempts. Please wait a while and try again."),
                    status=429,
                    content_type="text/plain; charset=utf-8",
                )
            return view(request, *args, **kwargs)

        return wrapped

    return decorator
