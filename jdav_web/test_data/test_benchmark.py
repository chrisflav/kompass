"""Tests for the benchmark tooling: the seeder and the API benchmark."""

import datetime
import json
import os
import tempfile
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings
from django.test import TestCase
from equipment.models import Part
from finance.models import Statement
from mailer.models import Message
from members.models import Freizeit
from members.models import Member

from .benchmark import api
from .benchmark.seed import _Seeder
from .benchmark.seed import USERS

TODAY = datetime.date(2026, 12, 8)


@override_settings(DEBUG=True)
class SeedBenchmarkTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        # The smallest scale with a recent excursion, whose statement stays a draft.
        _Seeder(0.02, 1, TODAY).run()

    def test_seeds_a_section(self):
        self.assertEqual(Member.objects.count(), 30 + 2)
        self.assertEqual(Member.all_objects.filter(confirmed=False).count(), 1)
        self.assertEqual(Freizeit.objects.count(), 6)
        self.assertEqual(Message.objects.count(), 100)
        self.assertEqual(Part.objects.count(), 16)
        statuses = set(Statement.objects.values_list("status", flat=True))
        self.assertEqual(
            statuses, {Statement.UNSUBMITTED, Statement.SUBMITTED, Statement.CONFIRMED}
        )
        for username in USERS.values():
            self.assertTrue(Member.objects.filter(user__username=username).exists())

    def test_command_refuses_a_database_with_members(self):
        with self.assertRaisesMessage(CommandError, "already has members"):
            call_command("seed_benchmark", stdout=StringIO())

    def test_benchmark_command(self):
        out = StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            first = os.path.join(tmp, "before.json")
            table = os.path.join(tmp, "after.md")
            call_command(
                "benchmark_api",
                runs=1,
                route=[
                    "/api/material/parts/match",
                    "/api/members/activity-categories/",
                    "/api/startpage/faqs/",
                ],
                role=["office"],
                json=first,
                stdout=out,
            )
            # Only the part route has its object; there is no FAQ to call.
            self.assertIn("/api/material/parts/match", out.getvalue())
            self.assertNotIn("/api/startpage/faqs/", out.getvalue())
            with open(first, encoding="utf-8") as f:
                before = json.load(f)
            self.assertEqual(before["database"], api.database_label())
            routes = {(r["method"], r["path"]) for r in before["results"]}
            self.assertIn(("POST", "/api/finance/bills"), routes)
            self.assertTrue(all(r["status"] == 200 for r in before["results"]), before)

            call_command(
                "benchmark_api",
                runs=1,
                route=["/api/ping"],
                no_mutations=True,
                compare=first,
                markdown=table,
                top=1,
                quiet=True,
                stdout=out,
            )
            with open(table, encoding="utf-8") as f:
                text = f.read()
        self.assertIn("before → after", text)
        self.assertIn("`GET /api/ping`", text)

    def test_markdown_without_and_with_an_earlier_run(self):
        row = api.Measurement("GET", "/api/x", "office", 200, 3, 1.5, 2.0, 2048)
        plain = api.markdown([row])
        self.assertIn("| `GET /api/x` | office | 200 | 3 | 1.5 | 2.0 | 2.0 |", plain)
        compared = api.markdown(
            [row], compare=[dict(api.to_json([row])[0], queries=9, median_ms=4.0)]
        )
        self.assertIn("| 9 → 3 | 4.0 → 1.5 |", compared)

    def test_database_label(self):
        fake = mock.MagicMock(vendor="mysql")
        fake.cursor.return_value.__enter__.return_value.fetchone.return_value = ["10.11"]
        with mock.patch.object(api, "connection", fake):
            self.assertEqual(api.database_label(), "MySQL/MariaDB 10.11")
        with mock.patch.object(api, "connection", mock.MagicMock(vendor="sqlite")):
            self.assertEqual(api.database_label(), "sqlite")

    def test_percentile(self):
        self.assertEqual(api._percentile([5, 1, 3], 0.95), 5)
        self.assertEqual(api._percentile([5, 1, 3], 0.5), 3)


class BenchmarkOutsideDebugTestCase(TestCase):
    def test_commands_refuse_outside_debug_mode(self):
        for command in ("seed_benchmark", "benchmark_api"):
            with self.subTest(command=command):
                with self.assertRaisesMessage(CommandError, "DEBUG is off"):
                    call_command(command, stdout=StringIO())

    @override_settings(DEBUG=True)
    def test_seed_command(self):
        out = StringIO()
        with mock.patch("test_data.management.commands.seed_benchmark._Seeder") as seeder:
            call_command("seed_benchmark", scale=0.5, today=TODAY, stdout=out)
            call_command("seed_benchmark", stdout=out)
        self.assertEqual(seeder.call_args_list[0].args[:3], (0.5, 1, TODAY))
        self.assertEqual(seeder.call_args_list[1].args[2], datetime.date.today())
        self.assertIn("Seeded at scale 0.5.", out.getvalue())

    def test_seeder_logs_its_steps(self):
        out = StringIO()
        seeder = _Seeder(0.02, 1, TODAY, stdout=out)
        seeder.log("Seeded nothing")
        self.assertEqual(out.getvalue(), "Seeded nothing")
