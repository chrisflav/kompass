from django.db import migrations

# The values the DAV website offers, in a sensible order. A section can rename,
# reorder or deactivate them afterwards; entries it already has stay as they are.
DAV_VALUES = {
    "course_level": [
        "Schnupperkurs",
        "Grundkurs",
        "Aufbaukurs",
        "Spezialkurs",
        "Sonderkurs",
        "Training",
    ],
    "technique": ["leicht", "mittel", "schwer", "sehr schwer"],
    "fitness": ["gering", "mittel", "groß", "sehr groß"],
    "season": ["Sommer", "Winter", "Ganzjährig", "Indoor"],
    "event_type": [
        "Einzeltermin",
        "Tagesevent",
        "Wochenendevent",
        "Mehrtagesevent",
        "Regelmäßiger Event - Training",
    ],
}


def add_dav_values(apps, schema_editor):
    ExcursionOption = apps.get_model("members", "ExcursionOption")
    for kind, names in DAV_VALUES.items():
        existing = ExcursionOption.objects.filter(kind=kind)
        taken = set(existing.values_list("name", flat=True))
        position = max(existing.values_list("position", flat=True), default=-1) + 1
        for name in names:
            if name in taken:
                continue
            ExcursionOption.objects.create(kind=kind, name=name, position=position)
            position += 1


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
        ("members", "0060_excursion_announcement"),
    ]

    operations = [
        migrations.RunPython(add_dav_values, migrations.RunPython.noop),
        migrations.RunPython(add_dav_sports, migrations.RunPython.noop),
    ]
