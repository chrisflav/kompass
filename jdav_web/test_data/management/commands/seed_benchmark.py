"""Fill an empty database with a section of realistic size, for benchmarking.

Usage::

    python manage.py seed_benchmark --scale 1

See :mod:`test_data.benchmark.seed`. Development only: refuses to run outside
debug mode, and on a database that already has members.
"""

import datetime

from django.conf import settings
from django.core.management.base import BaseCommand
from django.core.management.base import CommandError
from members.models import Member
from test_data.benchmark.seed import _Seeder


class Command(BaseCommand):
    help = "Seed an empty database with a section of realistic size (development only)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--scale", type=float, default=1.0, help="Size factor (1 = 1500 members)."
        )
        parser.add_argument("--seed", type=int, default=1, help="Random seed.")
        parser.add_argument(
            "--today",
            type=datetime.date.fromisoformat,
            default=None,
            help="The date the data is laid out around (YYYY-MM-DD, default today).",
        )

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("seed_benchmark is for development databases only (DEBUG is off).")
        if Member.all_objects.exists():
            raise CommandError("The database already has members; seed an empty one.")
        today = options["today"] or datetime.date.today()
        _Seeder(options["scale"], options["seed"], today, stdout=self.stdout).run()
        self.stdout.write(self.style.SUCCESS("Seeded at scale {}.".format(options["scale"])))
