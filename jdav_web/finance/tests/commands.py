"""The commands and the poll task the store brings with it.

Between them they are how a section's rules get from a pull request into an
instance without a release: ``importruleset`` at every container start,
``checkruleset`` in the section's own CI and ``verifyrulesets`` from beat. What
a treasurer does by hand (import, and try a version against a real statement)
is in the API, see ``api_rulesets``.
"""

from decimal import Decimal
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import override_settings
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from django_celery_beat.models import PeriodicTask
from finance.engine import reference_directory
from finance.engine import verify
from finance.engine.versions import active_version
from finance.models import Bill
from finance.models import Statement
from finance.store import RuleSet
from finance.tasks import ensure_poll_task
from finance.tasks import ensure_verify_task
from finance.tasks import import_ruleset
from finance.tasks import POLL_TASK_NAME
from finance.tasks import statements_to_verify
from finance.tasks import verify_rulesets
from finance.tasks import VERIFY_TASK_NAME
from members.models import MALE
from members.models import Member

#: A ruleset nobody should be able to import.
REFUSED = "import socket\nruleset = None\n"


def refused_package(directory):
    (Path(directory) / "__init__.py").write_text(REFUSED, encoding="utf-8")
    return Path(directory)


class ImportRulesetCommandTestCase(TestCase):
    def test_importing_the_configured_ruleset(self):
        RuleSet.objects.all().delete()
        out = StringIO()
        call_command("importruleset", stdout=out)
        self.assertIn("the reference ruleset is active", out.getvalue())
        self.assertIsNotNone(active_version())

    def test_importing_a_named_package_records_where_it_came_from(self):
        out = StringIO()
        # A different number makes it a different version, which is the only
        # way a second import of the same sources stores anything new.
        with override_settings(ALLOWANCE_PER_DAY=24):
            call_command(
                "importruleset",
                str(reference_directory()),
                "--revision=deadbeef",
                "--name=heidelberg-24",
                stdout=out,
            )
        row = RuleSet.objects.get(revision="deadbeef")
        self.assertEqual(row.name, "heidelberg-24")
        self.assertEqual(active_version(), row)
        self.assertIn("is active", out.getvalue())

    def test_a_package_that_is_not_there(self):
        with self.assertRaises(CommandError) as caught:
            call_command("importruleset", "/nowhere/at/all")
        self.assertIn("not a directory", str(caught.exception))

    def test_a_package_that_fails_its_checks_leaves_the_previous_one_active(self):
        before = active_version()
        err = StringIO()
        with TemporaryDirectory() as directory:
            with self.assertRaises(CommandError):
                call_command("importruleset", str(refused_package(directory)), stderr=err)
        self.assertIn("was NOT activated", err.getvalue())
        self.assertIn("may not import socket", err.getvalue())
        self.assertIn("the active version is still", err.getvalue())
        self.assertEqual(active_version(), before)

    def test_without_any_version_the_failure_says_so(self):
        RuleSet.objects.all().delete()
        err = StringIO()
        with TemporaryDirectory() as directory:
            with self.assertRaises(CommandError):
                call_command("importruleset", str(refused_package(directory)), stderr=err)
        self.assertIn("no version is active", err.getvalue())

    @override_settings(FINANCE_RULESET_POLL_MINUTES=15)
    def test_the_schedule_is_installed_even_when_the_package_does_not_compile(self):
        """The deployment that most needs the nightly check is the broken one.

        Both beat entries used to be installed after the import, on the
        success path, so a section whose package fails to compile got neither
        — no hourly retry that would pick the fix up, and no ``verifyrulesets``
        at all, which is the only thing standing behind ``RuleSet``
        immutability against a stray ``QuerySet.update()``. The entrypoint's
        ``|| true`` then hid the whole thing.
        """
        err = StringIO()
        with TemporaryDirectory() as directory:
            with self.assertRaises(CommandError):
                call_command("importruleset", str(refused_package(directory)), stderr=err)
        self.assertEqual(PeriodicTask.objects.get(name=POLL_TASK_NAME).interval.every, 15)
        self.assertTrue(PeriodicTask.objects.filter(name=VERIFY_TASK_NAME).exists())

    @override_settings(FINANCE_RULESET_POLL_MINUTES=15)
    def test_the_import_keeps_the_poll_in_step_with_the_setting(self):
        call_command("importruleset", stdout=StringIO())
        task = PeriodicTask.objects.get(name=POLL_TASK_NAME)
        self.assertEqual(task.interval.every, 15)
        self.assertTrue(PeriodicTask.objects.filter(name=VERIFY_TASK_NAME).exists())
        self.assertEqual(task.task, "finance.tasks.import_ruleset")


class CheckRulesetCommandTestCase(TestCase):
    def test_the_reference_ruleset_passes_with_a_fuzz_run(self):
        out = StringIO()
        call_command("checkruleset", "--fuzz=20", "--seed=1", stdout=out)
        self.assertIn("passes its imports and its cases, and 20 random statements", out.getvalue())

    def test_the_reference_ruleset_passes_without_one(self):
        out = StringIO()
        call_command("checkruleset", str(reference_directory()), stdout=out)
        self.assertIn("passes its imports and its cases", out.getvalue())

    def test_a_package_that_is_not_there(self):
        with self.assertRaises(CommandError):
            call_command("checkruleset", "/nowhere/at/all")

    def test_a_package_that_does_not_pass(self):
        err = StringIO()
        with TemporaryDirectory() as directory:
            with self.assertRaises(CommandError) as caught:
                call_command("checkruleset", str(refused_package(directory)), stderr=err)
        self.assertIn("not fit to import", str(caught.exception))
        self.assertIn("may not import socket", err.getvalue())


class VerifyRulesetsCommandTestCase(TestCase):
    def test_what_is_stored_verifies(self):
        out = StringIO()
        call_command("verifyrulesets", stdout=out)
        self.assertIn("verified", out.getvalue())

    def test_a_tampered_version_fails_the_command(self):
        row = active_version()
        RuleSet.objects.filter(pk=row.pk).update(sources={"__init__.py": "x = 1\n"})
        err = StringIO()
        with self.assertRaises(CommandError) as caught:
            call_command("verifyrulesets", "--sample=1", stderr=err)
        self.assertIn("problems with what is stored", str(caught.exception))
        self.assertIn("do not match the stored manifest", err.getvalue())

    def test_a_snapshot_that_will_not_load_is_reported_rather_than_raised(self):
        """The audit's two callers, and why the narrow catch was wrong for both.

        ``verify`` is the whole body of ``finance.tasks.verify_rulesets``,
        daily from beat, as well as of this command. Catching only the two
        exceptions a *refused* snapshot raises let everything else out of the
        replay loop — the renamed ``kompass.rules`` of #553 among them — so
        the command died with a traceback instead of listing what is wrong,
        and the task errored having audited **nothing**: the one detector that
        would notice a settled statement whose rows no longer mean what they
        say. Reported, the command is still loud, because a non-empty list is
        a ``CommandError`` here.
        """
        member = Member.objects.create(
            prename="Anna", lastname="Test", email="a@localhost", gender=MALE
        )
        statement = Statement.objects.create(short_description="Alt")
        Bill.objects.create(
            statement=statement,
            short_description="Seil",
            amount=Decimal("10.00"),
            costs_covered=True,
            paid_by=member,
        )
        statement.submit(submitter=member)
        statement.status = Statement.CONFIRMED
        statement.save()
        Statement.objects.filter(pk=statement.pk).update(
            ruleset_snapshot=dict(
                statement.ruleset_snapshot,
                sources={"__init__.py": "from kompass.rules import Gone\n"},
            )
        )
        err = StringIO()
        with self.assertRaises(CommandError) as caught:
            call_command("verifyrulesets", stderr=err)
        self.assertIn("problems with what is stored", str(caught.exception))
        self.assertIn("ImportError", err.getvalue())
        self.assertIn("Gone", err.getvalue())
        with self.assertLogs("finance.tasks", level="ERROR"):
            self.assertGreater(verify_rulesets(), 0, "and beat gets an answer at all")


class VerifyQueriesTestCase(TestCase):
    """The daily audit reads the statements in bulk, however many there are."""

    def queries(self, count):
        Statement.objects.bulk_create(
            Statement(short_description="Fahrt {}".format(n)) for n in range(count)
        )
        with CaptureQueriesContext(connection) as ctx:
            self.assertEqual(verify(statements_to_verify(), sample=0), [])
        return len(ctx.captured_queries)

    def test_the_queries_do_not_grow_with_the_statements(self):
        few = self.queries(2)
        self.assertEqual(self.queries(6), few)


class DumpRulesetCommandTestCase(TestCase):
    def test_dumping_a_version(self):
        row = active_version()
        out = StringIO()
        call_command("dumpruleset", row.short_hash, stdout=out)
        printed = out.getvalue()
        self.assertIn(row.short_hash, printed)
        self.assertIn("ALLOWANCE_PER_DAY = 22", printed)
        self.assertIn("__init__.py", printed)
        # Both times, labelled: an auditor reading a version from two years
        # ago needs when its rules were in force *and* when Kompass applied
        # them, which are the same instant only until a correction is
        # backdated (#560).
        self.assertIn("(valid time)", printed)
        self.assertIn("(transaction time)", printed)
        self.assertIn("to —", printed, "an active version has neither end")

    def test_dumping_a_version_that_is_no_longer_applied(self):
        """The two ends, and they are not the same date.

        The version was in force until the correction's own date and Kompass
        went on applying it until the import — which is the pair that one
        column could not hold.
        """
        row = active_version()
        row.retire(when=timezone.now() - timezone.timedelta(days=60))
        out = StringIO()
        call_command("dumpruleset", row.short_hash, stdout=out)
        printed = out.getvalue()
        self.assertIn(f"to {row.valid_to}", printed)
        self.assertIn(f"to {row.retired_at:%Y-%m-%d %H:%M} (transaction time)", printed)

    def test_dumping_one_file_of_a_version(self):
        row = active_version()
        out = StringIO()
        call_command("dumpruleset", row.hash, "--path=__init__.py", stdout=out)
        self.assertIn("class HeidelbergRules", out.getvalue())

    def test_dumping_a_version_that_was_refused_shows_why(self):
        with TemporaryDirectory() as directory:
            with self.assertRaises(CommandError):
                call_command("importruleset", str(refused_package(directory)), stderr=StringIO())
        row = RuleSet.objects.get(state=RuleSet.DRAFT)
        out = StringIO()
        call_command("dumpruleset", row.short_hash, stdout=out)
        self.assertIn("problem:", out.getvalue())

    def test_a_hash_nobody_stored(self):
        with self.assertRaises(CommandError):
            call_command("dumpruleset", "0" * 12)

    def test_a_file_the_version_does_not_have(self):
        row = active_version()
        with self.assertRaises(CommandError) as caught:
            call_command("dumpruleset", row.hash, "--path=nope.py")
        self.assertIn("__init__.py", str(caught.exception))


class PollTaskTestCase(TestCase):
    def test_the_task_imports_the_configured_ruleset(self):
        RuleSet.objects.all().delete()
        self.assertEqual(import_ruleset(), active_version().hash)

    def test_the_task_reports_a_package_that_is_not_there(self):
        with override_settings(FINANCE_RULESET="nowhere", CONFIG_DIR_PATH="/tmp"):
            with self.assertLogs("finance.tasks", level="WARNING"):
                self.assertEqual(import_ruleset(), "")

    def test_the_task_complains_about_a_package_that_fails(self):
        with TemporaryDirectory() as directory:
            refused_package(directory)
            with override_settings(FINANCE_RULESET="", CONFIG_DIR_PATH=""):
                with override_settings(
                    FINANCE_RULESET=Path(directory).name,
                    CONFIG_DIR_PATH=str(Path(directory).parent),
                ):
                    with self.assertLogs("finance.tasks", level="ERROR"):
                        import_ruleset()

    def test_the_verification_is_scheduled_and_reports_what_it_finds(self):
        """The detector behind the store's immutability, actually scheduled.

        `RuleSet.save` refuses the ordinary edit; this notices a row that got
        past it — a `QuerySet.update()`, a hand-edited dump — and a settled
        payout that no longer reproduces.
        """
        task = ensure_verify_task()
        self.assertEqual(task.interval.every, 24)
        self.assertEqual(task.task, "finance.tasks.verify_rulesets")
        self.assertEqual(verify_rulesets(), 0)
        row = active_version()
        RuleSet.objects.filter(pk=row.pk).update(sources={"__init__.py": "x = 1\n"})
        with self.assertLogs("finance.tasks", level="ERROR"):
            self.assertGreater(verify_rulesets(), 0)
        self.assertIsNone(ensure_verify_task(0))
        self.assertFalse(PeriodicTask.objects.filter(name=VERIFY_TASK_NAME).exists())

    def test_the_poll_entry_follows_the_setting(self):
        self.assertIsNone(ensure_poll_task(0))
        self.assertFalse(PeriodicTask.objects.filter(name=POLL_TASK_NAME).exists())
        task = ensure_poll_task(30)
        self.assertEqual(task.interval.every, 30)
        again = ensure_poll_task(60)
        self.assertEqual(again.pk, task.pk)
        self.assertEqual(again.interval.every, 60)
        self.assertIsNone(ensure_poll_task(0))
        self.assertFalse(PeriodicTask.objects.filter(name=POLL_TASK_NAME).exists())
