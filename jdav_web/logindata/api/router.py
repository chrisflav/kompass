"""Public (unauthenticated) logindata registration routes.

Mirrors the former :func:`logindata.views.register`: a member sets their Kompass login
credentials by following an emailed invite link carrying their
``invite_as_user_key``. If the member already has a linked ``User`` the flow is a
password *reset* (``SetPasswordForm``); otherwise it creates the account
(``UserCreationForm`` + ``initial_user_setup``). The shared
``RegistrationPassword`` secret gates the whole flow, exactly as the view does.

Every route takes ``auth=None`` — the caller is an invited member who has no
Kompass account yet — and the secret keys are validated manually. The same
Django auth forms are reused so password-strength / confirmation validation is
identical to the view; their errors surface as 422 via the root API's Django
``ValidationError`` handler.
"""

import audit
from contrib.api.throttling import PASSWORD_THROTTLES
from contrib.api.throttling import SECRET_KEY_THROTTLES
from django.core.exceptions import ValidationError
from django.http import Http404
from django.utils.translation import gettext_lazy as _
from logindata.forms import LoginDatumCreationForm
from logindata.forms import SetPasswordForm
from logindata.models import initial_user_setup
from logindata.models import RegistrationPassword
from logindata.rights import login_key_member
from ninja import Router

from .schemas import LoginKeyVerifyIn
from .schemas import LoginKeyVerifyOut
from .schemas import RegisterIn
from .schemas import RegisterInfo
from .schemas import RegisterResult

router = Router()


def _member_for_invite_key(key):
    """Return the member for a valid ``invite_as_user_key`` or raise 404.

    See ``logindata.rights.login_key_member``, which the former ``logindata.views.register``
    uses too.
    """
    member = login_key_member(key)
    if member is None:
        raise Http404(_("Registration key is invalid or has expired."))
    return member


def _form_error_messages(form):
    """Flatten a form's field / non-field errors into a message list for 422."""
    messages = []
    for errors in form.errors.values():
        messages.extend(errors)
    return messages


def _check_registration_password(password):
    """Refuse a password that is none of the active registration passwords."""
    if not RegistrationPassword.objects.filter(password=password).exists():
        raise ValidationError(_("You entered a wrong password."))


@router.get("/register", auth=None, response=RegisterInfo, throttle=SECRET_KEY_THROTTLES)
def verify_register_key(request, key: str):
    """Verify an invite key and report the member's first name and the mode.

    No more than the view's first page showed: until the registration password
    is checked, the key only greets its member by first name.
    """
    member = _member_for_invite_key(key)
    return RegisterInfo(name=member.prename, is_reset_mode=bool(member.user))


@router.post(
    "/register/verify",
    auth=None,
    response=LoginKeyVerifyOut,
    throttle=PASSWORD_THROTTLES,
)
def verify_registration_password(request, payload: LoginKeyVerifyIn):
    """Check the registration password and return what the form is filled with.

    The view's second page: the suggested username, for a new account only.
    """
    member = _member_for_invite_key(payload.key)
    _check_registration_password(payload.registration_password)
    is_reset_mode = bool(member.user)
    return LoginKeyVerifyOut(
        is_reset_mode=is_reset_mode,
        suggested_username="" if is_reset_mode else member.suggested_username(),
    )


@router.post("/register", auth=None, response=RegisterResult, throttle=PASSWORD_THROTTLES)
def set_password(request, payload: RegisterIn):
    """Set the member's login password (reset an existing account or create one).

    Wrong shared secret → 422; invalid key → 404; form validation errors → 422.
    """
    member = _member_for_invite_key(payload.key)
    is_reset_mode = bool(member.user)
    _check_registration_password(payload.registration_password)
    if is_reset_mode:
        form = SetPasswordForm(
            member.user,
            {
                "new_password1": payload.new_password1,
                "new_password2": payload.new_password2,
            },
        )
        if not form.is_valid():
            raise ValidationError(_form_error_messages(form))
        form.save()
        member.clear_login_key()
        member.save()
        audit.event("auth.password_reset_done", obj=member.user, actor=member.user)
    else:
        form = LoginDatumCreationForm(
            {
                "username": payload.username or member.suggested_username(),
                "password1": payload.new_password1,
                "password2": payload.new_password2,
            }
        )
        if not form.is_valid():
            raise ValidationError(_form_error_messages(form))
        user = form.save(commit=False)
        if not initial_user_setup(user, member):
            raise ValidationError(_("Registration failed."))
    return RegisterResult(is_reset_mode=is_reset_mode)
