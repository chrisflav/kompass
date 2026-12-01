"""Schemas for the authenticated logindata administration surface.

These back the SPA counterparts of ``LoginDatumAdmin``, ``AuthGroupAdmin`` and
the ``RegistrationPassword`` admin — the last app that had no API at all, which
forced administrators back into ``/kompass`` to create a user, adjust a
permission group or rotate the shared registration password.

Passwords are write-only: no schema here ever surfaces a hash.
"""

from datetime import datetime
from typing import Literal

from ninja import Schema

# Whether a second factor is mandatory, per account or permission group (see
# ``logindata.two_factor.requirement``).
TwoFactorSetting = Literal["inherit", "required", "not_required"]
# What decided it: the account's own setting, a group's, or the configuration;
# null where an identity provider handles the second factor.
TwoFactorSource = Literal["user", "group", "default"]


class PermissionBrief(Schema):
    """One Django permission, identified by its app-qualified codename."""

    id: int
    codename: str
    label: str
    app_label: str


class AuthGroupBrief(Schema):
    id: int
    name: str
    permission_count: int
    user_count: int


class AuthGroupOut(Schema):
    id: int
    name: str
    permissions: list[PermissionBrief] = []
    user_count: int
    two_factor_requirement: TwoFactorSetting = "inherit"


class AuthGroupIn(Schema):
    name: str
    permission_ids: list[int] | None = None
    two_factor_requirement: TwoFactorSetting | None = None


class LoginUserBrief(Schema):
    id: int
    username: str
    is_active: bool
    is_staff: bool
    is_superuser: bool
    last_login: datetime | None = None
    groups: list[str] = []
    member_name: str | None = None


class LoginUserOut(Schema):
    id: int
    username: str
    is_active: bool
    is_staff: bool
    is_superuser: bool
    last_login: datetime | None = None
    date_joined: datetime | None = None
    groups: list[AuthGroupBrief] = []
    member_id: int | None = None
    member_name: str | None = None
    two_factor_enabled: bool = False
    # The account's own setting, and what follows from it with its groups'.
    two_factor_requirement: TwoFactorSetting = "inherit"
    two_factor_mandatory: bool = False
    two_factor_source: TwoFactorSource | None = None
    two_factor_groups: list[str] = []


class LoginUserCreate(Schema):
    """Mirrors ``LoginDatumAdmin.add_fieldsets`` (username + password twice)."""

    username: str
    password1: str
    password2: str


class LoginUserUpdate(Schema):
    """Mirrors ``LoginDatumAdmin.fieldsets`` minus the password field.

    The password is changed through the dedicated ``set-password`` route so it is
    never mixed into an ordinary field update.
    """

    username: str | None = None
    is_active: bool | None = None
    is_staff: bool | None = None
    is_superuser: bool | None = None
    group_ids: list[int] | None = None
    two_factor_requirement: TwoFactorSetting | None = None


class SetPasswordIn(Schema):
    new_password1: str
    new_password2: str


class RegistrationPasswordOut(Schema):
    id: int
    password: str


class RegistrationPasswordIn(Schema):
    password: str
