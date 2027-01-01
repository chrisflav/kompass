"""Authentication for the REST API.

Primary mechanism is a bearer token issued by the project's own OAuth2/OIDC
provider (``django-oauth-toolkit``, mounted at ``/o/``). This reuses the
existing identity infrastructure — no new token system is introduced.

A personal access token (``logindata.PersonalAccessToken``) is such a token too,
created from the web interface rather than by an OAuth flow. One marked read
only is refused for anything but reading.

Only tokens meant for the API are accepted (see :func:`is_api_token`): the
frontend's own, personal access tokens, and those of a third-party application
that asked for the ``kompass-api`` scope and got the user's consent (which an
application with ``skip_authorization`` does not ask for). A token another
application obtained to learn who its user is (``openid profile``) is unusable
here, as if unknown.

No token of an account that must use a second factor and has none yet is
accepted (403), whenever it was issued: the account sets one up at its next
sign-in first (see ``logindata.two_factor.needs_setup``). The one exception is
:func:`optional_bearer`, that is ``POST /api/feedback``, which anyone may use
without an account: there such a token still names the sender.

Only an account with *Kompass access* (``is_staff``) may use the API with its
token, as only such an account could enter the Django admin
(``AdminSite.has_permission``). Anyone else is refused (403) with
:data:`NO_ACCESS`, whatever rights their groups grant. The one exception is
signing out (``OAuth2Bearer(allow_without_access=True)``), which the frontend's
"no access" screen needs. Routes without authentication (``auth=None``) and
:func:`optional_bearer` are not affected.

An *anonymised* personal access token (``PersonalAccessToken.anonymised``) is
for an agent that must never see personal data. It may only read (``GET`` or
``HEAD``), and only :class:`AnonymisedBearer`, which the ``/api/anonymised/``
router alone uses, accepts it: every other bearer refuses it, so a route opts
in rather than having to opt out. See the development manual's "Anonymised
access tokens".
"""

from django.conf import settings
from django.utils.translation import gettext_lazy as _
from logindata import two_factor
from ninja.security import HttpBearer
from oauth2_provider.models import get_access_token_model

from .perms import Forbidden

SAFE_METHODS = ("GET", "HEAD", "OPTIONS")
#: What an anonymised token may do; stricter than :data:`SAFE_METHODS`.
READ_METHODS = ("GET", "HEAD")

SETUP_REQUIRED = _(
    "Two-factor authentication is mandatory for your account. "
    "Please sign out and sign in again to set it up."
)

NO_ACCESS = _(
    "Your account has no access to Kompass. "
    "If you think it should, please contact the administration."
)

#: The ``code`` of the 403 answering a token whose account has no Kompass access,
#: so that the frontend can tell it from any other refusal.
NO_ACCESS_CODE = "no_access"

ANONYMISED_READ_ONLY = _("Anonymised access tokens may only read.")
ANONYMISED_READ_ONLY_CODE = "anonymised_read_only"

ANONYMISED_ONLY = _(
    "Anonymised access tokens may only be used for the anonymised tables (/api/anonymised/)."
)
ANONYMISED_ONLY_CODE = "anonymised_token"

ANONYMISED_DISABLED = _("Anonymised access is switched off.")
ANONYMISED_DISABLED_CODE = "anonymised_disabled"

ANONYMISED_APPLICATION = _(
    "Only personal access tokens and the signed-in web interface may read the anonymised tables."
)
ANONYMISED_APPLICATION_CODE = "anonymised_application"


def has_kompass_access(user):
    """Whether ``user`` may use Kompass: an active account holding ``kompass.use``,
    which the base role grants to every account with ``is_staff``. A superuser
    without it may not, as before."""
    from access.policy import can

    return user.is_active and can(user, "kompass.use")


def is_api_token(access_token):
    """Whether ``access_token`` was issued for using the API.

    The frontend's own tokens and personal access tokens are; a token of any
    other application only with the ``kompass-api`` scope, which its user
    granted it explicitly.
    """
    if getattr(access_token, "personal", None) is not None:
        return True
    application = access_token.application
    if application is not None and application.client_id == settings.FRONTEND_OAUTH_CLIENT_ID:
        return True
    return access_token.allow_scopes([settings.KOMPASS_API_SCOPE])


def user_for_token(
    token, request=None, allow_setup_pending=False, require_access=False, allow_anonymised=False
):
    """Resolve a bearer token to its user, or ``None`` if it is unusable.

    A token of a deactivated account is unusable, whatever its expiry, and so
    is one not issued for the API (see :func:`is_api_token`). With
    ``require_access``, one of an account without Kompass access is refused
    (403) with :data:`NO_ACCESS`; this comes first, as such an account has no
    use for a second factor in Kompass. One of an account that must set up a
    second factor first is refused (403), unless ``allow_setup_pending``.

    An anonymised personal token is refused (403) for any method but ``GET``
    and ``HEAD``, and, unless ``allow_anonymised``, whatever the method and
    also without a ``request``: no caller that did not ask for one gets its
    user. With ``request``, the token is recorded on it as
    ``request.access_token`` (and a personal one as ``request.personal_token``),
    and a read-only personal token is refused (403) for any method that is not
    safe.
    """
    AccessToken = get_access_token_model()
    try:
        access_token = AccessToken.objects.select_related("user", "personal", "application").get(
            token=token
        )
    except AccessToken.DoesNotExist:
        return None
    user = access_token.user
    # A client-credentials token has no user to act as.
    if not access_token.is_valid() or user is None or not user.is_active:
        return None
    if not is_api_token(access_token):
        return None
    if require_access and not has_kompass_access(user):
        raise Forbidden(NO_ACCESS, code=NO_ACCESS_CODE)
    if not allow_setup_pending and two_factor.needs_setup(user):
        raise Forbidden(SETUP_REQUIRED)
    personal = getattr(access_token, "personal", None)
    if personal is not None and personal.anonymised:
        if request is not None and request.method not in READ_METHODS:
            raise Forbidden(ANONYMISED_READ_ONLY, code=ANONYMISED_READ_ONLY_CODE)
        if not allow_anonymised:
            raise Forbidden(ANONYMISED_ONLY, code=ANONYMISED_ONLY_CODE)
    if request is not None:
        if personal is not None and personal.read_only and request.method not in SAFE_METHODS:
            raise Forbidden(_("This access token may only read."))
        request.access_token = access_token
        request.personal_token = personal
    return user


class OAuth2Bearer(HttpBearer):
    """Validate an OAuth2 access token and bind ``request.user``.

    The token's account must have Kompass access (see :func:`has_kompass_access`),
    or the request is refused (403) with :data:`NO_ACCESS`.

    ``allow_setup_pending`` accepts the token of an account that still has to
    set up a mandatory second factor, and ``allow_without_access`` that of an
    account without Kompass access; both for signing out only.
    """

    #: Whether an anonymised personal token is accepted; only by :class:`AnonymisedBearer`.
    allow_anonymised = False

    def __init__(self, allow_setup_pending=False, allow_without_access=False):
        super().__init__()
        self.allow_setup_pending = allow_setup_pending
        self.allow_without_access = allow_without_access

    def authenticate(self, request, token):
        user = user_for_token(
            token,
            request,
            allow_setup_pending=self.allow_setup_pending,
            require_access=not self.allow_without_access,
            allow_anonymised=self.allow_anonymised,
        )
        if user is None:
            return None
        self.check(request)
        # Bind the authenticated user so downstream permission checks
        # (user.has_perm, user.member) resolve against the token's user.
        request.user = user
        return user

    def check(self, request):
        """Refuse (403) a resolved token the route does not take; every one passes here."""


class AnonymisedBearer(OAuth2Bearer):
    """The bearer of ``/api/anonymised/``: also accepts an anonymised personal token.

    Every token is refused (403) while ``API_ANONYMISED_ENABLED`` is off. The
    other credentials accepted are an ordinary personal token and the web
    interface's own sign-in, so that an owner can see what an agent would. A
    third-party application's token is refused, even with the ``kompass-api``
    scope: the user consented to that application using Kompass on their
    behalf, not to it reading the tables meant for agents.
    """

    allow_anonymised = True

    def check(self, request):
        if not settings.API_ANONYMISED_ENABLED:
            raise Forbidden(ANONYMISED_DISABLED, code=ANONYMISED_DISABLED_CODE)
        access_token = request.access_token
        application = access_token.application
        if request.personal_token is None and (
            application is None or application.client_id != settings.FRONTEND_OAUTH_CLIENT_ID
        ):
            raise Forbidden(ANONYMISED_APPLICATION, code=ANONYMISED_APPLICATION_CODE)


def optional_bearer(request):
    """Auth that binds a bearer token's user when there is one, but never rejects.

    For endpoints open to everyone that still want to know who is calling — the
    feedback form is reachable from the public website and from inside Kompass,
    and the same submission should be attributed when the sender is signed in.
    ``auth=None`` cannot do this: it skips authentication entirely, leaving
    ``request.user`` anonymous even when a valid token was sent.

    The one exception is a read-only personal access token sent to write: it
    is refused like anywhere else rather than quietly treated as anonymous,
    and so is an anonymised one, which may write nowhere. An
    account that still has to set up a mandatory second factor is accepted:
    refusing it would cost its note, which anyone may send without an account.
    """
    header = request.headers.get("Authorization", "")
    scheme, _sep, token = header.partition(" ")
    if scheme.lower() == "bearer" and token.strip():
        user = user_for_token(token.strip(), request, allow_setup_pending=True)
        if user is not None:
            request.user = user
    # Truthy: the request is always allowed through.
    return True
