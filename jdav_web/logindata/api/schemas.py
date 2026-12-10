"""Read/write schemas for the public logindata (registration) API.

These back the former :func:`logindata.views.register`: a member sets their Kompass login
credentials from an emailed invite link. The key alone returns only the
member's first name and the reset-mode flag; with the shared registration
password it also returns the suggested username; the write step carries that
password and the chosen one.
"""

from ninja import Schema


class RegisterInfo(Schema):
    """What the key alone shows: the member's first name and the mode."""

    name: str
    is_reset_mode: bool


class LoginKeyVerifyIn(Schema):
    """The invite key with the shared registration password."""

    key: str
    registration_password: str


class LoginKeyVerifyOut(Schema):
    """What the form is filled with once the registration password is checked."""

    is_reset_mode: bool
    suggested_username: str


class RegisterIn(Schema):
    """Payload for setting a member's login password via an invite key.

    ``registration_password`` is the shared invite secret (an active
    ``RegistrationPassword``); ``new_password1``/``new_password2`` are the user's
    chosen credentials. ``username`` is only used when creating a new account
    (reset mode ignores it) and defaults to the member's suggested username.
    """

    key: str
    registration_password: str
    new_password1: str
    new_password2: str
    username: str | None = None


class RegisterResult(Schema):
    """Outcome of a successful password set / reset."""

    is_reset_mode: bool
