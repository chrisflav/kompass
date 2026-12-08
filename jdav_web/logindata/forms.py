"""Account forms.

Django's creation forms build a plain ``User``; these build the proxy
:class:`~logindata.models.LoginDatum` instead, so that ``LoginDatum.clean`` runs
and a username that a forwarding address already uses is refused (see
``mailer.addresses``).

Setting a password ends the account's sessions (their hash no longer matches)
and, through the forms here, its OAuth2 tokens too: whoever knew the old
password must not keep a token obtained with it.
"""

from django.contrib.auth import forms as auth_forms
from django.contrib.auth.forms import AdminUserCreationForm
from django.contrib.auth.forms import UserCreationForm

from . import two_factor
from .models import LoginDatum


class LoginDatumCreationForm(UserCreationForm):
    class Meta(UserCreationForm.Meta):
        model = LoginDatum


class AdminLoginDatumCreationForm(AdminUserCreationForm):
    class Meta(AdminUserCreationForm.Meta):
        model = LoginDatum


class RevokeTokensMixin:
    """Ends every OAuth2 token of the account once its password is saved.

    But ``keep_token``, the one the request came with when someone sets their
    own password. Personal access tokens stay (``two_factor.revoke_other_tokens``).
    """

    def __init__(self, user, *args, keep_token=None, **kwargs):
        super().__init__(user, *args, **kwargs)
        self.keep_token = keep_token

    def save(self, commit=True):
        user = super().save(commit)
        two_factor.revoke_other_tokens(user, self.keep_token)
        return user


class SetPasswordForm(RevokeTokensMixin, auth_forms.SetPasswordForm):
    pass


class AdminPasswordChangeForm(RevokeTokensMixin, auth_forms.AdminPasswordChangeForm):
    pass
