import django.db.models.deletion
from django.db import migrations
from django.db import models


def option(kind, verbose_name):
    return models.ForeignKey(
        blank=True,
        limit_choices_to={"kind": kind},
        null=True,
        on_delete=django.db.models.deletion.PROTECT,
        related_name="+",
        to="members.excursionoption",
        verbose_name=verbose_name,
    )


def text(verbose_name):
    return models.TextField(blank=True, default="", verbose_name=verbose_name)


def decimal(verbose_name, max_digits):
    return models.DecimalField(
        blank=True, decimal_places=1, max_digits=max_digits, null=True, verbose_name=verbose_name
    )


class Migration(migrations.Migration):
    dependencies = [
        ("members", "0053_excursionoption"),
    ]

    operations = [
        migrations.AddField(
            model_name="freizeit",
            name="kind",
            field=models.CharField(
                blank=True,
                choices=[("course", "Course"), ("tour", "Tour"), ("event", "Event")],
                default="",
                max_length=10,
                verbose_name="Kind",
            ),
        ),
        migrations.AddField(
            model_name="freizeit",
            name="subtitle",
            field=models.CharField(blank=True, default="", max_length=150, verbose_name="Subtitle"),
        ),
        migrations.AddField(
            model_name="freizeit",
            name="course_level",
            field=option("course_level", "Course level"),
        ),
        migrations.AddField(
            model_name="freizeit",
            name="technique",
            field=option("technique", "Technique"),
        ),
        migrations.AddField(
            model_name="freizeit",
            name="fitness",
            field=option("fitness", "Fitness"),
        ),
        migrations.AddField(
            model_name="freizeit",
            name="with_time",
            field=models.BooleanField(default=True, verbose_name="With time of day"),
        ),
        migrations.AddField(
            model_name="freizeit",
            name="date_text",
            field=models.CharField(
                blank=True,
                default="",
                help_text="Shown on the website above the dates, e.g. for the school holidays.",
                max_length=200,
                verbose_name="Alternative date text",
            ),
        ),
        migrations.AddField(
            model_name="freizeit",
            name="venue",
            field=option("venue", "Venue"),
        ),
        migrations.AddField(
            model_name="freizeit",
            name="season",
            field=option("season", "Season / programme"),
        ),
        migrations.AddField(
            model_name="freizeit",
            name="event_type",
            field=option("event_type", "Event type"),
        ),
        migrations.AddField(
            model_name="freizeit",
            name="elevation_gain",
            field=decimal("Elevation gain (m)", 6),
        ),
        migrations.AddField(
            model_name="freizeit",
            name="distance",
            field=decimal("Distance (km)", 6),
        ),
        migrations.AddField(
            model_name="freizeit",
            name="stage_duration",
            field=decimal("Duration per stage (h)", 4),
        ),
        migrations.AddField(
            model_name="freizeit",
            name="course_goal",
            field=text("Course goal"),
        ),
        migrations.AddField(
            model_name="freizeit",
            name="course_content",
            field=text("Course contents"),
        ),
        migrations.AddField(
            model_name="freizeit",
            name="prerequisites",
            field=text("Prerequisites"),
        ),
        migrations.AddField(
            model_name="freizeit",
            name="equipment",
            field=text("Equipment"),
        ),
        migrations.AddField(
            model_name="freizeit",
            name="max_participants",
            field=models.PositiveIntegerField(
                blank=True, null=True, verbose_name="Maximum number of participants"
            ),
        ),
        migrations.AddField(
            model_name="freizeit",
            name="prices",
            field=text("Prices"),
        ),
        migrations.AddField(
            model_name="freizeit",
            name="pre_meeting",
            field=text("Preliminary meeting"),
        ),
        migrations.AddField(
            model_name="freizeit",
            name="meeting_point",
            field=text("Meeting point"),
        ),
        migrations.AddField(
            model_name="freizeit",
            name="public_transport",
            field=models.BooleanField(
                blank=True, default=None, null=True, verbose_name="Reachable by public transport"
            ),
        ),
        migrations.AddField(
            model_name="freizeit",
            name="travel_notes",
            field=text("Travel notes"),
        ),
    ]
