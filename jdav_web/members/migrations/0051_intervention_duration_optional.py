from django.db import migrations
from django.db import models


class Migration(migrations.Migration):
    dependencies = [
        ("members", "0050_member_login_key_expiry"),
    ]

    operations = [
        # `blank=True` on the postcode was never recorded in a migration.
        migrations.AlterField(
            model_name="freizeit",
            name="postcode",
            field=models.CharField(
                blank=True,
                default="",
                help_text="only relevant for a LJP application",
                max_length=30,
                verbose_name="Postcode",
            ),
        ),
        migrations.AlterField(
            model_name="intervention",
            name="duration",
            field=models.DecimalField(
                blank=True,
                decimal_places=2,
                help_text="Leave this field empty if the activity is not part of the course content.",
                max_digits=4,
                null=True,
                verbose_name="Duration in hours",
            ),
        ),
    ]
