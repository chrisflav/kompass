"""The anonymised tables: raw counts, small-cell suppression and stored snapshots.

``/api/anonymised/`` serves only what is stored here, in
:class:`members.models.AnonymisedSnapshot`, and never computes a table on
request. :func:`take_snapshots` takes every snapshot that is due and missing
(the Celery task ``members.tasks.take_anonymised_snapshots`` runs it daily);
:func:`revise_members` and :func:`revise_events` write a revision (the command
``anonymised_snapshots``). Every snapshot is suppressed by :func:`suppress`.

The design, and why each rule is there, is the development manual's
"Anonymised access tokens"; the names here follow it. Quarters and years are
those of the local date in ``TIME_ZONE``.
"""

import datetime
import math
import re
from collections import defaultdict
from dataclasses import dataclass
from zoneinfo import ZoneInfo

from dateutil.relativedelta import relativedelta
from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from django.db import IntegrityError
from django.db import transaction
from django.db.models import Case
from django.db.models import CharField
from django.db.models import Count
from django.db.models import Max
from django.db.models import Q
from django.db.models import Value
from django.db.models import When
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from . import lp
from .models import AnonymisedSnapshot
from .models import AnonymisedSnapshotLock
from .models import DIVERSE
from .models import FEMALE
from .models import Freizeit
from .models import Group
from .models import Klettertreff
from .models import KlettertreffAttendee
from .models import MALE
from .models import Member
from .models import NewMemberOnList
from .models.anonymised import EVENT_TABLES
from .models.anonymised import EXCURSION_PARTICIPANTS
from .models.anonymised import EXCURSIONS
from .models.anonymised import KLETTERTREFF
from .models.anonymised import MEMBER_TABLES
from .models.anonymised import MEMBERS_GROUP_AGE
from .models.anonymised import MEMBERS_GROUP_GENDER

#: The version of the suppression code, stored with every snapshot.
ALGORITHM = "1"

#: (key, label, lowest age, age it ends before), youngest first: the JDAV age limits.
AGE_BANDS = [
    ("under-10", _("under 10"), None, 10),
    ("10-11", _("10 to 11"), 10, 12),
    ("12-13", _("12 to 13"), 12, 14),
    ("14-15", _("14 to 15"), 14, 16),
    ("16-17", _("16 to 17"), 16, 18),
    ("18-26", _("18 to 26"), 18, 27),
    ("27+", _("27 and over"), 27, None),
]
UNKNOWN = "unknown"
BANDS = [key for key, *_rest in AGE_BANDS] + [UNKNOWN]
BAND_LABELS = {key: label for key, label, *_rest in AGE_BANDS} | {UNKNOWN: _("unknown")}
GENDERS = {MALE: "male", FEMALE: "female", DIVERSE: "diverse"}
GENDER_NAMES = list(GENDERS.values())
GENDER_LABELS = {"male": _("male"), "female": _("female"), "diverse": _("diverse")}

ALL = "all"
NONE = "none"
TOTAL = "total"

#: How the persons, the added-up values and the events of each table are called.
PERSONS = {
    KLETTERTREFF: "attendees",
    EXCURSIONS: "participants",
    EXCURSION_PARTICIPANTS: "participants",
    MEMBERS_GROUP_AGE: "members",
    MEMBERS_GROUP_GENDER: "members",
}
ADDED = {KLETTERTREFF: "attendances", EXCURSIONS: "participations"}
EVENTS = {KLETTERTREFF: "sessions", EXCURSIONS: "excursions"}

#: A member snapshot is taken at most this long after its quarter, and revised as long.
MEMBER_GRACE = datetime.timedelta(days=14)

QUARTER_RE = re.compile(r"([0-9]{4})-Q([1-4])")
YEAR_RE = re.compile(r"[0-9]{4}")
#: A revision, limit or offset: ASCII digits only, as ``int`` takes others too,
#: and at most nine, so that ``int`` and every database take the value.
NUMBER_RE = re.compile(r"[0-9]{1,9}")


class SnapshotError(Exception):
    """A snapshot that cannot be taken or revised, with the reason why."""


def measures(table):
    """The names of a table's values, in the order a cell lists them."""
    return [name for name in (EVENTS.get(table), ADDED.get(table), PERSONS[table]) if name]


# Periods


@dataclass(frozen=True)
class Quarter:
    year: int
    number: int

    @classmethod
    def parse(cls, label):
        match = QUARTER_RE.fullmatch(label or "")
        return cls(int(match[1]), int(match[2])) if match else None

    @classmethod
    def of(cls, day):
        return cls(day.year, (day.month - 1) // 3 + 1)

    @property
    def label(self):
        return f"{self.year}-Q{self.number}"

    @property
    def start(self):
        return datetime.date(self.year, 3 * self.number - 2, 1)

    @property
    def next_start(self):
        return self.start + relativedelta(months=3)

    @property
    def last_day(self):
        return self.next_start - datetime.timedelta(days=1)

    @property
    def previous(self):
        return Quarter.of(self.start - datetime.timedelta(days=1))

    @property
    def ends(self):
        """When the quarter's last day ends, in ``TIME_ZONE``."""
        return local_midnight(self.next_start)


def local_midnight(day):
    return datetime.datetime.combine(day, datetime.time(), tzinfo=ZoneInfo(settings.TIME_ZONE))


def local_date(moment):
    return moment.astimezone(ZoneInfo(settings.TIME_ZONE)).date()


def year_quarters(year):
    return [Quarter(year, number) for number in range(1, 5)]


# Ordering: rows by group ID, then age bands, then "all", "none" and "total";
# columns age bands, genders, quarters, the year, the total.


def row_order(row):
    if isinstance(row, int):
        return (0, row)
    if row in BANDS:
        return (1, BANDS.index(row))
    return (2, [ALL, NONE, TOTAL].index(row))


def column_order(column):
    if column in BANDS:
        return (0, BANDS.index(column), 0)
    if column in GENDER_NAMES:
        return (1, GENDER_NAMES.index(column), 0)
    quarter = Quarter.parse(column)
    if quarter is not None:
        return (2, quarter.year, quarter.number)
    if YEAR_RE.fullmatch(column):
        return (3, int(column), 0)
    return (4, 0, 0)


def cell_order(key):
    table, row, column = key
    return (row_order(row), column_order(column), table)


# The suppression algorithm


@dataclass(frozen=True)
class Cell:
    """The raw counts of one cell: distinct persons, what adds up besides
    (attendances, participations), and its events (``None`` for a table that
    counts no events, whose cells always count as with events)."""

    persons: int
    added: int | None = None
    events: int | None = None

    @property
    def has_events(self):
        return self.events is None or self.events > 0


@dataclass(frozen=True)
class Line:
    """Cells adding up to a published ``total``; ``added`` whether their
    attendances or participations add up too, ``overlap`` whether a person
    may count in several of them (so that their distinct persons add up to
    at least the total, and none is more than it)."""

    order: tuple
    cells: tuple
    total: tuple
    added: bool
    overlap: bool


def lines(keys):
    """Every line among the cells ``keys`` (``(table, row, column)``), in the fixed order."""
    keys = set(keys)
    found = []

    def line(order, cells, total, added, overlap):
        cells = tuple(sorted((key for key in cells if key in keys), key=cell_order))
        if cells and total in keys:
            found.append(Line(order, cells, total, added, overlap))

    grid = defaultdict(lambda: (set(), set()))
    for table, row, column in keys:
        grid[table][0].add(row)
        grid[table][1].add(column)
    for table in (KLETTERTREFF, EXCURSIONS):
        rows, columns = grid[table]
        years = [c for c in columns if YEAR_RE.fullmatch(c)]
        for year in years:
            quarters = [q.label for q in year_quarters(int(year))]
            for row in rows:
                line(
                    (table, 0, row_order(row)),
                    [(table, row, q) for q in quarters],
                    (table, row, year),
                    True,
                    True,
                )
        if table == KLETTERTREFF:
            for column in columns:
                line(
                    (table, 1, column_order(column)),
                    [(table, row, column) for row in rows if isinstance(row, int)],
                    (table, ALL, column),
                    True,
                    True,
                )
        else:
            for year in years:
                line(
                    (table, 1, column_order(year)),
                    [(table, row, year) for row in rows],
                    (EXCURSION_PARTICIPANTS, TOTAL, TOTAL),
                    False,
                    True,
                )
    table = EXCURSION_PARTICIPANTS
    for row in BANDS + [TOTAL]:
        line(
            (table, 0, row_order(row)),
            [(table, row, g) for g in GENDER_NAMES],
            (table, row, TOTAL),
            False,
            False,
        )
    for column in GENDER_NAMES + [TOTAL]:
        line(
            (table, 1, column_order(column)),
            [(table, b, column) for b in BANDS],
            (table, TOTAL, column),
            False,
            False,
        )
    # The two member tables share their group totals, held by the age table.
    for row in grid[MEMBERS_GROUP_AGE][0] | grid[MEMBERS_GROUP_GENDER][0]:
        total = (MEMBERS_GROUP_AGE, row, TOTAL)
        line(
            (MEMBERS_GROUP_AGE, 0, row_order(row)),
            [(MEMBERS_GROUP_AGE, row, b) for b in BANDS],
            total,
            False,
            False,
        )
        line(
            (MEMBERS_GROUP_GENDER, 0, row_order(row)),
            [(MEMBERS_GROUP_GENDER, row, g) for g in GENDER_NAMES],
            total,
            False,
            False,
        )
    return sorted(found, key=lambda line: line.order)


def hidden_members(line, cells, suppressed):
    """The suppressed cells with events of ``line``, its total included."""
    return [key for key in (*line.cells, line.total) if key in suppressed and cells[key].has_events]


def passes(line, cells, suppressed, k):
    """Whether ``line`` on its own gives away none of its suppressed cells.

    A suppressed total is a hidden member like any other: a line with only
    one hidden member gives it away, the total included.
    """
    hidden = hidden_members(line, cells, suppressed)
    if not hidden:
        return True
    if len(hidden) < 2:
        return False
    if line.total in hidden:
        return True
    if sum(cells[key].persons for key in hidden) < k:
        return False
    return not line.added or sum(cells[key].added for key in hidden) >= k


def values_of(cell):
    """The values of ``cell`` that suppression hides: persons, and what adds up besides."""
    return ("persons",) if cell.added is None else ("persons", "added")


def relations(cells, suppressed, lines):
    """What an agent knows about the suppressed cells, as constraints for :func:`lp.ranges`.

    The variables are ``(value, key)`` of the suppressed cells with events;
    published values are known, and a cell without events is known to be 0.
    Each line's attendances or participations add up to its total where
    ``line.added``; its persons add up to the total, or, where they may
    overlap, to at least the total with none more than it. A cell's persons
    are at most its attendances, and these at most persons times events
    where the data keeps to that (a person attends an event once).
    """

    def constraint(terms, sense):
        coefficients, rhs = defaultdict(int), 0
        for factor, value, key in terms:
            if key not in suppressed:
                rhs -= factor * getattr(cells[key], value)
            elif cells[key].has_events:
                coefficients[(value, key)] += factor
        return dict(coefficients), sense, rhs

    found = []
    for line in lines:
        for value in ("added", "persons") if line.added else ("persons",):
            terms = [(1, value, key) for key in line.cells] + [(-1, value, line.total)]
            exact = value == "added" or not line.overlap
            found.append(constraint(terms, lp.EQ if exact else lp.GE))
        if line.overlap:
            for key in line.cells:
                found.append(constraint([(1, "persons", line.total), (-1, "persons", key)], lp.GE))
    for key in sorted(suppressed, key=cell_order):
        cell = cells[key]
        if cell.has_events and cell.added is not None:
            found.append(constraint([(1, "added", key), (-1, "persons", key)], lp.GE))
            if cell.added <= cell.events * cell.persons:
                found.append(constraint([(cell.events, "persons", key), (-1, "added", key)], lp.GE))
    return found


def bounds(cells, suppressed, targets, lines, k):
    """``((value, key), (smallest, largest))`` that :func:`relations` allow for
    the ``targets``, one after the other (``None`` if unbounded); a largest
    ``k`` or more above the smallest is only known to be reached."""
    return lp.ranges(relations(cells, suppressed, lines), targets, enough=k)


def targets_of(cells, keys):
    return [(value, key) for key in keys for value in values_of(cells[key])]


def width(low, high):
    """How far apart the smallest and the largest whole value in ``[low, high]`` lie."""
    return math.inf if high is None else math.floor(high) - math.ceil(low)


def changed_little(cell, published, k):
    """Whether a value of ``cell`` differs from the ``published`` one by 1 to ``k - 1``.

    The difference of a revision and the snapshot it revises would give that
    change: of a person's record, or a few attendances of a group's year.
    """
    return published is not None and any(
        1 <= abs(getattr(cell, value) - getattr(published, value)) < k for value in values_of(cell)
    )


def suppress(new_cells, fixed_cells, previous, k, revision=False):
    """The keys of the cells of ``new_cells`` to suppress.

    ``new_cells`` maps each cell published for the first time to its
    :class:`Cell`; ``fixed_cells`` maps the cells of earlier snapshots of the
    same revision set to ``(Cell, suppressed)``, with their counts as they are
    now (a suppressed value is never stored); ``previous`` maps the cells of
    the previous snapshot to ``(suppressed, published Cell or None)``. A
    ``revision`` also suppresses every cell whose persons, attendances or
    participations differ from the published ones by 1 to ``k - 1`` (see
    :func:`changed_little`). Nothing depends on the order of the mappings.

    Once every line passes, the audit bounds every suppressed cell over
    everything published (:func:`relations`); while one can take fewer than
    ``k + 1`` whole values, one more cell is suppressed.
    """
    cells = {key: cell for key, (cell, _hidden) in fixed_cells.items()} | dict(new_cells)
    new = set(new_cells)
    suppressed = {key for key, (_cell, hidden) in fixed_cells.items() if hidden}
    for key in sorted(new, key=cell_order):
        persons = new_cells[key].persons
        was_suppressed, published = previous.get(key, (False, None))
        if (
            persons < k
            or was_suppressed
            or (revision and changed_little(new_cells[key], published, k))
        ):
            suppressed.add(key)
    every_line = lines(cells)
    # A line of fixed cells only was decided when they were published.
    todo = [line for line in every_line if new & {line.total, *line.cells}]

    # What suppressing every new cell gives: no cell can be protected more,
    # and a new cell it still pins is as good as published.
    keys = sorted((key for key in suppressed | new if cells[key].has_events), key=cell_order)
    best = dict(bounds(cells, suppressed | new, targets_of(cells, keys), every_line, k))
    derived = {
        key
        for key in new
        if all(
            high is not None and low == high
            for (_value, other), (low, high) in best.items()
            if other == key
        )
    }

    def candidates(keys):
        return [
            key
            for key in keys
            if key in new and key not in suppressed and key not in derived and cells[key].has_events
        ]

    def smallest(keys):
        return min(keys, key=lambda key: (cells[key].persons, cell_order(key)))

    safe = set()

    while True:
        failing = next(
            (
                line
                for line in todo
                if not passes(line, cells, suppressed, k) and candidates((*line.cells, line.total))
            ),
            None,
        )
        if failing is not None:
            suppressed.add(smallest(candidates((*failing.cells, failing.total))))
            continue
        hidden = sorted((key for key in suppressed if cells[key].has_events), key=cell_order)
        unsafe = None
        # Suppressing one more cell only widens what is allowed: a value
        # once wide enough stays so, and is not bounded again.
        todo_targets = [t for t in targets_of(cells, hidden) if t not in safe]
        for target, found in bounds(cells, suppressed, todo_targets, every_line, k):
            if width(*found) < min(k, width(*best[target])):
                unsafe = target[1]
                break
            safe.add(target)
        if unsafe is None:
            return suppressed & new
        partners = sorted(
            {
                member
                for line in every_line
                if unsafe in (*line.cells, line.total)
                for member in (*line.cells, line.total)
            },
            key=cell_order,
        )
        choice = candidates(partners) or candidates(sorted(new, key=cell_order))
        if not choice:  # pragma: no cover - suppressing every new cell gives the required width
            raise SnapshotError(f"Cell {unsafe} cannot be protected.")
        suppressed.add(smallest(choice))


# Raw counts


def band_case(field, day):
    """The age band on ``day`` of the birth date in ``field``, as an expression."""
    whens = [When(**{f"{field}__isnull": True}, then=Value(UNKNOWN))]
    for key, _label, _low, ends in AGE_BANDS[:-1]:
        younger = day - relativedelta(years=ends)
        whens.append(When(**{f"{field}__gt": younger}, then=Value(key)))
    return Case(*whens, default=Value(AGE_BANDS[-1][0]), output_field=CharField())


def counted_members(last_day):
    """The members counted on ``last_day``: confirmed, active, joined and not left by then."""
    return Member.objects.filter(confirmed=True, active=True).filter(
        Q(leave_date__isnull=True) | Q(leave_date__gt=last_day),
        Q(join_date__isnull=True) | Q(join_date__lte=last_day),
    )


def member_cells(quarter):
    """The raw cells of both member tables of ``quarter``, as the data is now."""
    day = quarter.last_day
    members = counted_members(day).filter(group__isnull=False)
    cells = {}
    for group in Group.objects.values_list("pk", flat=True):
        cells[(MEMBERS_GROUP_AGE, group, TOTAL)] = Cell(0)
        for band in BANDS:
            cells[(MEMBERS_GROUP_AGE, group, band)] = Cell(0)
        for gender in GENDER_NAMES:
            cells[(MEMBERS_GROUP_GENDER, group, gender)] = Cell(0)
    by_band = (
        members.annotate(band=band_case("birth_date", day))
        .values_list("group", "band")
        .annotate(n=Count("pk", distinct=True))
    )
    for group, band, n in by_band:
        cells[(MEMBERS_GROUP_AGE, group, band)] = Cell(n)
    by_gender = members.values_list("group", "gender").annotate(n=Count("pk", distinct=True))
    for group, gender, n in by_gender:
        cells[(MEMBERS_GROUP_GENDER, group, GENDERS[gender])] = Cell(n)
    for group, n in members.values_list("group").annotate(n=Count("pk", distinct=True)):
        cells[(MEMBERS_GROUP_AGE, group, TOTAL)] = Cell(n)
    return cells


def excursions_between(start, end):
    return Freizeit.objects.filter(date__gte=local_midnight(start), date__lt=local_midnight(end))


def event_cells(column, start, end, groups):
    """The raw cells of ``klettertreff`` and ``excursions`` for the days ``start`` to ``end``."""
    cells = {}
    for group in groups:
        cells[(KLETTERTREFF, group, column)] = Cell(0, 0, 0)
        cells[(EXCURSIONS, group, column)] = Cell(0, 0, 0)
    sessions = Klettertreff.objects.filter(date__gte=start, date__lt=end)
    attendees = KlettertreffAttendee.objects.filter(klettertreff__in=sessions)
    count = dict(sessions.values_list("group").annotate(n=Count("pk")))
    for group, added, persons in attendees.values_list("klettertreff__group").annotate(
        a=Count("pk"), p=Count("member", distinct=True)
    ):
        cells[(KLETTERTREFF, group, column)] = Cell(persons, added, count.pop(group))
    for group, n in count.items():
        cells[(KLETTERTREFF, group, column)] = Cell(0, 0, n)
    every = attendees.aggregate(a=Count("pk"), p=Count("member", distinct=True))
    cells[(KLETTERTREFF, ALL, column)] = Cell(every["p"], every["a"], sessions.count())
    cells[(EXCURSIONS, NONE, column)] = Cell(0, 0, 0)
    for group, events, added, persons in (
        excursions_between(start, end)
        .values_list("groups")
        .annotate(
            e=Count("pk", distinct=True),
            a=Count("membersonlist", distinct=True),
            p=Count("membersonlist__member", distinct=True),
        )
    ):
        cells[(EXCURSIONS, NONE if group is None else group, column)] = Cell(persons, added, events)
    return cells


def participant_cells(year):
    """The raw cells of ``excursion-participants`` of ``year``."""
    day = datetime.date(year, 12, 31)
    excursions = excursions_between(datetime.date(year, 1, 1), datetime.date(year + 1, 1, 1))
    entries = NewMemberOnList.objects.filter(
        content_type=ContentType.objects.get_for_model(Freizeit),
        object_id__in=excursions.values("pk"),
    )
    counts = (
        Member.all_objects.filter(pk__in=entries.values("member"))
        .annotate(band=band_case("birth_date", day))
        .values_list("band", "gender")
        .annotate(n=Count("pk"))
    )
    table = EXCURSION_PARTICIPANTS
    persons = defaultdict(int)
    for band, gender, n in counts:
        for row in (band, TOTAL):
            for column in (GENDERS[gender], TOTAL):
                persons[(row, column)] += n
    return {
        (table, row, column): Cell(persons[(row, column)])
        for row in BANDS + [TOTAL]
        for column in GENDER_NAMES + [TOTAL]
    }


# Stored snapshots


def stored_cells(snapshots):
    """``{key: (suppressed, published Cell or None)}`` of stored ``snapshots``.

    The group total of ``members-group-gender`` is the one of
    ``members-group-age``, and is read from there.
    """
    found = {}
    for snapshot in snapshots:
        persons = PERSONS[snapshot.table]
        for cell in snapshot.cells:
            if snapshot.table == MEMBERS_GROUP_GENDER and cell["column"] == TOTAL:
                continue
            key = (snapshot.table, cell["row"], cell["column"])
            values = cell["values"]
            published = None
            if not cell["suppressed"]:
                published = Cell(
                    values[persons],
                    values.get(ADDED.get(snapshot.table)),
                    values.get(EVENTS.get(snapshot.table)),
                )
            found[key] = (cell["suppressed"], published)
    return found


def serialise(table, cells, suppressed):
    """A snapshot's ``cells``: the published values, ``null`` where suppressed."""
    out = []
    for key in sorted(cells, key=cell_order):
        _table, row, column = key
        cell = cells[key]
        hidden = key in suppressed
        values = {}
        if table in EVENTS:
            values[EVENTS[table]] = cell.events
            values[ADDED[table]] = None if hidden else cell.added
        values[PERSONS[table]] = None if hidden else cell.persons
        out.append({"row": row, "column": column, "suppressed": hidden, "values": values})
    return out


def build(cells, suppressed, period_of, revision, reason, now, k):
    """``cells`` as one unsaved snapshot per table and period (``period_of(key)``)."""
    by_snapshot = defaultdict(dict)
    hidden = set(suppressed)
    for key, cell in cells.items():
        table, row, column = key
        by_snapshot[(table, period_of(key))][key] = cell
        if table == MEMBERS_GROUP_AGE and column == TOTAL:
            # The shared group total, in the gender table too.
            twin = (MEMBERS_GROUP_GENDER, row, column)
            by_snapshot[(MEMBERS_GROUP_GENDER, period_of(key))][twin] = cell
            if key in suppressed:
                hidden.add(twin)
    return [
        AnonymisedSnapshot(
            table=table,
            period=period,
            year=int(period[:4]),
            revision=revision,
            reason=reason,
            taken_at=now,
            k=k,
            algorithm=ALGORITHM,
            cells=serialise(table, table_cells, hidden),
        )
        for (table, period), table_cells in sorted(by_snapshot.items())
    ]


def snapshots_of(tables, year=None, period=None, revision=None):
    found = AnonymisedSnapshot.objects.filter(table__in=tables)
    if year is not None:
        found = found.filter(year=year)
    if period is not None:
        found = found.filter(period=period)
    if revision is not None:
        found = found.filter(revision=revision)
    return found


def latest_revision(snapshots):
    """The highest revision among ``snapshots``, ``None`` if there are none."""
    return snapshots.aggregate(r=Max("revision"))["r"]


class Raced(Exception):
    """A concurrent run stored a snapshot that the ones to store were computed without."""


def basis_of(tables, year):
    """What snapshots of ``tables`` in ``year`` are computed from, of what is stored:
    the year's snapshots of those tables."""
    return sorted(snapshots_of(tables, year=year).values_list("table", "period", "revision"))


def store(snapshots, tables, year, basis):
    """Save ``snapshots`` in one transaction, unless the stored ``basis`` they
    were computed from changed meanwhile (:class:`Raced`).

    The year's lock row is locked first, so that the comparison and the
    saving are one step: two runs storing snapshots of the same year, even
    of different tables, periods or revisions, store one after the other,
    and the second finds the first's snapshots in its basis. The row is
    created, if missing, in a transaction of its own before: a plain read
    in this one would fix what MySQL and MariaDB show it before the lock is
    held, and so compare an outdated basis.
    SQLite ignores ``select_for_update`` but runs one writing transaction at
    a time and refuses ("database is locked") one that read before another
    wrote, so overlapping runs fail there instead of storing both.
    """
    AnonymisedSnapshotLock.objects.get_or_create(year=year)
    with transaction.atomic():
        AnonymisedSnapshotLock.objects.select_for_update().get(year=year)
        if basis_of(tables, year) != basis:
            raise Raced
        for snapshot in snapshots:
            snapshot.save()
    return snapshots


# Member tables


def member_due(quarter, now):
    """Whether ``quarter``'s member tables can be taken (or revised) at ``now``."""
    return quarter.ends <= now < quarter.ends + MEMBER_GRACE


def previous_member_cells(quarter):
    """The cells of the latest earlier member snapshot of the same year, if any.

    Not only the previous quarter's: after a skipped quarter, carry-over goes on.
    """
    earlier = (
        snapshots_of([MEMBERS_GROUP_AGE], year=quarter.year)
        .filter(period__lt=quarter.label)
        .order_by("-period", "-revision")
        .first()
    )
    if earlier is None:
        return {}
    return stored_cells(
        snapshots_of(MEMBER_TABLES, period=earlier.period, revision=earlier.revision)
    )


def take_member_tables(quarter, now, revise=None, reason=""):
    """Take both member tables of ``quarter`` as they are at ``now``, as one problem.

    ``revise`` is the revision a revision revises, which is then its *previous*.
    The counts are read in one transaction and the snapshots stored in
    another (:func:`store`): none is open while they are suppressed.
    """
    k = settings.API_ANONYMISED_MIN_CELL_SIZE
    with transaction.atomic():
        basis = basis_of(MEMBER_TABLES, quarter.year)
        cells = member_cells(quarter)
        if revise is None:
            previous, revision = previous_member_cells(quarter), 1
        else:
            previous = stored_cells(
                snapshots_of(MEMBER_TABLES, period=quarter.label, revision=revise)
            )
            revision = revise + 1
    hidden = suppress(cells, {}, previous, k, revision=revise is not None)
    snapshots = build(cells, hidden, lambda key: quarter.label, revision, reason, now, k)
    return store(snapshots, MEMBER_TABLES, quarter.year, basis)


# Event tables


def frozen(quarter, now):
    """Whether ``quarter``'s event tables can be taken at ``now``."""
    return now >= quarter.ends + datetime.timedelta(days=settings.API_ANONYMISED_FREEZE_DAYS)


def event_period(key):
    table, _row, column = key
    if table == EXCURSION_PARTICIPANTS:
        return None
    return column


def take_event_tables(quarters, now, revise=None, reason=""):
    """Take the event tables of ``quarters`` (of one year) as one problem.

    With the year's fourth quarter come its year columns and
    ``excursion-participants``. The quarters join the year's latest revision
    set, with its earlier snapshots as fixed cells; or, with ``revise``, they
    are a revision of that revision, which is then their *previous*. Read,
    suppressed and stored as :func:`take_member_tables`.
    """
    k = settings.API_ANONYMISED_MIN_CELL_SIZE
    year = quarters[0].year
    with transaction.atomic():
        basis = basis_of(EVENT_TABLES, year)
        year_snapshots = snapshots_of(EVENT_TABLES, year=year)
        previous = {}
        if revise is None:
            revision = latest_revision(year_snapshots) or 1
            fixed_snapshots = list(year_snapshots.filter(revision=revision))
            reason = fixed_snapshots[0].reason if fixed_snapshots else ""
        else:
            revision = revise + 1
            fixed_snapshots = []
            previous = stored_cells(year_snapshots.filter(revision=revise))
        stored = stored_cells(fixed_snapshots)
        groups = set(Group.objects.values_list("pk", flat=True))
        groups |= {row for _table, row, _column in stored if isinstance(row, int)}
        cells = {}
        for quarter in quarters:
            cells |= event_cells(quarter.label, quarter.start, quarter.next_start, groups)
        if quarters[-1].number == 4:
            cells |= event_cells(
                str(year), datetime.date(year, 1, 1), datetime.date(year + 1, 1, 1), groups
            )
            cells |= participant_cells(year)
        fixed = {}
        # The counts of the fixed cells as they are now: a suppressed one was never stored.
        for label in sorted({column for _table, _row, column in stored}):
            quarter = Quarter.parse(label)
            now_cells = event_cells(label, quarter.start, quarter.next_start, groups)
            for key, (hidden, _published) in stored.items():
                if key[2] == label:
                    fixed[key] = (now_cells.get(key, Cell(0, 0, 0)), hidden)
    hidden = suppress(cells, fixed, previous, k, revision=revise is not None)

    def period_of(key):
        return event_period(key) or str(year)

    snapshots = build(cells, hidden, period_of, revision, reason, now, k)
    return store(snapshots, EVENT_TABLES, year, basis)


# Taking, revising, deleting


def first_kept_year(today):
    """The first year retention keeps: later than ``API_ANONYMISED_SNAPSHOT_YEARS`` full years ago."""
    return today.year - settings.API_ANONYMISED_SNAPSHOT_YEARS - 1


def apply_retention(now):
    """Delete the snapshots of every year that ended too long ago, all tables at once."""
    deleted, _by_model = AnonymisedSnapshot.objects.filter(
        year__lt=first_kept_year(local_date(now))
    ).delete()
    return deleted


def take_snapshots(now=None):
    """Take every snapshot that is due and missing, and apply retention; idempotent.

    While ``API_ANONYMISED_ENABLED`` is off, only retention is applied.
    Returns the snapshots taken.
    """
    now = now or timezone.now()
    taken = []
    try:
        take_due(now, taken)
    except (IntegrityError, Raced):
        # A concurrent run (the daily task and the command at once) stored
        # one of these snapshots first, or one they depend on, and this one
        # stored none of them; once more, it takes what that run left.
        take_due(now, taken)
    return taken


def take_due(now, taken):
    """Take what is due into ``taken``, one problem after the other, each
    stored in its own transaction (a later quarter's depends on the earlier ones)."""
    apply_retention(now)
    if not settings.API_ANONYMISED_ENABLED:
        return
    today = local_date(now)
    quarter = Quarter.of(today).previous
    if member_due(quarter, now) and not snapshots_of(MEMBER_TABLES, period=quarter.label).exists():
        taken += take_member_tables(quarter, now)
    for year in range(first_kept_year(today), today.year + 1):
        for quarter in year_quarters(year):
            if not frozen(quarter, now):
                break
            if not snapshots_of([KLETTERTREFF], period=quarter.label).exists():
                taken += take_event_tables([quarter], now)


def stored_alone(take):
    """``take()`` the snapshots of a revision, or none if a concurrent run stored
    a snapshot of the same tables and year first."""
    try:
        return take()
    except (IntegrityError, Raced):
        raise SnapshotError(
            _("A concurrent run stored a snapshot of the same period. Nothing was stored.")
        )


WORD_RE = re.compile(r"\w+")


def words(text):
    return " " + " ".join(WORD_RE.findall(text.casefold())) + " "


def names_a_record(reason):
    """Whether ``reason`` names a member or a group, by a name of 3 or more letters.

    A published reason that names what was corrected would tell the agent
    which cell changed, and the difference of the two revisions its value.
    """
    said = words(reason)
    names = set(Group.objects.values_list("name", flat=True))
    for prename, lastname in Member.all_objects.values_list("prename", "lastname"):
        names |= {prename, lastname}
    return any(len(key.strip()) >= 3 and key in said for key in map(words, names))


def check_reason(reason):
    """``reason``, stripped, if a revision can be made with it.

    It says only what kind of correction was made: no digits (a date, an ID
    or a count), no member's or group's name.
    """
    reason = (reason or "").strip()
    if not reason:
        raise SnapshotError(_("A revision needs a reason."))
    if not settings.API_ANONYMISED_ENABLED:
        raise SnapshotError(_("Anonymised access is switched off."))
    if any(c.isdigit() for c in reason):
        raise SnapshotError(
            _("A revision's reason is published: give no date, number or ID in it.")
        )
    if names_a_record(reason):
        raise SnapshotError(
            _("A revision's reason is published: name no member and no group in it.")
        )
    return reason


def revise_members(label, reason, now=None):
    """Revise both member tables of the quarter ``label`` (``"2026-Q3"``)."""
    now = now or timezone.now()
    reason = check_reason(reason)
    quarter = Quarter.parse(label)
    if quarter is None:
        raise SnapshotError(_("Name a quarter such as 2026-Q3."))
    if not member_due(quarter, now):
        raise SnapshotError(
            _("A quarter's member tables can only be revised within 14 days after it.")
        )
    revise = latest_revision(snapshots_of(MEMBER_TABLES, period=quarter.label))
    if revise is None:
        raise SnapshotError(_("There is no snapshot of that quarter to revise."))
    return stored_alone(lambda: take_member_tables(quarter, now, revise=revise, reason=reason))


def revise_events(label, reason, now=None):
    """Revise every event table of the year ``label`` (``"2026"``) as one problem."""
    now = now or timezone.now()
    reason = check_reason(reason)
    if not YEAR_RE.fullmatch(label or ""):
        raise SnapshotError(_("Name a year such as 2026."))
    quarters = [q for q in year_quarters(int(label)) if frozen(q, now)]
    revise = latest_revision(snapshots_of(EVENT_TABLES, year=int(label)))
    if revise is None or not quarters:
        raise SnapshotError(_("There is no snapshot of that year to revise."))
    return stored_alone(lambda: take_event_tables(quarters, now, revise=revise, reason=reason))


def delete_all():
    """Delete every snapshot, as when the feature is given up."""
    deleted, _by_model = AnonymisedSnapshot.objects.all().delete()
    return deleted
