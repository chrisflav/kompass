"""Creating the youth leader group (``settings.YOUTH_LEADER_GROUP``) after ``migrate``.

The group is looked up by name wherever the code needs the youth leaders, so it
has to exist, also when the setting was changed after the initial data
migration ran. Deleting it is refused by ``Group.delete()`` and
``GroupQuerySet.delete()``.
"""

from django.apps import apps as global_apps
from django.conf import settings


def ensure_youth_leader_group(sender, using, apps=global_apps, **kwargs):
    """Create the youth leader group after ``migrate`` if it is missing.

    Connected in ``MembersConfig.ready``. After ``migrate`` this uses the
    migrated state's model, so a partial ``migrate members <name>`` (or one back
    to zero) is not broken by columns the database doesn't have yet. ``flush``
    sends no ``apps`` and gets the current models.
    """
    try:
        historical_group = apps.get_model("members", "Group")
    except LookupError:
        return
    # ``Group.name`` isn't unique; ``get_or_create`` would raise
    # ``MultipleObjectsReturned`` on every start if two groups share the name.
    groups = historical_group.objects.using(using)
    if not groups.filter(name=settings.YOUTH_LEADER_GROUP).exists():
        groups.create(name=settings.YOUTH_LEADER_GROUP)
