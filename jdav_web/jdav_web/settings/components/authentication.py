# ruff: noqa F821
import re

# Authentication

AUTHENTICATION_BACKENDS = (
    "logindata.oidc.MyOIDCAB",
    "django.contrib.auth.backends.ModelBackend",
    "rules.permissions.ObjectPermissionBackend",
)

# OIDC configuration
OIDC_RP_CLIENT_ID = get_var("oidc", "rp_client_id", default="")
OIDC_RP_CLIENT_SECRET = get_var("oidc", "rp_client_secret", default="")
OIDC_OP_AUTHORIZATION_ENDPOINT = get_var("oidc", "op_authorization_endpoint", default="")
OIDC_OP_TOKEN_ENDPOINT = get_var("oidc", "op_token_endpoint", default="")
OIDC_OP_USER_ENDPOINT = get_var("oidc", "op_user_endpoint", default="")
OIDC_OP_JWKS_ENDPOINT = get_var("oidc", "op_jwks_endpoint", default="")

OIDC_RP_SIGN_ALGO = get_var("oidc", "rp_sign_algo", default="RS256")
OIDC_RP_SCOPES = get_var("oidc", "rp_scopes", default="openid email profile")

# The REST API authenticates by bearer token, but the frontend's same-origin
# requests carry the session cookie too. Left to `SessionRefresh`, a GET from a
# browser whose OIDC id token went stale would be answered with a redirect to
# the provider for a silent re-login, which a fetch cannot follow.
OIDC_EXEMPT_URLS = [re.compile(r"^/api/")]

OIDC_CLAIM_USERNAME = get_var("oidc", "claim_username", default="username")
OIDC_GROUP_STAFF = get_var("oidc", "group_staff", default="staff")
OIDC_GROUP_SUPERUSER = get_var("oidc", "group_superuser", default="superuser")
# Logins are matched to users by the provider's `sub` claim. With this set, the
# first login of a subject takes over an unlinked local user whose name equals
# the username claim; only safe while users cannot choose that claim.
OIDC_LINK_EXISTING_BY_USERNAME = get_var("oidc", "link_existing_by_username", default=False)

# Where a sign-in without a `next` page ends up. Relative on purpose: on the main
# domain, which the frontend serves, `/kompass` is the frontend's administration;
# on the hostname the old administration keeps until 3.0, it is that one. Each
# continues on the host the session was just started on.
LOGIN_REDIRECT_URL = "/kompass"
LOGOUT_REDIRECT_URL = "/"

# Where anything `@login_required` sends an anonymous visitor — including the
# OAuth2 authorization endpoint the frontend starts its login at. With OIDC the
# provider handles it; without, Django's own form at `/accounts/login/` does.
# Not the admin's login page: that one lives under `/kompass`, which the
# frontend's own router owns on its domain.
LOGIN_URL = (
    "/oidc/authenticate/" if get_var("oidc", "enabled", default=False) else "/accounts/login/"
)

# The sign-in form refuses to check a password after this many wrong ones for
# the same username from the same address, or after the larger number from one
# address for any usernames, until the lockout has passed without another
# attempt (see logindata.login_limit). Addresses as for the API rate limits.
LOGIN_FAILURE_LIMIT = get_var("django", "login_failure_limit", default=5)
LOGIN_FAILURE_IP_LIMIT = get_var("django", "login_failure_ip_limit", default=30)
LOGIN_LOCKOUT_SECONDS = get_var("django", "login_lockout_seconds", default=15 * 60)

# Password validation
# https://docs.djangoproject.com/en/1.10/ref/settings/#auth-password-validators

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]
