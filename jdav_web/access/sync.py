"""Keeping the imported roles in step with the old tables.

Until the SPA has a role editor, rights are still edited where they were: the
permission groups and their accounts, an account's own permissions, the
member access lists, Kompass access (``is_staff``) and the finance roles. The
roles the import made from them (``origin`` set, ``source=migration``) are
what every check reads, so each change to one of those tables re-runs the
import, leniently: a change that can't be expressed as roles (a member access
list naming single members, an unknown codename) is logged on
``kompass.access``, not refused. Roles made in Kompass are not touched.

Kompass access (``is_staff``) needs no syncing: the base role is held by every
account that has it (:data:`access.models.BASE_ROLE`).
"""

from django.contrib.auth.models import Group as AuthGroup
from django.db.models.signals import m2m_changed
from django.db.models.signals import post_delete
from django.db.models.signals import post_save

from . import importer

ACL_FIELDS = [f"{level}_{target}" for level, target in importer.ACL_FIELDS]


def resync(**kwargs):
    if kwargs.get("action", "post_").startswith("post_") and not kwargs.get("raw"):
        importer.run(strict=False)


def connect():
    from finance.store import RoleAssignment as FinanceRole
    from members.models import PermissionGroup
    from members.models import PermissionMember

    for model in (AuthGroup, PermissionGroup, PermissionMember, FinanceRole):
        label = model._meta.label_lower
        post_save.connect(resync, sender=model, dispatch_uid=f"access.save.{label}")
        post_delete.connect(resync, sender=model, dispatch_uid=f"access.delete.{label}")
    from django.contrib.auth import get_user_model

    user_model = get_user_model()
    throughs = [
        AuthGroup.permissions.through,
        user_model.user_permissions.through,
        user_model.groups.through,
    ]
    throughs += [
        getattr(model, name).through
        for model in (PermissionGroup, PermissionMember)
        for name in ACL_FIELDS
    ]
    for through in throughs:
        m2m_changed.connect(
            resync, sender=through, dispatch_uid=f"access.m2m.{through._meta.label_lower}"
        )
