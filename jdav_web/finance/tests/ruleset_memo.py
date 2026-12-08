"""``load`` remembers a ruleset by the hash of its whole source closure.

The whitelist is what stands between a section's Python and the process, so
what these pin is what the memo may skip and what it may not: it answers only
for the exact text that already passed the check and loaded, any change to the
text is checked from scratch, and a refusal, a failure or an unchecked load is
never remembered. And the figures come out exactly as they did before, for
statements under rulesets that differ in their numbers and in their code.
"""

import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.test import override_settings
from django.test import SimpleTestCase
from django.test import TestCase
from finance.engine import import_from_directory
from finance.engine import load
from finance.engine import read_sources
from finance.engine import reference_directory
from finance.engine import loader
from finance.engine.errors import RulesetRejected
from finance.engine.imports import check_sources
from finance.models import Statement
from finance.tests.approval import TWO_SIGNATURES
from finance.tests.parity import AWKWARD_PARAMETERS
from finance.tests.parity import build
from finance.tests.parity import HEIDELBERG_PARAMETERS
from finance.tests.parity import SCENARIOS
from finance.tests.store import ANGRY_SOURCES

#: Passes the whitelist if never checked, and is refused when it is.
PEEKING = "\n\ndef _peek():\n    return open\n"


def edited(sources, path, addition):
    """``sources`` with ``addition`` appended to the file at ``path``."""
    return dict(sources, **{path: sources[path] + addition})


class Unremembering(dict):
    """A :data:`~finance.engine.loader._LOADED` that never remembers: ``load`` as it was."""

    def __setitem__(self, key, value):
        pass


class MemoTestCase:
    """Starts with an empty memo and counts the whitelist runs."""

    def setUp(self):
        super().setUp()
        remembered = dict(loader._LOADED)
        loader._LOADED.clear()
        self.addCleanup(loader._LOADED.update, remembered)
        self.addCleanup(loader._LOADED.clear)
        checks = patch("finance.engine.loader.check_sources", wraps=check_sources)
        self.check = checks.start()
        self.addCleanup(checks.stop)


class LoadMemoTestCase(MemoTestCase, SimpleTestCase):
    def setUp(self):
        super().setUp()
        self.sources = read_sources(reference_directory())

    def test_a_checked_closure_is_loaded_once(self):
        first = load(self.sources)
        self.assertIs(load(dict(self.sources)), first)
        self.assertEqual(self.check.call_count, 1)

    def test_a_changed_file_is_checked_again(self):
        first = load(self.sources)
        changed = load(edited(self.sources, "__init__.py", "\n# edited\n"))
        self.assertIsNot(changed, first)
        self.assertEqual(self.check.call_count, 2)

    def test_a_changed_file_that_breaks_the_whitelist_is_refused(self):
        load(self.sources)
        forbidden = edited(self.sources, "__init__.py", "\nimport os\n")
        for _attempt in range(2):
            with self.assertRaisesMessage(RulesetRejected, "may not import os"):
                load(forbidden)
        self.assertEqual(self.check.call_count, 3, "a refusal is not remembered")

    def test_a_renamed_file_is_a_different_closure(self):
        helper = dict(self.sources, **{"helper.py": "X = 1\n"})
        renamed = dict(self.sources, **{"other.py": "X = 1\n"})
        self.assertIsNot(load(renamed), load(helper))
        self.assertEqual(self.check.call_count, 2)

    def test_an_unchecked_load_is_not_remembered(self):
        peeking = edited(self.sources, "__init__.py", PEEKING)
        load(peeking, check=False)
        self.check.assert_not_called()
        self.assertEqual(loader._LOADED, {})
        with self.assertRaisesMessage(RulesetRejected, "may not use open"):
            load(peeking)

    def test_an_unchecked_load_does_not_read_the_memo(self):
        load(self.sources)
        with patch.object(loader, "import_module", wraps=loader.import_module) as imports:
            load(self.sources, check=False)
        imports.assert_called_once()

    def test_a_closure_that_raises_is_not_remembered(self):
        for _attempt in range(2):
            with self.assertRaisesMessage(ValueError, "kaputt"):
                load(ANGRY_SOURCES)
        self.assertEqual(self.check.call_count, 2)
        self.assertEqual(loader._LOADED, {})

    def test_the_memo_is_bounded(self):
        closures = [edited(self.sources, "__init__.py", f"\n# {n}\n") for n in range(3)]
        with patch.object(loader, "LOADED_MAX", 2):
            for sources in closures:
                load(sources)
        self.assertEqual(len(loader._LOADED), 2)
        self.assertNotIn(loader.source_hash(closures[0]), loader._LOADED, "the oldest goes")
        load(closures[0])
        self.assertEqual(self.check.call_count, 4)


#: Every figure a statement's pages and documents read off its rules.
FIGURES = (
    "total",
    "total_theoretic",
    "total_allowance",
    "total_subsidies",
    "total_org_fee",
    "total_org_fee_theoretical",
    "paid_ljp_contributions",
    "allowances_paid",
    "allowance_per_yl",
    "allowance_to_valid",
    "transportation_per_yl",
    "nights_per_yl",
    "euro_per_km",
    "real_night_cost",
    "real_staff_count",
    "theoretical_total_staff",
)


class MemoisedFiguresTestCase(MemoTestCase, TestCase):
    """Statements under four rulesets come out the same with and without the memo."""

    def setUp(self):
        super().setUp()
        self.statements = []
        with TemporaryDirectory() as directory:
            edited_copy = Path(directory) / "edited"
            shutil.copytree(reference_directory(), edited_copy)
            with open(edited_copy / "__init__.py", "a", encoding="utf-8") as source:
                source.write("\n# The same rules, a different text.\n")
            two_signatures = Path(directory) / "two"
            two_signatures.mkdir()
            (two_signatures / "__init__.py").write_text(TWO_SIGNATURES, encoding="utf-8")
            rulesets = (
                (HEIDELBERG_PARAMETERS, reference_directory()),
                (AWKWARD_PARAMETERS, reference_directory()),
                (AWKWARD_PARAMETERS, edited_copy),
                (HEIDELBERG_PARAMETERS, two_signatures),
            )
            for parameters, directory in rulesets:
                with override_settings(**parameters):
                    _row, problems = import_from_directory(directory)
                    self.assertEqual(problems, [])
                    self.statements += [build(scenario).pk for scenario in SCENARIOS]
        hashes = {s.ruleset_snapshot["hash"] for s in Statement.objects.all()}
        self.assertEqual(len(hashes), 4, "each statement is bound to the ruleset of its batch")

    def figures(self):
        figures = {}
        for pk in self.statements:
            statement = Statement.objects.get(pk=pk)
            figures[pk] = (
                statement.rule_result,
                {name: getattr(statement, name) for name in FIGURES},
            )
        return figures

    def test_the_figures_do_not_move(self):
        with patch.object(loader, "_LOADED", Unremembering()):
            self.check.reset_mock()
            before = self.figures()
            unmemoised = self.check.call_count
        self.assertGreater(unmemoised, len(self.statements), "checked on every load, as before")

        loader._LOADED.clear()
        self.check.reset_mock()
        cold = self.figures()
        self.assertEqual(self.check.call_count, 3, "once per source text: two share one")
        warm = self.figures()
        self.assertEqual(self.check.call_count, 3)

        self.assertEqual(cold, before)
        self.assertEqual(warm, before)
        totals = {figures["total"] for _result, figures in before.values()}
        self.assertGreater(len(totals), 5, "and the statements are not all alike")
