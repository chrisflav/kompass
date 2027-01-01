"""Keeping the imported roles in step with the old tables.

Until the SPA has a role editor, rights are still edited where they were: the
permission groups and their accounts, an account's own permissions, the
member access lists, Kompass access (``is_staff``) and the finance roles. The
roles the import made from them (``origin`` set, ``source=migration``) are
what every check reads, so each change to one of those tables re-runs the
import, leniently: a change that can't be expressed as roles (a member access
list naming single members, an unknown codename) is logged on
``kompass.access``, not refused. Roles made in Kompass are not touched.

The roles are named after accounts and member groups, so renaming one
(``username``, ``Group.name``) re-runs the import too, as does deleting an
account: its permission rows go with it without a signal of their own.

Kompass access (``is_staff``) needs no syncing: the base role is held by every
account that has it (:data:`access.models.BASE_ROLE`).
"""

from django.contrib.auth.models import Group as AuthGroup
from django.db.models.signals import m2m_changed
from django.db.models.signals import post_delete
from django.db.models.signals import post_save
from django.db.models.signals import pre_save

from . import importer

ACL_FIELDS = [f"{level}_{target}" for level, target in importer.ACL_FIELDS]


def resync(**kwargs):
    if kwargs.get("action", "post_").startswith("post_") and not kwargs.get("raw"):
        importer.run(strict=False)


class RenameWatch:
    """Re-runs the import when a save changes ``field`` of a saved row: the
    value before the save is read in ``pre_save``, unless the save names
    fields without ``field`` (a login saves only ``last_login``)."""

    def __init__(self, field):
        self.field = field
        self.attribute = f"_access_old_{field}"

    def before(self, sender, instance, raw=False, update_fields=None, **kwargs):
        if raw or instance.pk is None:
            return
        if update_fields is not None and self.field not in update_fields:
            return
        old = sender._default_manager.filter(pk=instance.pk).values_list(self.field, flat=True)
        setattr(instance, self.attribute, old.first())

    def after(self, sender, instance, **kwargs):
        old = instance.__dict__.pop(self.attribute, None)
        if old is not None and old != getattr(instance, self.field):
            importer.run(strict=False)

    def connect(self, model):
        label = model._meta.label_lower
        pre_save.connect(self.before, sender=model, dispatch_uid=f"access.rename.{label}.pre")
        post_save.connect(self.after, sender=model, dispatch_uid=f"access.rename.{label}.post")


_USERNAME = RenameWatch("username")
_GROUP_NAME = RenameWatch("name")


def connect():
    from finance.store import RoleAssignment as FinanceRole
    from members.models import Group
    from members.models import PermissionGroup
    from members.models import PermissionMember

    for model in (AuthGroup, PermissionGroup, PermissionMember, FinanceRole):
        label = model._meta.label_lower
        post_save.connect(resync, sender=model, dispatch_uid=f"access.save.{label}")
        post_delete.connect(resync, sender=model, dispatch_uid=f"access.delete.{label}")
    from django.contrib.auth import get_user_model

    user_model = get_user_model()
    _USERNAME.connect(user_model)
    _GROUP_NAME.connect(Group)
    post_delete.connect(resync, sender=user_model, dispatch_uid="access.delete.user")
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
