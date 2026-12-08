"""A password that changes ends the account's OAuth2 tokens, however it changes.

Whoever knew the old password must not keep a token obtained with it. Hooking
the user model rather than the forms catches every way a password is set: the
reset link, the frontend's user administration, the old admin's pages (its own
password change included, which uses Django's form) and anything to come.
Only a bulk ``QuerySet.update`` slips past, as it does past every signal.

The forms in ``logindata.forms`` say what to spare through
:func:`revoke_tokens_on_save`: the token of someone setting their own password,
or, for a reset, not even the personal access tokens.

A hash that changes while the password stays (Django rehashing an outdated one
when it is checked at sign-in) revokes nothing, nor does a password saved with
an account that is new. A password set to the same one again counts as the same
unless a form below says otherwise.
"""

from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import check_password
from django.contrib.auth.hashers import get_hasher
from django.contrib.auth.hashers import identify_hasher
from django.db.models.signals import post_save
from django.db.models.signals import pre_save

from . import two_factor

_POLICY = "_token_revocation"
_CHANGED = "_password_changed"


def revoke_tokens_on_save(user, keep_token=None, personal=False):
    """Have the next save of ``user`` end its tokens, as for a new password.

    Even if the password is the same again. ``keep_token`` and ``personal`` go
    to :func:`two_factor.revoke_other_tokens`.
    """
    setattr(user, _POLICY, {"keep": keep_token, "personal": personal})


def _password_changed(user, update_fields):
    if user._state.adding:
        return False
    if update_fields is not None and "password" not in update_fields:
        return False
    stored = (
        type(user)._base_manager.filter(pk=user.pk).values_list("password", flat=True).first() or ""
    )
    if stored == user.password:
        return False
    raw = getattr(user, "_password", None)
    if raw is not None:
        # ``set_password`` leaves the new password there until the save.
        return not check_password(raw, stored)
    return not _rehashed(stored, update_fields)


def _rehashed(stored, update_fields):
    """Whether this is ``check_password`` upgrading an outdated hash.

    It saves the password alone, and forgets the plain one before (see
    ``AbstractBaseUser.check_password``), so the shape of the save and the
    old hash are all there is to tell; Django rehashes on the same terms.
    """
    if update_fields is None or set(update_fields) != {"password"}:
        return False
    try:
        hasher = identify_hasher(stored)
    except ValueError:
        return False
    preferred = get_hasher("default")
    return hasher.algorithm != preferred.algorithm or preferred.must_update(stored)


def _note_password_change(sender, instance, raw=False, update_fields=None, **kwargs):
    if raw or not isinstance(instance, get_user_model()):
        return
    forced = getattr(instance, _POLICY, None) is not None
    setattr(instance, _CHANGED, forced or _password_changed(instance, update_fields))


def _revoke_tokens(sender, instance, raw=False, **kwargs):
    if raw or not isinstance(instance, get_user_model()):
        return
    policy = instance.__dict__.pop(_POLICY, None) or {}
    if instance.__dict__.pop(_CHANGED, False):
        two_factor.revoke_other_tokens(
            instance, policy.get("keep"), personal=policy.get("personal", False)
        )


# Without a sender: for ``User`` and every proxy of it (``LoginDatum``), as the
# signals are sent for the class of the instance saved.
pre_save.connect(_note_password_change, dispatch_uid="logindata.note_password_change")
post_save.connect(_revoke_tokens, dispatch_uid="logindata.revoke_tokens_on_password")
