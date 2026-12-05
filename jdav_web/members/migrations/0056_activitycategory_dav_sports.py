from django.db import migrations

# The DAV website's sports, each with the LJP category it counts as. A section
# keeps the categories it already has; only missing names are added.
DAV_SPORTS = [
    ("Bergsteigen", "Bergsteigen"),
    ("Bergwandern", "Bergsteigen"),
    ("Bouldern", "Klettern"),
    ("Hochtouren", "Bergsteigen"),
    ("Klettern", "Klettern"),
    ("Klettersteig", "Bergsteigen"),
    ("Mountainbike", "Sonstiges"),
    ("Radtour", "Sonstiges"),
    ("Schneeschuhgehen", "Winter"),
    ("Ski alpin", "Winter"),
    ("Skihochtour", "Skibergsteigen"),
    ("Skilanglauf", "Winter"),
    ("Skitour", "Skibergsteigen"),
    ("Wandern", "Bergsteigen"),
    ("Wettkampf", "Sonstiges"),
]


def add_dav_sports(apps, schema_editor):
    ActivityCategory = apps.get_model("members", "ActivityCategory")
    taken = set(ActivityCategory.objects.values_list("name", flat=True))
    for name, ljp_category in DAV_SPORTS:
        if name not in taken:
            ActivityCategory.objects.create(name=name, ljp_category=ljp_category, description="")


class Migration(migrations.Migration):
    dependencies = [
        ("members", "0055_excursionoption_dav_values"),
    ]

    operations = [
        migrations.RunPython(add_dav_sports, migrations.RunPython.noop),
    ]
