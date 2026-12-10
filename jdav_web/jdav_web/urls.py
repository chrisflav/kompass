"""jdav_web URL Configuration

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/1.10/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  url(r'^$', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  url(r'^$', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.conf.urls import url, include
    2. Add a URL to urlpatterns:  url(r'^blog/', include('blog.urls'))
"""

import warnings

from django.conf import settings
from django.conf.urls.i18n import i18n_patterns
from django.contrib import admin
from django.contrib.admin.views.decorators import staff_member_required
from django.urls import include
from django.urls import path
from django.urls import re_path
from django.utils.deprecation import RemovedInDjango60Warning
from django.utils.translation import gettext_lazy as _
from django.views.generic.base import RedirectView
from logindata import login_views
from markdownx.views import MarkdownifyView
from oauth2_provider import urls as oauth2_urls
from oauth2_provider import views as oauth2_views

from .api import api
from .views import BuiltinLoginView
from .views import frontend_needs_kompass_access
from .views import MarkdownxImageUploadView
from .views import media_access
from .views import superuser_only

# django-jet's bookmark form is a ModelForm over a URLField, built when its
# urlconf is imported, and cannot be given `assume_scheme`; Django warns that
# the default scheme changes to https in 6.0. FORMS_URLFIELD_ASSUME_HTTPS would
# only trade that for its own deprecation warning, so the import is silenced
# here, for that message alone. Kompass' own URL fields pass `assume_scheme`.
with warnings.catch_warnings():
    warnings.filterwarnings(
        "ignore",
        message="The default scheme will be changed",
        category=RemovedInDjango60Warning,
    )
    import jet.urls  # noqa: F401

admin.site.index_title = _("Startpage")
admin.site.site_header = "Kompass"
# "View site": the public site is the frontend's, also from the old
# administration's own hostname.
admin.site.site_url = settings.FRONTEND_BASE_URL or "/"

urlpatterns = []


# django-oauth-toolkit's urlconf, with its application management views
# (`applications/...`) restricted to superusers: registering a client decides
# which grants and redirect URIs this provider honours. The frontend's own
# client is created by `manage.py ensure_frontend_oauth_app`. The authorization
# endpoint refuses to sign an account without Kompass access in to that client.
# Everything else, including `authorized_tokens/` (which only lists the caller's
# own tokens), is kept as the toolkit ships it.
def _guarded(p):
    pattern = str(p.pattern)
    if pattern.startswith("applications/"):
        return path(pattern, superuser_only(p.callback), name=p.name)
    if pattern == "authorize/":
        return path(pattern, frontend_needs_kompass_access(p.callback), name=p.name)
    return p


oauth2_urlpatterns = [_guarded(p) for p in oauth2_urls.urlpatterns]

# The REST API is mounted outside i18n_patterns and before the startpage
# catch-all, so it is shadowed by neither a language prefix (a locale redirect
# would turn a POST into a GET) nor the "^" include.
urlpatterns += [
    path("api/", api.urls),
]

# The sign-in page `/o/authorize/` sends an anonymous visitor to where there is
# no identity provider; `BuiltinLoginView` answers 404 where there is one. Kept
# outside i18n_patterns, because the frontend reaches it through its own domain,
# where a locale redirect would land on that app's router instead of here.
urlpatterns += [
    path("accounts/login/", BuiltinLoginView.as_view(), name="login"),
    # The second step after the password, and the passwordless login with a
    # passkey (see logindata.login_views); 404 where OIDC is configured.
    path("accounts/login/two-factor/", login_views.login_two_factor, name="login-two-factor"),
    path(
        "accounts/login/two-factor/options/",
        login_views.login_two_factor_options,
        name="login-two-factor-options",
    ),
    # Setting up a mandatory second factor before the login completes.
    path(
        "accounts/login/two-factor/setup/",
        login_views.login_two_factor_setup,
        name="login-two-factor-setup",
    ),
    path(
        "accounts/login/two-factor/setup/options/",
        login_views.login_two_factor_setup_options,
        name="login-two-factor-setup-options",
    ),
    path("accounts/login/passkey/", login_views.passkey_login, name="login-passkey"),
    path(
        "accounts/login/passkey/options/",
        login_views.passkey_options,
        name="login-passkey-options",
    ),
]

# The back-channel OAuth2 endpoints, reachable without a language prefix.
#
# `/o/` itself stays inside i18n_patterns (see below), so a request without a
# prefix is answered with a redirect to `/de/o/...`. That is harmless for the
# interactive GET views, but these three are POST-only: per the Fetch standard
# a 302 turns a POST into a GET and drops the body, so the SPA's code-for-token
# exchange arrived as a bodiless GET and came back 405. Production hides this
# behind an nginx rewrite on the frontend domain; nothing rewrites in local
# development, which left the SPA unable to finish a login at all.
#
# Registered without a name, so `reverse()` -- and with it the OIDC issuer and
# the discovery document -- keeps resolving to the prefixed URLs below.
#
# `device-authorization`, `userinfo` and `logout` take a POST too and are left
# out on purpose: nothing here uses the device flow, and the SPA deliberately
# asks for no `openid` scope, so it never calls the other two.
urlpatterns += [
    path("o/token/", oauth2_views.TokenView.as_view()),
    path("o/revoke_token/", oauth2_views.RevokeTokenView.as_view()),
    path("o/introspect/", oauth2_views.IntrospectTokenView.as_view()),
]

# The admin's own password form would be a way around the second factor (and,
# with OIDC, around the provider), so it only ever sends people to LOGIN_URL.
admin.site.login = login_views.admin_login

if settings.OIDC_ENABLED:
    urlpatterns += i18n_patterns(
        re_path(r"^oidc/", include("mozilla_django_oidc.urls")),
    )

urlpatterns += i18n_patterns(
    re_path(r"^media/(?P<path>.*)", media_access, name="media"),
    re_path(r"^kompass/?", admin.site.urls, name="kompass"),
    re_path(r"^jet/", include("jet.urls", "jet")),  # Django JET URLS
    re_path(r"^admin/?", RedirectView.as_view(url="/kompass")),
    re_path(r"^newsletter/", include("mailer.urls", namespace="mailer")),
    re_path(r"^members/", include("members.urls", namespace="members")),
    re_path(r"^login/", include("logindata.urls", namespace="logindata")),
    re_path(
        r"^LBAlpin/Programm(/)?(20)?[0-9]{0,2}",
        include("ludwigsburgalpin.urls", namespace="ludwigsburgalpin"),
    ),
    re_path(r"^_nested_admin/", include("nested_admin.urls")),
    # Stays inside i18n_patterns, where it has always been: every registered
    # OAuth2 client is configured with the language-prefixed URL, and the OIDC
    # issuer is derived from `reverse()`, so moving it would move the `iss`
    # claim and the discovery document with it. The frontend reaches it on its
    # own domain, whose nginx rewrites `/o/` onto the prefix for that host only.
    path("o/", include((oauth2_urlpatterns, oauth2_urls.app_name))),
    re_path(r"^", include("startpage.urls", namespace="startpage")),
)

# The markdown editor of the admin's startpage forms previews and uploads through
# these. Nothing else does, so they are for staff only.
urlpatterns += [
    path(
        "markdownx/upload/",
        staff_member_required(MarkdownxImageUploadView.as_view(), login_url=settings.LOGIN_URL),
        name="markdownx_upload",
    ),
    path(
        "markdownx/markdownify/",
        staff_member_required(MarkdownifyView.as_view(), login_url=settings.LOGIN_URL),
        name="markdownx_markdownify",
    ),
]

handler404 = "startpage.views.handler404"
handler500 = "startpage.views.handler500"

# TODO: django serving from MEDIA_URL should be disabled in production stage
# see
# http://stackoverflow.com/questions/5871730/need-a-minimal-django-file-upload-example
