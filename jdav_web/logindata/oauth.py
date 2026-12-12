"""
This file contains code for using the Kompass as an OAuth2 provider. For the reverse
direction see `jdav_web/logindata/oidc.py`.
"""

from datetime import timedelta

from django.utils import timezone
from oauth2_provider.models import get_refresh_token_model
from oauth2_provider.oauth2_validators import OAuth2Validator
from oauth2_provider.settings import oauth2_settings
from oauthlib import openid as oidc


class Server(oidc.Server):
    """The provider's endpoints, without the resource owner password grant.

    That grant swaps a username and password for a token straight away: past
    the second factor, past the throttled sign-in form and, where one is
    configured, past the OIDC identity provider. The frontend signs in with the
    authorization code and PKCE, and so does any other application. A request
    for it is answered ``unsupported_grant_type``, whatever its client.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        del self._grant_types["password"]


class CustomOAuth2Validator(OAuth2Validator):
    # Set `oidc_claim_scope = None` to ignore scopes that limit which claims to return,
    # otherwise the OIDC standard scopes are used.

    def validate_refresh_token(self, refresh_token, client, request, *args, **kwargs):
        """Refuse a refresh token older than ``REFRESH_TOKEN_EXPIRE_SECONDS``, or of an inactive user.

        The toolkit only deletes such a token (``cleartokens``); until then it
        would still be exchanged for a new one. Each refresh issues a fresh
        refresh token, so this ends an application left unused that long.
        """
        lifetime = timedelta(seconds=oauth2_settings.REFRESH_TOKEN_EXPIRE_SECONDS)
        expired = get_refresh_token_model().objects.filter(
            token=refresh_token, created__lte=timezone.now() - lifetime
        )
        if expired.exists():
            return False
        if not super().validate_refresh_token(refresh_token, client, request, *args, **kwargs):
            return False
        # A deactivated account gets no new token, as the API takes none of it.
        return request.user.is_active

    def get_additional_claims(self, request):
        if request.user.member:
            context = {"email": request.user.member.email}
        else:
            context = {}
        return dict(context, preferred_username=request.user.username)
