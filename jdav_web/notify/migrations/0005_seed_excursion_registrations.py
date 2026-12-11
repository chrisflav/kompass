"""A rule for answers to excursion invitations (#120): the leaders' daily digest.

A configurable rule, unlike the duty rules of ``0004``: it reaches only
leaders whose account may view the excursion, and they can opt out of it.
Design: 4.8 of
``docs/source/development_manual/design-mail-notifications-registration.rst``.
"""

from django.db import migrations

TRIGGER = "excursion.participant_registered"


def seed(apps, schema_editor):
    NotificationRule = apps.get_model("notify", "NotificationRule")
    if not NotificationRule.objects.filter(trigger=TRIGGER).exists():
        NotificationRule.objects.create(
            trigger=TRIGGER,
            dynamic=["leaders_of_object"],
            mode="daily",
            opt_out_allowed=True,
            active=True,
        )


def unseed(apps, schema_editor):
    NotificationRule = apps.get_model("notify", "NotificationRule")
    NotificationRule.objects.filter(trigger=TRIGGER, created_by=None).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("notify", "0004_seed_duty_rules"),
    ]

    operations = [
        migrations.RunPython(seed, unseed),
    ]
