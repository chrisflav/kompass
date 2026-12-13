from django.db import migrations
from django.db import models


def clear_intervals(apps, schema_editor):
    """Only personal protective equipment is inspected: other types lose their interval."""
    ProductType = apps.get_model("equipment", "ProductType")
    ProductType.objects.filter(is_psa=False).update(inspection_interval_days=None)


class Migration(migrations.Migration):
    dependencies = [
        ("equipment", "0006_legacy_material_ids"),
    ]

    operations = [
        migrations.AlterField(
            model_name="producttype",
            name="inspection_interval_days",
            field=models.PositiveIntegerField(
                blank=True,
                default=365,
                help_text="Only for personal protective equipment.",
                null=True,
                verbose_name="inspection interval (days)",
            ),
        ),
        migrations.RunPython(clear_intervals, migrations.RunPython.noop),
    ]
