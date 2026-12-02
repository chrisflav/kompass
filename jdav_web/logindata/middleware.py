"""Ending the sessions of accounts that must set up a second factor first.

A session opened before a second factor became mandatory for its account (or
before an administrator reset its factors) would otherwise stay usable, in the
classic admin and at ``/o/authorize/``, which would hand the frontend new
tokens. Such a session is ended, and a page asked for goes to the login, which
leads to the forced setup. The API is left to its token check
(``contrib.api.auth``); the sign-in pages themselves and sign-out are left
alone, so nothing loops. Where OIDC signs users in, nothing is mandatory and
this does nothing.
"""

from django.conf import settings
from django.contrib.auth import logout
from django.contrib.auth.views import redirect_to_login

from . import two_factor

# The sign-in flow, and signing out (the admin's and Django's).
EXEMPT_URL_NAMES = {
    "login",
    "login-two-factor",
    "login-two-factor-options",
    "login-two-factor-setup",
    "login-two-factor-setup-options",
    "login-passkey",
    "login-passkey-options",
    "logout",
}


class TwoFactorSetupMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        if request.path.startswith(("/api/", settings.STATIC_URL)):
            return None
        if request.resolver_match.url_name in EXEMPT_URL_NAMES:
            return None
        user = request.user
        if not user.is_authenticated or not two_factor.needs_setup(user):
            return None
        logout(request)
        return redirect_to_login(request.get_full_path(), settings.LOGIN_URL)
