from django.db import migrations
from django.db import models


class Migration(migrations.Migration):
    dependencies = [
        ("members", "0056_activitycategory_dav_sports"),
    ]

    operations = [
        migrations.AddField(
            model_name="freizeit",
            name="ljp_category",
            field=models.CharField(
                blank=True,
                choices=[
                    ("Winter", "winter"),
                    ("Skibergsteigen", "ski mountaineering"),
                    ("Klettern", "climbing"),
                    ("Bergsteigen", "mountaineering"),
                    ("Theorie", "theory"),
                    ("Sonstiges", "others"),
                ],
                default="",
                help_text="For the LJP application. Suggested from the sport, can be changed.",
                max_length=20,
                verbose_name="LJP category",
            ),
        ),
    ]
