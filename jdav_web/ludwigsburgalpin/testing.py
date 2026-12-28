"""Fixtures shared by the ludwigsburgalpin tests."""

import datetime

from ludwigsburgalpin.models import Termin


def make_termin(title="Zugspitze"):
    return Termin.objects.create(
        title=title,
        subtitle="Untertitel",
        start_date=datetime.date(2026, 7, 1),
        end_date=datetime.date(2026, 7, 3),
        group="ASG",
        responsible="Max Mustermann",
        email="max@example.com",
        category="BW",
    )
