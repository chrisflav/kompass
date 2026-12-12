"""Benchmark the REST API as a superuser, the office and a youth leader.

Usage::

    python manage.py seed_benchmark --scale 1
    python manage.py benchmark_api --runs 5 --json before.json --markdown before.md
    # change something, then
    python manage.py benchmark_api --runs 5 --compare before.json --markdown after.md

See :mod:`test_data.benchmark.api`. Development only: refuses to run outside
debug mode.
"""

import json

from django.conf import settings
from django.core.management.base import BaseCommand
from django.core.management.base import CommandError
from test_data.benchmark import api


class Command(BaseCommand):
    help = "Benchmark every GET route and the common mutations of the API (development only)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--runs", type=int, default=5, help="Timed runs per route (after one warm-up)."
        )
        parser.add_argument(
            "--role", action="append", choices=list(api.USERS), help="Only this role (repeatable)."
        )
        parser.add_argument(
            "--route", action="append", help="Only routes containing this text (repeatable)."
        )
        parser.add_argument("--no-mutations", action="store_true", help="Leave out the mutations.")
        parser.add_argument("--json", help="Write the measurements to this JSON file.")
        parser.add_argument(
            "--compare", help="A JSON file of an earlier run to show beside this one."
        )
        parser.add_argument("--markdown", help="Write the Markdown table to this file.")
        parser.add_argument(
            "--top", type=int, default=None, help="Only the N slowest rows in the table."
        )
        parser.add_argument("--quiet", action="store_true", help="No line per measurement.")

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("benchmark_api is for development databases only (DEBUG is off).")
        routes = None
        if options["route"]:
            routes = [r for r in api.get_routes() if any(text in r for text in options["route"])]
        results = api.run(
            roles=options["role"],
            runs=options["runs"],
            routes=routes,
            with_mutations=not options["no_mutations"],
            stdout=None if options["quiet"] else self.stdout,
        )
        if options["json"]:
            with open(options["json"], "w", encoding="utf-8") as f:
                json.dump(
                    {"database": api.database_label(), "results": api.to_json(results)}, f, indent=1
                )
        compare = None
        if options["compare"]:
            with open(options["compare"], encoding="utf-8") as f:
                compare = json.load(f)["results"]
        table = "Database: {}, {} runs per route.\n\n{}\n".format(
            api.database_label(), options["runs"], api.markdown(results, compare, options["top"])
        )
        if options["markdown"]:
            with open(options["markdown"], "w", encoding="utf-8") as f:
                f.write(table)
        else:
            self.stdout.write(table)
