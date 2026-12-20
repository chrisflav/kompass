"""The suppression algorithm of the anonymised tables, tested on random tables."""

import random

from django.core import checks
from django.test import override_settings
from django.test import SimpleTestCase
from members.anonymised import ALL
from members.anonymised import BANDS
from members.anonymised import Cell
from members.anonymised import cell_order
from members.anonymised import column_order
from members.anonymised import GENDER_NAMES
from members.anonymised import lines
from members.anonymised import NONE
from members.anonymised import passes
from members.anonymised import row_order
from members.anonymised import suppress
from members.anonymised import TOTAL
from members.checks import check_anonymised_min_cell_size
from members.models.anonymised import EXCURSION_PARTICIPANTS
from members.models.anonymised import EXCURSIONS
from members.models.anonymised import KLETTERTREFF
from members.models.anonymised import MEMBERS_GROUP_AGE
from members.models.anonymised import MEMBERS_GROUP_GENDER

YEAR = "2026"
QUARTERS = [f"{YEAR}-Q{n}" for n in range(1, 5)]
RUNS = 150


def member_problem(rng, groups):
    """Random member tables whose group totals add up, as real ones do."""
    cells = {}
    for group in groups:
        bands = [rng.choice([0, 0, 1, 2, 3, 4, 5, 6, 8, 12]) for _band in BANDS]
        for band, n in zip(BANDS, bands, strict=True):
            cells[(MEMBERS_GROUP_AGE, group, band)] = Cell(n)
        total = sum(bands)
        cells[(MEMBERS_GROUP_AGE, group, TOTAL)] = Cell(total)
        split = sorted(rng.randint(0, total) for _gender in GENDER_NAMES[1:])
        for gender, n in zip(
            GENDER_NAMES, [split[0], split[1] - split[0], total - split[1]], strict=True
        ):
            cells[(MEMBERS_GROUP_GENDER, group, gender)] = Cell(n)
    return cells


def event_cell(rng):
    events = rng.choice([0, 1, 2, 5])
    persons = 0 if events == 0 else rng.choice([1, 2, 3, 4, 6, 9, 15])
    return Cell(persons, persons + rng.randint(0, 3 * persons), events)


def event_quarter(rng, groups, column):
    cells = {}
    for table, extra in ((KLETTERTREFF, ALL), (EXCURSIONS, NONE)):
        rows = {group: event_cell(rng) for group in groups}
        rows[extra] = event_cell(rng)
        if table == KLETTERTREFF:
            rows[ALL] = Cell(
                sum(c.persons for c in rows.values()) - rows[ALL].persons,
                sum(c.added for c in rows.values()) - rows[ALL].added,
                sum(c.events for c in rows.values()) - rows[ALL].events,
            )
        for row, cell in rows.items():
            cells[(table, row, column)] = cell
    return cells


def year_cells(quarters):
    """The year column and ``excursion-participants`` of four random quarters."""
    cells = {}
    for table, row, _column in quarters:
        key = (table, row, YEAR)
        if key in cells:
            continue
        parts = [quarters[(table, row, q)] for q in QUARTERS]
        cells[key] = Cell(
            sum(c.persons for c in parts), sum(c.added for c in parts), sum(c.events for c in parts)
        )
    return cells


def participant_problem(rng):
    cells = {}
    grid = {(b, g): rng.choice([0, 1, 2, 4, 7]) for b in BANDS for g in GENDER_NAMES}
    for band in BANDS + [TOTAL]:
        for gender in GENDER_NAMES + [TOTAL]:
            n = sum(v for (b, g), v in grid.items() if band in (b, TOTAL) and gender in (g, TOTAL))
            cells[(EXCURSION_PARTICIPANTS, band, gender)] = Cell(n)
    return cells


def shuffled(rng, mapping):
    items = list(mapping.items())
    rng.shuffle(items)
    return dict(items)


class SuppressionTestCase(SimpleTestCase):
    def assertLinesPass(self, cells, suppressed, k):
        for line in lines(cells):
            self.assertTrue(passes(line, cells, suppressed, k), line)

    def assertNoSmallCellPublished(self, cells, suppressed, k):
        for key, cell in cells.items():
            if key not in suppressed:
                self.assertGreaterEqual(cell.persons, k, key)

    def test_every_line_passes_for_member_tables(self):
        rng = random.Random(1)
        for _run in range(RUNS):
            k = rng.choice([3, 5, 7])
            cells = member_problem(rng, rng.sample(range(1, 40), rng.randint(1, 6)))
            hidden = suppress(cells, {}, {}, k)
            self.assertLinesPass(cells, hidden, k)
            self.assertNoSmallCellPublished(cells, hidden, k)

    def test_the_same_input_in_any_order_gives_the_same_output(self):
        rng = random.Random(2)
        for _run in range(RUNS // 3):
            cells = member_problem(rng, rng.sample(range(1, 40), 4))
            first = suppress(cells, {}, {}, 5)
            for _again in range(3):
                self.assertEqual(suppress(shuffled(rng, cells), {}, {}, 5), first)

    def test_no_cell_suppressed_in_the_previous_snapshot_is_published(self):
        rng = random.Random(3)
        for _run in range(RUNS):
            groups = rng.sample(range(1, 40), 4)
            k = 5
            cells = member_problem(rng, groups)
            hidden = suppress(cells, {}, {}, k)
            previous = {key: (key in hidden, cells[key].persons) for key in cells}
            following = member_problem(rng, groups)
            again = suppress(following, {}, previous, k)
            self.assertLessEqual(hidden, again)
            self.assertLinesPass(following, again, k)

    def test_a_revision_suppresses_changes_of_one_to_k_minus_one(self):
        rng = random.Random(4)
        k = 5
        for _run in range(RUNS):
            groups = rng.sample(range(1, 40), 3)
            cells = member_problem(rng, groups)
            hidden = suppress(cells, {}, {}, k)
            previous = {
                key: (key in hidden, None if key in hidden else cells[key].persons) for key in cells
            }
            revised = member_problem(rng, groups)
            again = suppress(revised, {}, previous, k, revision=True)
            for key, cell in revised.items():
                was_hidden, published = previous[key]
                if was_hidden or 1 <= abs(cell.persons - published) <= k - 1:
                    self.assertIn(key, again)
            self.assertLinesPass(revised, again, k)

    def test_unchanged_cells_survive_a_revision(self):
        cells = member_problem(random.Random(5), [1, 2])
        hidden = suppress(cells, {}, {}, 5)
        previous = {key: (key in hidden, cells[key].persons) for key in cells}
        self.assertEqual(suppress(cells, {}, previous, 5, revision=True), hidden)

    def test_a_shared_group_total_is_suppressed_in_both_tables_or_neither(self):
        # One line keeps it for both: the gender table's total is the age table's.
        cells = member_problem(random.Random(6), [1])
        totals = [line.total for line in lines(cells)]
        self.assertEqual(totals, [(MEMBERS_GROUP_AGE, 1, TOTAL)] * 2)

    def test_every_line_of_an_event_year_passes(self):
        """Quarter by quarter as the task freezes them, then the year."""
        rng = random.Random(7)
        for _run in range(RUNS // 2):
            k = rng.choice([3, 5])
            groups = rng.sample(range(1, 40), rng.randint(1, 4))
            quarters = {}
            fixed = {}
            for column in QUARTERS[:3]:
                new = event_quarter(rng, groups, column)
                hidden = suppress(new, fixed, {}, k)
                self.assertLinesPass(new | {key: c for key, (c, _h) in fixed.items()}, hidden, k)
                fixed |= {key: (cell, key in hidden) for key, cell in new.items()}
                quarters |= new
            last = event_quarter(rng, groups, QUARTERS[3])
            quarters |= last
            new = last | year_cells(quarters) | participant_problem(rng)
            hidden = suppress(new, fixed, {}, k)
            every = new | {key: c for key, (c, _h) in fixed.items()}
            suppressed = hidden | {key for key, (_c, h) in fixed.items() if h}
            self.assertLinesPass(every, suppressed, k)
            self.assertNoSmallCellPublished(every, suppressed, k)
            # A revision of the whole year: every line passes again.
            previous = {key: (key in suppressed, every[key].persons) for key in every}
            again = suppress(every, {}, previous, k, revision=True)
            self.assertLessEqual(suppressed, again)
            self.assertLinesPass(every, again, k)

    def test_the_lines_of_an_event_year(self):
        cells = event_quarter(random.Random(8), [1, 2], QUARTERS[0])
        cells |= event_quarter(random.Random(9), [1, 2], QUARTERS[1])
        # Without the year, only the Klettertreff columns add up (to all groups).
        self.assertEqual(
            [(line.total, len(line.cells)) for line in lines(cells)],
            [((KLETTERTREFF, ALL, q), 2) for q in QUARTERS[:2]],
        )

    def test_a_cell_without_events_counts_as_published(self):
        cells = {
            (KLETTERTREFF, 1, QUARTERS[0]): Cell(0, 0, 0),
            (KLETTERTREFF, 2, QUARTERS[0]): Cell(9, 20, 3),
            (KLETTERTREFF, ALL, QUARTERS[0]): Cell(9, 20, 3),
        }
        self.assertEqual(suppress(cells, {}, {}, 5), {(KLETTERTREFF, 1, QUARTERS[0])})

    def test_a_lone_small_cell_takes_the_smallest_partner(self):
        # 3 of a group: suppressed, and with it the smallest other cell with
        # members, on a tie the earlier band.
        cells = {(MEMBERS_GROUP_AGE, 1, band): Cell(0) for band in BANDS}
        cells[(MEMBERS_GROUP_AGE, 1, "10-11")] = Cell(3)
        cells[(MEMBERS_GROUP_AGE, 1, "12-13")] = Cell(9)
        cells[(MEMBERS_GROUP_AGE, 1, "14-15")] = Cell(9)
        cells[(MEMBERS_GROUP_AGE, 1, TOTAL)] = Cell(21)
        hidden = suppress(cells, {}, {}, 5)
        self.assertIn((MEMBERS_GROUP_AGE, 1, "12-13"), hidden)
        self.assertNotIn((MEMBERS_GROUP_AGE, 1, "14-15"), hidden)

    def test_the_fixed_order(self):
        self.assertEqual(
            sorted([TOTAL, NONE, ALL, "12-13", 7, 3], key=row_order),
            [3, 7, "12-13", ALL, NONE, TOTAL],
        )
        self.assertEqual(
            sorted([TOTAL, YEAR, QUARTERS[1], QUARTERS[0], "male", "unknown"], key=column_order),
            ["unknown", "male", QUARTERS[0], QUARTERS[1], YEAR, TOTAL],
        )
        self.assertLess(
            cell_order((KLETTERTREFF, 1, QUARTERS[0])), cell_order((KLETTERTREFF, 2, QUARTERS[0]))
        )


class MinCellSizeCheckTestCase(SimpleTestCase):
    @override_settings(API_ANONYMISED_MIN_CELL_SIZE=2)
    def test_k_below_three_fails(self):
        errors = check_anonymised_min_cell_size(None)
        self.assertEqual([e.id for e in errors], ["members.E005"])
        self.assertIsInstance(errors[0], checks.Error)

    @override_settings(API_ANONYMISED_MIN_CELL_SIZE=3)
    def test_three_is_allowed(self):
        self.assertEqual(check_anonymised_min_cell_size(None), [])

    def test_the_default_is_five(self):
        from django.conf import settings

        self.assertEqual(settings.API_ANONYMISED_MIN_CELL_SIZE, 5)
