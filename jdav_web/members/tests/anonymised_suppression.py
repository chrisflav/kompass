"""The suppression algorithm of the anonymised tables, tested on random tables."""

import math
import random
from collections import defaultdict

from django.core import checks
from django.test import override_settings
from django.test import SimpleTestCase
from members import lp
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


def participant_problem(rng, excursions=None):
    """Random ``excursion-participants``, with as many participants as the year's
    ``excursions`` rows allow: at least the largest row, at most all of them."""
    grid = {(b, g): rng.choice([0, 1, 2, 4, 7]) for b in BANDS for g in GENDER_NAMES}
    if excursions is not None:
        rows = [
            c.persons
            for (t, _r, column), c in excursions.items()
            if (t, column) == (EXCURSIONS, YEAR)
        ]
        total = sum(grid.values())
        while not max(rows) <= total <= sum(rows):
            key = rng.choice(sorted(grid))
            change = 1 if total < max(rows) else -1 if grid[key] else 0
            grid[key] += change
            total += change
    cells = {}
    for band in BANDS + [TOTAL]:
        for gender in GENDER_NAMES + [TOTAL]:
            n = sum(v for (b, g), v in grid.items() if band in (b, TOTAL) and gender in (g, TOTAL))
            cells[(EXCURSION_PARTICIPANTS, band, gender)] = Cell(n)
    return cells


def attack(cells, suppressed, new=None):
    """``{(value, key): width}`` of the suppressed cells with events, for an agent
    who knows every published value and how the tables add up.

    Written apart from :func:`members.anonymised.relations` on purpose. With
    ``new``, the widths are those with every cell of ``new`` suppressed too.
    """
    if new is not None:
        suppressed = set(suppressed) | set(new)
    constraints = []

    def term(factor, value, key):
        if key not in suppressed:
            return {}, -factor * getattr(cells[key], value)
        if cells[key].has_events:
            return {(value, key): factor}, 0
        return {}, 0

    def add(terms, sense):
        coefficients, rhs = defaultdict(int), 0
        for factor, value, key in terms:
            found, constant = term(factor, value, key)
            for variable, a in found.items():
                coefficients[variable] += a
            rhs += constant
        constraints.append((dict(coefficients), sense, rhs))

    def adds_up(parts, total, value, exact):
        parts = [key for key in parts if key in cells]
        if total not in cells or not parts:
            return
        add([(1, value, key) for key in parts] + [(-1, value, total)], lp.EQ if exact else lp.GE)
        if not exact:
            for key in parts:
                add([(1, value, total), (-1, value, key)], lp.GE)

    rows = defaultdict(set)
    columns = defaultdict(set)
    for table, row, column in cells:
        rows[table].add(row)
        columns[table].add(column)
    for table in (KLETTERTREFF, EXCURSIONS):
        for row in rows[table]:
            quarters = [(table, row, q) for q in QUARTERS]
            adds_up(quarters, (table, row, YEAR), "added", True)
            adds_up(quarters, (table, row, YEAR), "persons", False)
    for column in columns[KLETTERTREFF]:
        groups = [(KLETTERTREFF, row, column) for row in rows[KLETTERTREFF] if row != ALL]
        adds_up(groups, (KLETTERTREFF, ALL, column), "added", True)
        adds_up(groups, (KLETTERTREFF, ALL, column), "persons", False)
    adds_up(
        [(EXCURSIONS, row, YEAR) for row in rows[EXCURSIONS]],
        (EXCURSION_PARTICIPANTS, TOTAL, TOTAL),
        "persons",
        False,
    )
    for band in BANDS + [TOTAL]:
        cells_of = [(EXCURSION_PARTICIPANTS, band, g) for g in GENDER_NAMES]
        adds_up(cells_of, (EXCURSION_PARTICIPANTS, band, TOTAL), "persons", True)
    for gender in GENDER_NAMES + [TOTAL]:
        cells_of = [(EXCURSION_PARTICIPANTS, b, gender) for b in BANDS]
        adds_up(cells_of, (EXCURSION_PARTICIPANTS, TOTAL, gender), "persons", True)
    for row in rows[MEMBERS_GROUP_AGE]:
        total = (MEMBERS_GROUP_AGE, row, TOTAL)
        adds_up([(MEMBERS_GROUP_AGE, row, b) for b in BANDS], total, "persons", True)
        adds_up([(MEMBERS_GROUP_GENDER, row, g) for g in GENDER_NAMES], total, "persons", True)
    targets = []
    for key in sorted(suppressed, key=cell_order):
        cell = cells[key]
        if not cell.has_events:
            continue
        targets.append(("persons", key))
        if cell.added is not None:
            targets.append(("added", key))
            add([(1, "added", key), (-1, "persons", key)], lp.GE)
            if cell.added <= cell.events * cell.persons:
                add([(cell.events, "persons", key), (-1, "added", key)], lp.GE)
    return {
        target: math.inf if high is None else math.floor(high) - math.ceil(low)
        for target, (low, high) in lp.ranges(constraints, targets)
    }


def shuffled(rng, mapping):
    items = list(mapping.items())
    rng.shuffle(items)
    return dict(items)


def klettertreff_year(rows):
    """The ``klettertreff`` cells of ``{group: [(attendances, attendees, sessions)] * 4}``,
    with all groups and the year."""
    cells = {}
    for group, quarters in rows.items():
        for column, values in zip(QUARTERS, quarters, strict=True):
            cells[(KLETTERTREFF, group, column)] = Cell(values[1], values[0], values[2])
    for column in QUARTERS:
        parts = [cells[(KLETTERTREFF, group, column)] for group in rows]
        cells[(KLETTERTREFF, ALL, column)] = add_up(parts)
    for row in [*rows, ALL]:
        cells[(KLETTERTREFF, row, YEAR)] = add_up([cells[(KLETTERTREFF, row, q)] for q in QUARTERS])
    return cells


def add_up(parts):
    return Cell(
        sum(c.persons for c in parts), sum(c.added for c in parts), sum(c.events for c in parts)
    )


def by_quarter(cells, k):
    """``suppress`` quarter by quarter, as the task freezes them, the year with
    the fourth: the suppressed cells and the last quarter's new cells."""
    fixed, suppressed = {}, set()
    for number, column in enumerate(QUARTERS):
        new = {
            key: cell
            for key, cell in cells.items()
            if key[2] == column or (number == 3 and key[2] not in QUARTERS)
        }
        hidden = suppress(new, fixed, {}, k)
        suppressed |= hidden
        fixed |= {key: (cell, key in hidden) for key, cell in new.items()}
    return suppressed, set(new)


class SuppressionTestCase(SimpleTestCase):
    def assertSafe(self, cells, suppressed, k, new=None):
        """No agent narrows a suppressed cell below ``k`` whole values more than
        suppressing every ``new`` cell (by default all) would; and none of
        fewer than ``k`` persons unless the events alone give it away."""
        found = attack(cells, suppressed)
        best = attack(cells, suppressed, cells if new is None else new)
        events = attack(cells, suppressed, cells)
        for target, width in found.items():
            if cells[target[1]].persons < k:
                self.assertGreaterEqual(width, min(k, events[target]), target)
            self.assertGreaterEqual(width, min(k, best[target]), target)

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
            self.assertSafe(cells, hidden, k)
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
            self.assertSafe(following, again, k)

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
            self.assertSafe(revised, again, k)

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

    def test_no_cell_of_an_event_year_can_be_narrowed(self):
        """Quarter by quarter as the task freezes them, then the year, then a revision."""
        rng = random.Random(7)
        for _run in range(RUNS // 3):
            k = rng.choice([3, 5])
            groups = rng.sample(range(1, 40), rng.randint(1, 4))
            quarters = {}
            fixed = {}
            for column in QUARTERS[:3]:
                new = event_quarter(rng, groups, column)
                hidden = suppress(new, fixed, {}, k)
                fixed |= {key: (cell, key in hidden) for key, cell in new.items()}
                every = {key: c for key, (c, _h) in fixed.items()}
                self.assertSafe(every, {key for key, (_c, h) in fixed.items() if h}, k, new)
                quarters |= new
            last = event_quarter(rng, groups, QUARTERS[3])
            quarters |= last
            years = year_cells(quarters)
            new = last | years | participant_problem(rng, years)
            hidden = suppress(new, fixed, {}, k)
            every = new | {key: c for key, (c, _h) in fixed.items()}
            suppressed = hidden | {key for key, (_c, h) in fixed.items() if h}
            self.assertSafe(every, suppressed, k, new)
            self.assertNoSmallCellPublished(every, suppressed, k)
            # A revision of the whole year.
            previous = {key: (key in suppressed, every[key].persons) for key in every}
            again = suppress(every, {}, previous, k, revision=True)
            self.assertLessEqual(suppressed, again)
            self.assertSafe(every, again, k)

    def test_a_total_cannot_hide_a_cell_its_other_line_gives_away(self):
        """Group 1 has one session in Q1 with 2 attendees, group 2 one session in
        each later quarter with 6. Counting a suppressed year or "all groups"
        cell as protection gave back group 1's year (all minus group 2's
        published quarters) and the Q1 total (the year minus later totals)."""
        cells = klettertreff_year(
            {
                1: [(2, 2, 1), (0, 0, 0), (0, 0, 0), (0, 0, 0)],
                2: [(0, 0, 0), (6, 6, 1), (6, 6, 1), (6, 6, 1)],
            }
        )
        suppressed, new = by_quarter(cells, 5)
        self.assertIn((KLETTERTREFF, 1, YEAR), suppressed)
        self.assertIn((KLETTERTREFF, ALL, QUARTERS[0]), suppressed)
        self.assertSafe(cells, suppressed, 5, new)
        self.assertSafe(cells, suppress(cells, {}, {}, 5), 5)

    def test_rows_and_columns_together_pin_no_cell(self):
        """Each line passed on its own, but together they pinned three cells to 0."""
        grid = {
            "under-10": (12, 8, 8),
            "10-11": (3, 0, 3),
            "12-13": (6, 4, 6),
            "14-15": (5, 4, 0),
            "16-17": (12, 3, 4),
            "18-26": (6, 12, 12),
            "27+": (12, 2, 5),
            "unknown": (2, 0, 0),
        }
        cells = {}
        for band in BANDS + [TOTAL]:
            for g, gender in enumerate(GENDER_NAMES + [TOTAL]):
                n = sum(
                    sum(values) if gender == TOTAL else values[g]
                    for b, values in grid.items()
                    if band in (b, TOTAL)
                )
                cells[(EXCURSION_PARTICIPANTS, band, gender)] = Cell(n)
        hidden = suppress(cells, {}, {}, 3)
        found = attack(cells, hidden)
        for band, gender in (("unknown", "diverse"), ("10-11", "female"), ("unknown", "female")):
            self.assertGreaterEqual(found[("persons", (EXCURSION_PARTICIPANTS, band, gender))], 3)
        self.assertSafe(cells, hidden, 3)

    def test_a_cell_its_published_quarters_give_away_is_no_partner(self):
        # Group 6 met only in Q1, published: its year is Q1, suppressed or not.
        cells = klettertreff_year(
            {
                6: [(18, 9, 4), (0, 0, 0), (0, 0, 0), (0, 0, 0)],
                8: [(16, 6, 2), (3, 1, 2), (25, 9, 1), (7, 3, 1)],
                10: [(0, 0, 0), (7, 3, 4), (5, 3, 1), (5, 4, 4)],
                11: [(4, 3, 4), (0, 0, 0), (4, 4, 4), (2, 1, 1)],
                21: [(0, 0, 0), (4, 4, 1), (12, 6, 2), (0, 0, 0)],
            }
        )
        suppressed, new = by_quarter(cells, 3)
        self.assertNotIn((KLETTERTREFF, 6, YEAR), suppressed)
        self.assertSafe(cells, suppressed, 3, new)

    def test_an_agent_recovers_no_cell_of_random_tables(self):
        """The audit's promise against an attacker of its own, on many small
        random problems of the kinds that failed before: Klettertreff years
        (by quarter and as one revision) and excursion participants."""
        rng = random.Random(12)
        for _run in range(RUNS // 3):
            k = rng.choice([3, 5])
            rows = {}
            for group in sorted(rng.sample(range(1, 30), rng.randint(2, 5))):
                rows[group] = []
                for _quarter in QUARTERS:
                    events = rng.choice([0, 1, 2, 4])
                    persons = 0 if events == 0 else rng.choice([1, 2, 3, 4, 6, 9])
                    rows[group].append((persons + rng.randint(0, 2 * persons), persons, events))
            cells = klettertreff_year(rows)
            suppressed, new = by_quarter(cells, k)
            self.assertSafe(cells, suppressed, k, new)
            self.assertSafe(cells, suppress(cells, {}, {}, k), k)
            cells = participant_problem(rng)
            self.assertSafe(cells, suppress(cells, {}, {}, k), k)

    def test_a_suppressed_total_is_a_hidden_member(self):
        cells = {
            (MEMBERS_GROUP_AGE, 1, "10-11"): Cell(3),
            (MEMBERS_GROUP_AGE, 1, "12-13"): Cell(9),
            (MEMBERS_GROUP_AGE, 1, TOTAL): Cell(12),
        }
        (line,) = (line for line in lines(cells) if line.order[0] == MEMBERS_GROUP_AGE)
        total = (MEMBERS_GROUP_AGE, 1, TOTAL)
        self.assertFalse(passes(line, cells, {total}, 5))
        self.assertTrue(passes(line, cells, {total, (MEMBERS_GROUP_AGE, 1, "10-11")}, 5))
        self.assertTrue(passes(line, cells, set(), 5))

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
