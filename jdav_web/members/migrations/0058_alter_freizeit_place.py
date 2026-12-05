from django.db import migrations
from django.db import models


class Migration(migrations.Migration):
    dependencies = [
        ("members", "0057_freizeit_ljp_category"),
    ]

    operations = [
        # A draft may leave the place open; the announcement asks for it before
        # the excursion is offered.
        migrations.AlterField(
            model_name="freizeit",
            name="place",
            field=models.CharField(blank=True, default="", max_length=50, verbose_name="Place"),
        ),
    ]
