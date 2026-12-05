from django.db import migrations
from django.db import models


class Migration(migrations.Migration):
    dependencies = [
        ("members", "0058_alter_freizeit_place"),
    ]

    operations = [
        # A sport that is not one of the activity categories.
        migrations.AddField(
            model_name="freizeit",
            name="sport_text",
            field=models.CharField(
                blank=True, default="", max_length=50, verbose_name="Other sport"
            ),
        ),
    ]
