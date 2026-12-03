"""Account creation forms bound to :class:`~logindata.models.LoginDatum`.

Django's creation forms build a plain ``User``; these build the proxy instead,
so that ``LoginDatum.clean`` runs and a username that a forwarding address
already uses is refused (see ``mailer.addresses``).
"""

from django.contrib.auth.forms import AdminUserCreationForm
from django.contrib.auth.forms import UserCreationForm

from .models import LoginDatum


class LoginDatumCreationForm(UserCreationForm):
    class Meta(UserCreationForm.Meta):
        model = LoginDatum


class AdminLoginDatumCreationForm(AdminUserCreationForm):
    class Meta(AdminUserCreationForm.Meta):
        model = LoginDatum
