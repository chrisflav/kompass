"""Account forms.

Django's creation forms build a plain ``User``; these build the proxy
:class:`~logindata.models.LoginDatum` instead, so that ``LoginDatum.clean`` runs
and a username that a forwarding address already uses is refused (see
``mailer.addresses``).

Setting a password ends the account's sessions (their hash no longer matches)
and its OAuth2 tokens (``logindata.signals``); the password forms here say
which tokens to spare.
"""

from django.contrib.auth import forms as auth_forms
from django.contrib.auth.forms import AdminUserCreationForm
from django.contrib.auth.forms import UserCreationForm

from .models import LoginDatum
from .signals import revoke_tokens_on_save


class LoginDatumCreationForm(UserCreationForm):
    class Meta(UserCreationForm.Meta):
        model = LoginDatum


class AdminLoginDatumCreationForm(AdminUserCreationForm):
    class Meta(AdminUserCreationForm.Meta):
        model = LoginDatum


class RevokeTokensMixin:
    """Ends every OAuth2 token of the account once its password is saved.

    The signal in ``logindata.signals`` does so for any new password; the forms
    say what to spare, and revoke even when the password is the same again. A
    reset (the default) ends the personal access tokens too: whoever took the
    account over may have created one. Someone setting their own password while
    signed in passes ``keep_token``, the token the request came with, and
    ``reset=False``: they keep that sign-in and their personal access tokens,
    which they see and can revoke themselves.
    """

    def __init__(self, user, *args, keep_token=None, reset=True, **kwargs):
        super().__init__(user, *args, **kwargs)
        self.keep_token = keep_token
        self.reset = reset

    def save(self, commit=True):
        revoke_tokens_on_save(self.user, self.keep_token, personal=self.reset)
        return super().save(commit)


class SetPasswordForm(RevokeTokensMixin, auth_forms.SetPasswordForm):
    pass


class AdminPasswordChangeForm(RevokeTokensMixin, auth_forms.AdminPasswordChangeForm):
    pass
