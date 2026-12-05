from django.db import migrations
from django.db import models


class Migration(migrations.Migration):
    dependencies = [
        ("members", "0052_invitationtogroup_confirmed_at"),
    ]

    operations = [
        migrations.CreateModel(
            name="ExcursionOption",
            fields=[
                (
                    "id",
                    models.AutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                (
                    "kind",
                    models.CharField(
                        choices=[
                            ("course_level", "Course level"),
                            ("technique", "Technique"),
                            ("fitness", "Fitness"),
                            ("season", "Season / programme"),
                            ("event_type", "Event type"),
                            ("venue", "Venue"),
                        ],
                        max_length=20,
                        verbose_name="List",
                    ),
                ),
                ("name", models.CharField(max_length=100, verbose_name="Name")),
                (
                    "position",
                    models.PositiveIntegerField(
                        default=0,
                        help_text="Entries are offered in this order.",
                        verbose_name="Position",
                    ),
                ),
                (
                    "active",
                    models.BooleanField(
                        default=True,
                        help_text=(
                            "Inactive entries are no longer offered, but stay on excursions "
                            "using them."
                        ),
                        verbose_name="Active",
                    ),
                ),
            ],
            options={
                "verbose_name": "Excursion option",
                "verbose_name_plural": "Excursion options",
                "ordering": ["kind", "position", "name"],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("kind", "name"), name="unique_excursion_option_name"
                    )
                ],
            },
        ),
    ]
