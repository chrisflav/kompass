"""One rule per duty trigger: the notifications Kompass sent on its own before rules existed.

They reach the same people as before (the group's youth leaders, and the
inviter for a group invitation), with the texts from ``texts.toml``, and
cannot be opted out of. Design: 3.2 of
``docs/source/development_manual/design-mail-notifications-registration.rst``.
"""

from django.db import migrations

RULES = [
    ("registration.ready", ["leaders_of_object"]),
    ("invitation.confirmed", ["leaders_of_object", "creator_of_object"]),
    ("invitation.rejected", ["leaders_of_object", "creator_of_object"]),
    ("invitation.left_waitinglist", ["leaders_of_object", "creator_of_object"]),
]


def seed(apps, schema_editor):
    NotificationRule = apps.get_model("notify", "NotificationRule")
    for trigger, dynamic in RULES:
        if not NotificationRule.objects.filter(trigger=trigger).exists():
            NotificationRule.objects.create(
                trigger=trigger, dynamic=dynamic, opt_out_allowed=False, active=True
            )


def unseed(apps, schema_editor):
    NotificationRule = apps.get_model("notify", "NotificationRule")
    NotificationRule.objects.filter(
        trigger__in=[trigger for trigger, _dynamic in RULES],
        opt_out_allowed=False,
        created_by=None,
    ).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("notify", "0003_delivery_event"),
    ]

    operations = [
        migrations.RunPython(seed, unseed),
    ]
