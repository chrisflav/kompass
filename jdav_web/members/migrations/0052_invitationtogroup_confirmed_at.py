from django.db import migrations
from django.db import models


class Migration(migrations.Migration):
    dependencies = [
        ("members", "0051_intervention_duration_optional"),
    ]

    operations = [
        migrations.AddField(
            model_name="invitationtogroup",
            name="confirmed_at",
            field=models.DateTimeField(
                blank=True, null=True, verbose_name="Invitation confirmed at"
            ),
        ),
    ]
