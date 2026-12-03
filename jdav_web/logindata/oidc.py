"""
This file contains code for authenticating against an external OpenID Connect provider. For the
reverse direction see `jdav_web/logindata/oauth.py`.
"""

import logging

from django.conf import settings
from mailer.addresses import email_address_conflict
from mozilla_django_oidc.auth import OIDCAuthenticationBackend

logger = logging.getLogger(__name__)


class MyOIDCAB(OIDCAuthenticationBackend):
    """
    Customized OpenId Connect (OIDC) authentication backend. This can be used to authenticate
    against a third party OIDC provider.
    """

    def get_username(self, claims):
        """
        Extract the username from the given claims by looking for
        an entry with key OIDC_CLAIM_USERNAME.
        If the claims don't contain the username, a hash is produced.
        """
        username = claims.get(settings.OIDC_CLAIM_USERNAME)

        if username is None:
            return super().get_username(claims)

        return username

    def filter_users_by_claims(self, claims):
        """
        Return the users matching the username obtained from the claims.
        """
        username = self.get_username(claims)
        return self.UserModel.objects.filter(username=username)

    def create_user(self, claims):
        """
        Create a user from the given claims.

        The provider decides the username, so one that a forwarding address
        already uses is not refused, only logged (see ``mailer.addresses``).
        """
        user = super().create_user(claims)
        if email_address_conflict(user.username):
            logger.warning(
                "OIDC login %s uses the name of a forwarding address; "
                "mail to it reaches the forwarding address.",
                user.username,
            )
        return self.update_user(user, claims)

    def update_user(self, user, claims):
        """
        Update an existing user with the given claims.
        This sets the staff (resp. superuser) access if the claims contain the respective groups.
        """
        groups = claims.get("groups", [])

        if settings.OIDC_GROUP_STAFF in groups:
            user.is_staff = True
        if settings.OIDC_GROUP_SUPERUSER in groups:
            user.is_superuser = True

        user.save()
        return user
