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

Django sends ``pre_save``, ``post_save`` and ``post_delete`` with the class of
the instance as sender, and the API saves accounts and permission groups as
their proxies (``LoginDatum``, ``logindata.AuthGroup``). So those receivers are
connected without a sender and pick by the concrete model: connected for
``User`` alone, they would miss every change made through the API.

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
        _by_model(pre_save, self.before, model, f"access.rename.{model._meta.label_lower}.pre")
        _by_model(post_save, self.after, model, f"access.rename.{model._meta.label_lower}.post")


_USERNAME = RenameWatch("username")
_GROUP_NAME = RenameWatch("name")


def _by_model(signal, receiver, model, uid):
    """Connect ``receiver`` to ``signal`` for ``model`` and all its proxies."""

    def for_model(sender, **kwargs):
        if sender._meta.concrete_model is model:
            receiver(sender=sender, **kwargs)

    # ``weak=False``: nothing else holds the wrapper.
    signal.connect(for_model, weak=False, dispatch_uid=uid)


def connect():
    from django.contrib.auth import get_user_model
    from finance.store import RoleAssignment as FinanceRole
    from members.models import Group
    from members.models import PermissionGroup
    from members.models import PermissionMember

    for model in (AuthGroup, PermissionGroup, PermissionMember, FinanceRole):
        label = model._meta.label_lower
        _by_model(post_save, resync, model, f"access.save.{label}")
        _by_model(post_delete, resync, model, f"access.delete.{label}")

    user_model = get_user_model()
    _USERNAME.connect(user_model)
    _GROUP_NAME.connect(Group)
    _by_model(post_delete, resync, user_model, "access.delete.user")
    # A proxy shares the concrete model's through tables, so these are sent with
    # the same sender whichever class the relation is reached from.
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
