from django.conf import settings
from django.db import migrations


def create_youth_leader_group(apps, schema_editor):
    Group = apps.get_model("members", "Group")
    group_name = getattr(settings, "YOUTH_LEADER_GROUP", "Jugendleiter")
    # ``Group.name`` isn't unique, so ``get_or_create`` would crash on a
    # database that already has two groups of this name.
    if not Group.objects.filter(name=group_name).exists():
        Group.objects.create(name=group_name)


class Migration(migrations.Migration):
    dependencies = [
        ("members", "0052_invitationtogroup_confirmed_at"),
    ]

    operations = [
        migrations.RunPython(create_youth_leader_group, migrations.RunPython.noop),
    ]
