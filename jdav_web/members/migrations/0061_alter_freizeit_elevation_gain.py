from django.db import migrations
from django.db import models


class Migration(migrations.Migration):
    dependencies = [
        ("members", "0060_excursionoption_place"),
    ]

    operations = [
        # Elevation gain is given in whole metres.
        migrations.AlterField(
            model_name="freizeit",
            name="elevation_gain",
            field=models.PositiveIntegerField(
                blank=True, null=True, verbose_name="Elevation gain (m)"
            ),
        ),
    ]
