"""
This file contains code for authenticating against an external OpenID Connect provider. For the
reverse direction see `jdav_web/logindata/oauth.py`.
"""

import logging

from django.conf import settings
from django.core.exceptions import SuspiciousOperation
from django.db import transaction
from mailer.addresses import email_address_conflict
from mailer.addresses import is_reserved
from mozilla_django_oidc.auth import OIDCAuthenticationBackend

from .models import OIDCAccount

logger = logging.getLogger(__name__)


class MyOIDCAB(OIDCAuthenticationBackend):
    """
    Customized OpenId Connect (OIDC) authentication backend. This can be used to authenticate
    against a third party OIDC provider.

    A login is matched to a local user by the provider's ``sub`` claim, stored in
    ``OIDCAccount``. The username claim only names new users: a provider may let
    its users choose it, so it must not pick which local account they get. An
    existing account without a link is linked only explicitly, with the
    ``link_oidc_account`` command or, while migrating, ``OIDC_LINK_EXISTING_BY_USERNAME``.
    """

    def get_userinfo(self, access_token, id_token, payload):
        """
        Return the provider's user info, which must be about the subject of the ID token.
        """
        claims = super().get_userinfo(access_token, id_token, payload)
        if claims.get("sub") != payload.get("sub"):
            raise SuspiciousOperation("User info is about another subject than the ID token")
        return claims

    def verify_claims(self, claims):
        return bool(claims.get("sub")) and super().verify_claims(claims)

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
        Return the user linked to the subject (``sub``) of the claims.
        """
        return self.UserModel.objects.filter(oidc_account__sub=claims["sub"])

    @transaction.atomic
    def create_user(self, claims):
        """
        Create a user from the given claims, linked to their subject.

        A user who already has the username is not taken over: the login is
        refused, unless ``OIDC_LINK_EXISTING_BY_USERNAME`` is set and that user
        is not linked to another subject yet.

        The provider decides the username, so one that a forwarding address
        already uses is not refused, only logged (see ``mailer.addresses``).
        """
        username = self.get_username(claims)
        existing = self.UserModel.objects.filter(username=username).first()
        if existing is not None:
            if not settings.OIDC_LINK_EXISTING_BY_USERNAME or hasattr(existing, "oidc_account"):
                raise SuspiciousOperation(
                    f"OIDC login with username {username} refused: a local user of that "
                    "name exists and is not linked to this subject (see link_oidc_account)"
                )
            logger.warning("OIDC login linked the existing user %s by username.", username)
            OIDCAccount.objects.create(user=existing, sub=claims["sub"])
            return self.update_user(existing, claims)
        user = super().create_user(claims)
        OIDCAccount.objects.create(user=user, sub=claims["sub"])
        if email_address_conflict(user.username):
            logger.warning(
                "OIDC login %s uses the name of a forwarding address; "
                "mail to it reaches the forwarding address.",
                user.username,
            )
        if is_reserved(user.username):
            logger.warning(
                "OIDC login %s uses a reserved address; mail to it is not forwarded.",
                user.username,
            )
        return self.update_user(user, claims)

    def update_user(self, user, claims):
        """
        Update an existing user with the given claims.
        Staff (resp. superuser) access is set to whether the claims contain the respective
        group, on every login: leaving the group at the provider takes the access away.
        """
        groups = claims.get("groups", [])

        user.is_staff = settings.OIDC_GROUP_STAFF in groups
        user.is_superuser = settings.OIDC_GROUP_SUPERUSER in groups

        user.save(update_fields=["is_staff", "is_superuser"])
        return user
