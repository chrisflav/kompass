"""Authenticated logindata administration routes.

Reproduces the three ``logindata`` model admins the SPA had no counterpart for:

* ``LoginDatumAdmin`` — Django users (a ``User`` proxy). Gated on
  ``logindata.*_logindatum``: Django gives a proxy model permissions of its
  own, and those are what the admin registered on the proxy checks.
* ``AuthGroupAdmin`` — permission groups (a ``Group`` proxy), gated on
  ``logindata.*_authgroup`` for the same reason.
* ``RegistrationPassword`` — the shared secret behind the "set your password"
  invite flow, gated on ``logindata.*_registrationpassword``.

The ``auth.*_user`` and ``auth.*_group`` permissions of the default admins,
which ``logindata.admin`` unregisters, grant nothing here.

Creating a user and changing a password go through Django's own
``UserCreationForm`` / ``SetPasswordForm``, so password validators, the
confirmation check and hashing behave exactly as in the admin; their errors
surface as 422 through the root API's ``ValidationError`` handler.

``logindata.change_logindatum`` and ``logindata.change_authgroup`` must not be
a way to gain more rights than the caller already holds (see
``logindata.rights``): only a superuser may make anyone one, an account holding
rights the caller lacks is left alone, and a permission (directly on a group,
or through a group a user is added to) can only be handed out by someone who
holds it.

Whether a second factor is mandatory is set per account and per group. Making it
mandatory is open to whoever may change the account or group; a change that may
exempt someone (a weaker setting, or a group change that leaves an account
without a requirement it had) follows ``requirement_change_refusal`` and
``group_requirement_change_refusal``.
"""

import logging

import audit
from contrib.api.perms import authorize
from contrib.api.perms import authorize_any
from contrib.api.perms import Forbidden
from django.conf import settings
from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count
from django.shortcuts import get_object_or_404
from django.utils.translation import gettext_lazy as _
from logindata import two_factor
from logindata.api.tokens_router import require_session
from logindata.forms import LoginDatumCreationForm
from logindata.forms import SetPasswordForm
from logindata.models import AuthGroup
from logindata.models import LoginDatum
from logindata.models import RegistrationPassword
from logindata.rights import account_refusal
from logindata.rights import credential_refusal
from logindata.rights import group_deletion_refusal
from logindata.rights import group_requirement_change_refusal
from logindata.rights import is_signup_group
from logindata.rights import MISSING_PERMISSIONS
from logindata.rights import missing_permissions
from logindata.rights import requirement_change_refusal
from logindata.rights import signup_group_rename_refusal
from ninja import Router

from .admin_schemas import AuthGroupBrief
from .admin_schemas import AuthGroupIn
from .admin_schemas import AuthGroupOut
from .admin_schemas import LoginUserBrief
from .admin_schemas import LoginUserCreate
from .admin_schemas import LoginUserOut
from .admin_schemas import LoginUserUpdate
from .admin_schemas import PermissionBrief
from .admin_schemas import RegistrationPasswordIn
from .admin_schemas import RegistrationPasswordOut
from .admin_schemas import SetPasswordIn

router = Router()

logger = logging.getLogger(__name__)


def _raise_form_errors(form):
    """Re-raise a Django auth form's errors as a ``ValidationError`` (→ 422)."""
    raise ValidationError({field: list(msgs) for field, msgs in form.errors.items()})


def _member_of(user):
    return getattr(user, "member", None)


def _user_payload(user):
    member = _member_of(user)
    requirement = two_factor.requirement(user)
    return {
        "id": user.pk,
        "username": user.username,
        "is_active": user.is_active,
        "is_staff": user.is_staff,
        "is_superuser": user.is_superuser,
        "last_login": user.last_login,
        "date_joined": user.date_joined,
        "groups": [
            _group_brief(g)
            for g in _with_counts(AuthGroup.objects.filter(pk__in=user.groups.values("pk")))
        ],
        "member_id": member.pk if member else None,
        "member_name": member.name if member else None,
        "two_factor_enabled": two_factor.enabled_for(user),
        "two_factor_requirement": two_factor.own_requirement(user),
        "two_factor_mandatory": requirement.mandatory,
        "two_factor_source": requirement.source,
        "two_factor_groups": requirement.groups,
    }


def _with_counts(groups):
    """``groups`` with the two counts ``_group_brief`` shows, in the same query.

    ``groups`` must not be filtered through its users (as ``user.groups`` is):
    the count would reuse that join and only ever see the one user.
    """
    return groups.annotate(
        permission_count=Count("permissions", distinct=True),
        user_count=Count("user", distinct=True),
    )


def _group_brief(group):
    """A group from :func:`_with_counts`, as ``AuthGroupBrief``."""
    return {
        "id": group.pk,
        "name": group.name,
        "permission_count": group.permission_count,
        "user_count": group.user_count,
    }


def _permission_brief(perm):
    return {
        "id": perm.pk,
        "codename": "{}.{}".format(perm.content_type.app_label, perm.codename),
        "label": perm.name,
        "app_label": perm.content_type.app_label,
    }


def _guard_account(request, user, renaming=False):
    """Refuse a change to an account holding rights the caller lacks.

    Renaming an account is checked like any other credential change
    (``credential_refusal``), not just ``account_refusal``: with
    ``OIDC_LINK_EXISTING_BY_USERNAME`` on, a sign-in through the identity
    provider under the new username links to the renamed account, which
    takes over what signing in as it gives, including rights it has only
    through its member record.
    """
    refusal = (
        credential_refusal(request.user, user) if renaming else account_refusal(request.user, user)
    )
    if refusal:
        raise Forbidden(refusal)


def _guard_granted_permissions(request, permissions):
    """Refuse to hand out any of ``permissions`` the caller does not hold."""
    missing = missing_permissions(request.user, permissions)
    if missing:
        raise Forbidden(MISSING_PERMISSIONS % {"permissions": ", ".join(missing)})


# --- users ----------------------------------------------------------------


@router.get("/users", response=list[LoginUserBrief])
def list_users(request):
    """All login accounts (``LoginDatumAdmin.list_display`` plus their groups)."""
    authorize_any(request, "accounts.view", "accounts.manage")
    # ``select_related`` follows the reverse one-to-one without the default
    # manager, so an unconfirmed member's name is still shown.
    users = (
        LoginDatum.objects.all()
        .select_related("member")
        .prefetch_related("groups")
        .order_by("username")
    )
    out = []
    for user in users:
        member = _member_of(user)
        out.append(
            {
                "id": user.pk,
                "username": user.username,
                "is_active": user.is_active,
                "is_staff": user.is_staff,
                "is_superuser": user.is_superuser,
                "last_login": user.last_login,
                "groups": [g.name for g in user.groups.all()],
                "member_name": member.name if member else None,
            }
        )
    return out


@router.post("/users", response={201: LoginUserOut})
def create_user(request, payload: LoginUserCreate):
    """Create a login account via Django's ``UserCreationForm`` (as the admin does)."""
    authorize(request, "accounts.manage")
    form = LoginDatumCreationForm(
        {
            "username": payload.username,
            "password1": payload.password1,
            "password2": payload.password2,
        }
    )
    if not form.is_valid():
        _raise_form_errors(form)
    user = form.save()
    return 201, _user_payload(user)


@router.get("/users/{user_id}", response=LoginUserOut)
def retrieve_user(request, user_id: int):
    authorize_any(request, "accounts.view", "accounts.manage")
    return _user_payload(get_object_or_404(LoginDatum, pk=user_id))


@router.patch("/users/{user_id}", response=LoginUserOut)
def update_user(request, user_id: int, payload: LoginUserUpdate):
    """Update the admin's editable user fields (never the password).

    A username change is checked like any other credential change
    (``_guard_account(renaming=True)``), not just as a change to the account.
    """
    authorize(request, "accounts.manage")
    user = get_object_or_404(LoginDatum, pk=user_id)
    data = payload.dict(exclude_unset=True)
    # The SPA sends every field back, so only an actual change is checked.
    renaming = data.get("username") is not None and data["username"] != user.username
    _guard_account(request, user, renaming=renaming)
    if data.get("is_superuser") not in (None, user.is_superuser):
        if not request.user.is_superuser:
            raise Forbidden(_("Only a superuser may grant or revoke superuser status."))
    # Granting Kompass access (``is_staff``) takes having it, which every caller
    # here does: the API refuses anyone else (see ``contrib.api.auth``).
    groups = None
    if data.get("group_ids") is not None:
        groups = AuthGroup.objects.filter(pk__in=data["group_ids"])
        _guard_granted_permissions(request, Permission.objects.filter(group__in=groups))
    refusal = requirement_change_refusal(
        request.user, user, data.get("two_factor_requirement"), groups
    )
    if refusal:
        raise Forbidden(refusal)
    for field in ("username", "is_active", "is_staff", "is_superuser"):
        if field in data and data[field] is not None:
            setattr(user, field, data[field])
    user.full_clean(exclude=["password", "last_login", "date_joined"])
    user.save()
    if data.get("group_ids") is not None:
        user.groups.set(AuthGroup.objects.filter(pk__in=data["group_ids"]))
    if data.get("two_factor_requirement") is not None:
        two_factor.set_own_requirement(user, data["two_factor_requirement"])
    return _user_payload(user)


@router.post("/users/{user_id}/set-password", response=LoginUserOut)
def set_user_password(request, user_id: int, payload: SetPasswordIn):
    """Set a user's password via ``SetPasswordForm`` (same validators as the admin)."""
    authorize(request, "accounts.manage")
    user = get_object_or_404(LoginDatum, pk=user_id)
    refusal = credential_refusal(request.user, user)
    if refusal:
        raise Forbidden(refusal)
    own = user.pk == request.user.pk
    if own:
        # Only from the frontend's sign-in: a script's token that could set its
        # account's password would outlive any revocation of that token.
        require_session(request, _("Your own password can only be set after signing in."))
    form = SetPasswordForm(
        user,
        {"new_password1": payload.new_password1, "new_password2": payload.new_password2},
        # Setting one's own password keeps the sign-in it is done from and the
        # personal access tokens; anyone else's is a reset and ends them all.
        keep_token=request.access_token if own else None,
        reset=not own,
    )
    if not form.is_valid():
        _raise_form_errors(form)
    form.save()
    return _user_payload(user)


@router.post("/users/{user_id}/reset-two-factor", response=LoginUserOut)
def reset_two_factor(request, user_id: int):
    """Remove every second factor of a user who lost theirs; they sign in with the password.

    The same permission and the same guard as setting their password, which is
    what this is the counterpart of (``credential_refusal``): no one weakens the
    login of an account with rights they lack themselves, a superuser's or one
    with rights through its member record included.
    """
    authorize(request, "accounts.manage")
    user = get_object_or_404(LoginDatum, pk=user_id)
    refusal = credential_refusal(request.user, user)
    if refusal:
        raise Forbidden(refusal)
    if user.pk == request.user.pk:
        # One's own factors are changed in the two-factor settings, which ask to
        # confirm it is you; here a token alone could remove them all.
        raise Forbidden(_("Manage your own second factors in your two-factor settings."))
    two_factor.remove_all(user)
    audit.event("auth.two_factor_reset", obj=user)
    # A token obtained with the lost factor ends with it.
    two_factor.revoke_other_tokens(user, None)
    two_factor.notify(
        user,
        _("The two-factor authentication of your Kompass login was reset"),
        settings.TWO_FACTOR_RESET_TEXT,
    )
    logger.warning(
        "Two-factor authentication of %s (id %s) reset by %s (id %s).",
        user.username,
        user.pk,
        request.user.username,
        request.user.pk,
    )
    return _user_payload(user)


@router.delete("/users/{user_id}", response={204: None})
def delete_user(request, user_id: int):
    """Delete a login account, refusing to delete the caller's own."""
    authorize(request, "accounts.manage")
    user = get_object_or_404(LoginDatum, pk=user_id)
    _guard_account(request, user)
    if user.pk == request.user.pk:
        raise ValidationError(_("You cannot delete your own account."))
    user.delete()
    return 204, None


# --- permission groups ----------------------------------------------------


@router.get("/permission-groups", response=list[AuthGroupBrief])
def list_permission_groups(request):
    authorize_any(request, "roles.view", "roles.manage")
    return [_group_brief(g) for g in _with_counts(AuthGroup.objects.all()).order_by("name")]


@router.post("/permission-groups", response={201: AuthGroupOut})
def create_permission_group(request, payload: AuthGroupIn):
    authorize(request, "roles.manage")
    if payload.permission_ids is not None:
        _guard_granted_permissions(
            request, Permission.objects.filter(pk__in=payload.permission_ids)
        )
    group = AuthGroup(name=payload.name)
    group.full_clean()
    group.save()
    if payload.permission_ids is not None:
        group.permissions.set(Permission.objects.filter(pk__in=payload.permission_ids))
    # A new group has no members, and only permissions the caller holds: any
    # setting is the caller's to choose.
    if payload.two_factor_requirement is not None:
        two_factor.set_group_requirement(group, payload.two_factor_requirement)
    return 201, _group_payload(group)


def _group_payload(group):
    return {
        "id": group.pk,
        "name": group.name,
        "permissions": [
            _permission_brief(p)
            for p in group.permissions.select_related("content_type").order_by(
                "content_type__app_label", "codename"
            )
        ],
        "user_count": group.user_set.count(),
        "two_factor_requirement": two_factor.group_requirement(group),
    }


@router.get("/permission-groups/{group_id}", response=AuthGroupOut)
def retrieve_permission_group(request, group_id: int):
    authorize_any(request, "roles.view", "roles.manage")
    return _group_payload(get_object_or_404(AuthGroup, pk=group_id))


@router.patch("/permission-groups/{group_id}", response=AuthGroupOut)
def update_permission_group(request, group_id: int, payload: AuthGroupIn):
    authorize(request, "roles.manage")
    group = get_object_or_404(AuthGroup, pk=group_id)
    if payload.permission_ids is not None:
        _guard_granted_permissions(
            request,
            Permission.objects.filter(pk__in=payload.permission_ids).exclude(group=group),
        )
    refusal = group_requirement_change_refusal(request.user, group, payload.two_factor_requirement)
    if refusal:
        raise Forbidden(refusal)
    # Read before the save, so this is about the group's permissions as they are
    # now, not as ``permission_ids`` (applied below, after the rename is settled)
    # will leave them: a rename across the sign-up group's boundary takes holding
    # every one of them. That leaves what this request adds unguarded here, which
    # is safe only because the exclusion above already refused any of those the
    # caller does not hold.
    was_signup = is_signup_group(group)
    rename_refusal = signup_group_rename_refusal(request.user, group)
    with transaction.atomic():
        group.name = payload.name
        group.full_clean()
        group.save()
        # Saved first, so the database says whether the new name is the one
        # looked up at sign-up; a refused rename is rolled back.
        if rename_refusal and is_signup_group(group) != was_signup:
            raise Forbidden(rename_refusal)
    if payload.permission_ids is not None:
        group.permissions.set(Permission.objects.filter(pk__in=payload.permission_ids))
    if payload.two_factor_requirement is not None:
        two_factor.set_group_requirement(group, payload.two_factor_requirement)
    return _group_payload(group)


@router.delete("/permission-groups/{group_id}", response={204: None})
def delete_permission_group(request, group_id: int):
    authorize(request, "roles.manage")
    group = get_object_or_404(AuthGroup, pk=group_id)
    refusal = group_deletion_refusal(request.user, group)
    if refusal:
        raise Forbidden(refusal)
    group.delete()
    return 204, None


@router.get("/permissions", response=list[PermissionBrief])
def list_permissions(request):
    """Every assignable Django permission, for the group editor's picker."""
    authorize_any(request, "roles.view", "roles.manage")
    perms = Permission.objects.select_related("content_type").order_by(
        "content_type__app_label", "codename"
    )
    return [_permission_brief(p) for p in perms]


# --- registration password ------------------------------------------------


@router.get("/registration-passwords", response=list[RegistrationPasswordOut])
def list_registration_passwords(request):
    """The shared secrets that gate the "set your password" invite flow."""
    authorize(request, "accounts.registration_passwords")
    return RegistrationPassword.objects.all().order_by("pk")


@router.post("/registration-passwords", response={201: RegistrationPasswordOut})
def create_registration_password(request, payload: RegistrationPasswordIn):
    authorize(request, "accounts.registration_passwords")
    entry = RegistrationPassword(password=payload.password)
    entry.full_clean()
    entry.save()
    return 201, entry


@router.patch("/registration-passwords/{password_id}", response=RegistrationPasswordOut)
def update_registration_password(request, password_id: int, payload: RegistrationPasswordIn):
    authorize(request, "accounts.registration_passwords")
    entry = get_object_or_404(RegistrationPassword, pk=password_id)
    entry.password = payload.password
    entry.full_clean()
    entry.save()
    return entry


@router.delete("/registration-passwords/{password_id}", response={204: None})
def delete_registration_password(request, password_id: int):
    authorize(request, "accounts.registration_passwords")
    get_object_or_404(RegistrationPassword, pk=password_id).delete()
    return 204, None
