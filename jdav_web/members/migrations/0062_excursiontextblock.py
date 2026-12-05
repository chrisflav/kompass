from django.db import migrations
from django.db import models


class Migration(migrations.Migration):
    dependencies = [
        ("members", "0061_alter_freizeit_elevation_gain"),
    ]

    operations = [
        # Ready-made texts for an excursion's long text fields.
        migrations.CreateModel(
            name="ExcursionTextBlock",
            fields=[
                (
                    "id",
                    models.AutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                (
                    "field",
                    models.CharField(
                        choices=[
                            ("prerequisites", "Prerequisites"),
                            ("equipment", "Equipment"),
                            ("prices", "Prices"),
                            ("travel_notes", "Travel notes"),
                        ],
                        max_length=20,
                        verbose_name="Field",
                    ),
                ),
                ("title", models.CharField(max_length=100, verbose_name="Title")),
                ("text", models.TextField(verbose_name="Text")),
                (
                    "required",
                    models.BooleanField(
                        default=False,
                        help_text=(
                            "Has to stand in the field, unchanged, before the excursion is "
                            "offered."
                        ),
                        verbose_name="Required",
                    ),
                ),
                (
                    "position",
                    models.PositiveIntegerField(
                        default=0,
                        help_text="Blocks are offered in this order.",
                        verbose_name="Position",
                    ),
                ),
                (
                    "active",
                    models.BooleanField(
                        default=True,
                        help_text="Inactive blocks are no longer offered.",
                        verbose_name="Active",
                    ),
                ),
            ],
            options={
                "verbose_name": "Text block",
                "verbose_name_plural": "Text blocks",
                "ordering": ["field", "position", "title"],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("field", "title"), name="unique_excursion_text_block_title"
                    )
                ],
            },
        ),
    ]
