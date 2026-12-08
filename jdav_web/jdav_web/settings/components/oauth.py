# ruff: noqa F821

# The frontend is a public client, so PKCE is what keeps its authorization code
# useless to anyone who intercepts it. Scoped to that one client id rather than
# set globally: this provider also serves confidential third-party applications
# registered through /o/applications/, and requiring PKCE of them would refuse
# every authorization request they already make. django-oauth-toolkit calls this
# with the client id and expects a bool (see OAuth2Validator.is_pkce_required).
FRONTEND_OAUTH_CLIENT_ID = get_var("oauth", "frontend_client_id", default="kompass-frontend-dev")


def _pkce_required(client_id):
    return client_id == FRONTEND_OAUTH_CLIENT_ID


# The toolkit's models are swappable; the migration autodetector reads this
# setting as soon as a model refers to the access token (logindata's personal
# access tokens do), and the toolkit only defaults it inside its own settings.
OAUTH2_PROVIDER_ACCESS_TOKEN_MODEL = "oauth2_provider.AccessToken"

# The scope a third-party application asks for to use the REST API in its user's
# name. A token of any other application without it is refused by the API (see
# ``contrib.api.auth``): signing in somewhere with Kompass is no licence to act
# there as that user. Never granted unasked, so not among the default scopes.
KOMPASS_API_SCOPE = "kompass-api"

# How long a refresh token is good for without being used. Each refresh issues a
# new one, so an application in use keeps going; one left alone for longer has to
# send its user through the sign-in again. ``cleartokens`` (run daily, see
# ``logindata.tasks``) deletes the expired ones.
REFRESH_TOKEN_EXPIRE_DAYS = int(get_var("oauth", "refresh_token_expire_days", default=14))

OAUTH2_PROVIDER = {
    "OIDC_ENABLED": True,
    "PKCE_REQUIRED": _pkce_required,
    "OAUTH2_SERVER_CLASS": "logindata.oauth.Server",
    "OAUTH2_VALIDATOR_CLASS": "logindata.oauth.CustomOAuth2Validator",
    "OIDC_RSA_PRIVATE_KEY": get_var("oauth", "oidc_rsa_private_key", default=""),
    "SCOPES": {
        "openid": "OpenID Connect scope",
        "profile": "profile scope",
        "email": "email scope",
        KOMPASS_API_SCOPE: "Use Kompass in your name, with all your rights",
    },
    "DEFAULT_SCOPES": ["openid", "profile", "email"],
    "REFRESH_TOKEN_EXPIRE_SECONDS": REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60,
    # A refresh token used a second time is a stolen one (or the copy the thief
    # used first): every token descended from the same sign-in ends.
    "REFRESH_TOKEN_REUSE_PROTECTION": True,
}
