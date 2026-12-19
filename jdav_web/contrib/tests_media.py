"""Generated documents: removed when a render fails, and the leftovers of older versions."""

import datetime
import os
import shutil
import tempfile
import time
from io import StringIO
from unittest import mock

from contrib.media import discard_on_error
from contrib.media import media_path
from contrib.media import new_render_dir
from contrib.testing import assert_discarded
from contrib.testing import spy_render_dirs
from django.core.management import call_command
from django.test import override_settings
from django.test import SimpleTestCase
from django.test import TestCase
from ludwigsburgalpin.excel import generate_termin_overview
from members.excel import generate_group_overview
from members.excel import generate_ljp_vbk
from members.models import Freizeit
from members.models import GEMEINSCHAFTS_TOUR
from members.models import LJPProposal
from members.models import MUSKELKRAFT_ANREISE


class DiscardOnErrorTestCase(SimpleTestCase):
    def test_removes_the_render_directory_and_raises_on(self):
        filename = os.path.join(new_render_dir(), "Liste.pdf")
        with self.assertRaises(ValueError), discard_on_error(filename):
            raise ValueError
        self.assertFalse(os.path.exists(media_path(os.path.dirname(filename))))

    def test_keeps_it_without_an_error(self):
        filename = os.path.join(new_render_dir(), "Liste.pdf")
        with discard_on_error(filename):
            pass
        self.assertTrue(os.path.isdir(media_path(os.path.dirname(filename))))
        shutil.rmtree(media_path(os.path.dirname(filename)))


class DiscardOldRendersTestCase(SimpleTestCase):
    """``manage.py discard_old_renders``, in a media directory of its own.

    Not the shared one: other tests write to it at the same time.
    """

    def setUp(self):
        self.media_root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media_root)
        settings = override_settings(MEDIA_ROOT=self.media_root)
        settings.enable()
        self.addCleanup(settings.disable)

    def run_command(self, *args):
        out = StringIO()
        call_command("discard_old_renders", *args, stdout=out)
        return out.getvalue()

    def make(self, *names, age_hours=0):
        """Create the files and directories ``names`` (a trailing ``/`` is a directory)."""
        timestamp = time.time() - age_hours * 3600
        for name in names:
            path = media_path(name)
            if name.endswith("/"):
                os.makedirs(path)
                with open(os.path.join(path, "Liste.pdf"), "w"):
                    pass
            else:
                with open(path, "w"):
                    pass
            os.utime(path, (timestamp, timestamp))

    def remaining(self):
        return sorted(os.listdir(media_path("")))

    def test_without_a_media_directory(self):
        self.assertEqual(self.run_command(), "")

    def test_old_files_and_abandoned_renders_go(self):
        os.makedirs(media_path(""))
        # What older versions wrote, named after the document and a date.
        self.make("Krisenliste_01_07_2025.pdf", "Krisenliste_01_07_2025.tex", "termine.xlsx")
        self.make("render-abandoned/", age_hours=25)
        self.make("render-running/", age_hours=1)
        self.make("something-else/", age_hours=100)

        out = self.run_command()

        self.assertEqual(self.remaining(), ["render-running", "something-else"])
        self.assertEqual(out, "Deleted 4 entries.\n")
        self.assertNotIn("Krisenliste", out)

    def test_hours(self):
        os.makedirs(media_path(""))
        self.make("render-recent/", age_hours=2)
        self.run_command("--hours", "1")
        self.assertEqual(self.remaining(), [])

    def test_dry_run_lists_and_keeps(self):
        os.makedirs(media_path(""))
        self.make("Krisenliste_01_07_2025.pdf")
        self.make("render-abandoned/", age_hours=25)

        out = self.run_command("--dry-run")

        self.assertEqual(self.remaining(), ["Krisenliste_01_07_2025.pdf", "render-abandoned"])
        self.assertIn("Krisenliste_01_07_2025.pdf\n", out)
        self.assertIn("render-abandoned\n", out)
        self.assertIn("Would delete 2 entries.", out)

    def test_another_master_deleting_at_the_same_time(self):
        """A file another run removed first is skipped, and counted by that run only."""
        os.makedirs(media_path(""))
        self.make("Krisenliste_01_07_2025.pdf", "termine.xlsx")

        def removed_by_the_other_run(path):
            os.unlink(path)
            raise FileNotFoundError(path)

        removals = iter([removed_by_the_other_run, os.remove])
        with mock.patch(
            "contrib.management.commands.discard_old_renders.os.remove",
            side_effect=lambda path: next(removals)(path),
        ):
            out = self.run_command()

        self.assertEqual(self.remaining(), [])
        self.assertEqual(out, "Deleted 1 entries.\n")

    def test_what_could_not_be_deleted_is_not_counted(self):
        os.makedirs(media_path(""))
        self.make("termine.xlsx")
        self.make("render-abandoned/", age_hours=25)

        # ``rmtree`` ignores errors, so one that fails leaves the directory without a word.
        with mock.patch("contrib.management.commands.discard_old_renders.shutil.rmtree"):
            out = self.run_command("-v", "2")

        self.assertEqual(self.remaining(), ["render-abandoned"])
        self.assertEqual(out, "termine.xlsx\nDeleted 1 entries.\n")

    def test_verbose_lists_what_was_deleted(self):
        os.makedirs(media_path(""))
        self.make("termine.xlsx")
        out = self.run_command("-v", "2")
        self.assertEqual(out, "termine.xlsx\nDeleted 1 entries.\n")


class FailedExportTestCase(TestCase):
    """A spreadsheet export that fails leaves no render directory behind."""

    def test_group_overview(self):
        groups = mock.Mock()
        groups.prefetch_related.side_effect = RuntimeError
        spy, created = spy_render_dirs("members.excel.new_render_dir")
        with spy, self.assertRaises(RuntimeError):
            generate_group_overview(groups)
        assert_discarded(self, created)

    def test_ljp_vbk(self):
        excursion = Freizeit.objects.create(
            name="Seminar",
            kilometers_traveled=0,
            tour_type=GEMEINSCHAFTS_TOUR,
            tour_approach=MUSKELKRAFT_ANREISE,
            difficulty=1,
            date=datetime.datetime(2026, 7, 1, 8, 0, tzinfo=datetime.UTC),
            end=datetime.datetime(2026, 7, 3, 18, 0, tzinfo=datetime.UTC),
        )
        LJPProposal.objects.create(
            title="Seminar", category=LJPProposal.LJP_STAFF_TRAINING, excursion=excursion
        )
        spy, created = spy_render_dirs("members.excel.new_render_dir")
        with (
            spy,
            mock.patch("openpyxl.workbook.workbook.Workbook.save", side_effect=OSError),
            self.assertRaises(OSError),
        ):
            generate_ljp_vbk(excursion)
        assert_discarded(self, created)

    def test_termin_overview(self):
        def termine():
            raise RuntimeError
            yield

        spy, created = spy_render_dirs("ludwigsburgalpin.excel.new_render_dir")
        with spy, self.assertRaises(RuntimeError):
            generate_termin_overview(termine())
        assert_discarded(self, created)
