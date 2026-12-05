from django.db import migrations
from django.db import models


class Migration(migrations.Migration):
    dependencies = [
        ("members", "0059_freizeit_sport_text"),
    ]

    operations = [
        # A venue's place and postcode, taken over by the excursions held there.
        migrations.AddField(
            model_name="excursionoption",
            name="place",
            field=models.CharField(blank=True, default="", max_length=50, verbose_name="Place"),
        ),
        migrations.AddField(
            model_name="excursionoption",
            name="postcode",
            field=models.CharField(
                blank=True, default="", max_length=30, verbose_name="Postcode"
            ),
        ),
    ]
