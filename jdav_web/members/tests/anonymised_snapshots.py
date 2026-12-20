"""The stored anonymised snapshots: when they are taken, what they count, revisions, retention."""

import datetime
from io import StringIO
from unittest import mock
from zoneinfo import ZoneInfo

from django.apps import apps
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.db import IntegrityError
from django.test import override_settings
from django.test import TestCase
from django_celery_beat.models import PeriodicTask
from members import anonymised
from members.anonymised import Quarter
from members.models import AnonymisedSnapshot
from members.models import AnonymisedSnapshotLock
from members.models import DIVERSE
from members.models import FEMALE
from members.models import Freizeit
from members.models import GEMEINSCHAFTS_TOUR
from members.models import Group
from members.models import Klettertreff
from members.models import KlettertreffAttendee
from members.models import MALE
from members.models import Member
from members.models import MUSKELKRAFT_ANREISE
from members.models.anonymised import EVENT_TABLES
from members.models.anonymised import EXCURSION_PARTICIPANTS
from members.models.anonymised import EXCURSIONS
from members.models.anonymised import KLETTERTREFF
from members.models.anonymised import MEMBER_TABLES
from members.models.anonymised import MEMBERS_GROUP_AGE
from members.models.anonymised import MEMBERS_GROUP_GENDER
from members.schedules import ensure_beat_schedules
from members.tasks import take_anonymised_snapshots
from members.tests.anonymised_suppression import attack

BERLIN = ZoneInfo("Europe/Berlin")
CANARY = "Canary"


def at(year, month, day, hour=0, minute=0):
    return datetime.datetime(year, month, day, hour, minute, tzinfo=BERLIN)


def assertNoSmallCellRecovered(test, year, revision, k):
    """No agent narrows a stored cell of fewer than ``k`` persons of the event
    tables of ``year`` below ``k`` whole values, unless the events published
    anyway give it away (a year without excursions has no participants)."""
    groups = set(Group.objects.values_list("pk", flat=True))
    cells = {}
    for quarter in anonymised.year_quarters(year):
        cells |= anonymised.event_cells(quarter.label, quarter.start, quarter.next_start, groups)
    cells |= anonymised.event_cells(
        str(year), datetime.date(year, 1, 1), datetime.date(year + 1, 1, 1), groups
    )
    cells |= anonymised.participant_cells(year)
    stored = anonymised.stored_cells(
        anonymised.snapshots_of(EVENT_TABLES, year=year, revision=revision)
    )
    test.assertEqual(set(stored), set(cells))
    suppressed = {key for key, (hidden, _value) in stored.items() if hidden}
    best = attack(cells, suppressed, cells)
    for target, width in attack(cells, suppressed).items():
        if cells[target[1]].persons < k:
            test.assertGreaterEqual(width, min(k, best[target]), target)


class AnonymisedDataMixin:
    """Two groups, members counted and not, Klettertreffs and excursions in 2026."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.j1 = Group.objects.create(name="J1", show_website=True)
        # Internal: named after a person, never shown.
        cls.internal = Group.objects.create(name=CANARY + "gruppe")
        cls.counted = [
            cls.member("a", datetime.date(2014, 5, 1), MALE, cls.j1),
            cls.member("b", datetime.date(2014, 5, 1), MALE, cls.j1),
            cls.member("c", datetime.date(2014, 5, 1), FEMALE, cls.j1),
            cls.member("d", datetime.date(2014, 5, 1), FEMALE, cls.j1),
            cls.member("e", datetime.date(2010, 1, 1), FEMALE, cls.j1),
        ]
        cls.counted += [
            cls.member(f"young{i}", datetime.date(2000, 5, 1), DIVERSE, cls.j1) for i in range(3)
        ]
        # Not counted at the end of 2026-Q3.
        cls.member("unconfirmed", datetime.date(2014, 5, 1), MALE, cls.j1, confirmed=False)
        cls.member("inactive", datetime.date(2014, 5, 1), MALE, cls.j1, active=False)
        cls.member(
            "left", datetime.date(2014, 5, 1), MALE, cls.j1, leave_date=datetime.date(2026, 9, 15)
        )
        cls.member(
            "joined", datetime.date(2014, 5, 1), MALE, cls.j1, join_date=datetime.date(2026, 10, 5)
        )
        # Counted, as they leave or left only after the quarter's end.
        cls.counted.append(
            cls.member(
                "later",
                datetime.date(2014, 5, 1),
                MALE,
                cls.j1,
                leave_date=datetime.date(2026, 10, 2),
            )
        )
        cls.adults = [
            cls.member(f"x{i}", datetime.date(1990, 1, 1), DIVERSE, cls.internal) for i in range(3)
        ]
        cls.adults.append(cls.member("nobirth", None, DIVERSE, cls.internal))
        cls.treff = Klettertreff.objects.create(
            group=cls.j1, location="Halle", date=datetime.date(2026, 8, 1)
        )
        for member in cls.counted[:4]:
            KlettertreffAttendee.objects.create(member=member, klettertreff=cls.treff)
        early = Klettertreff.objects.create(
            group=cls.j1, location="Halle", date=datetime.date(2026, 2, 1)
        )
        for member in cls.counted[:3]:
            KlettertreffAttendee.objects.create(member=member, klettertreff=early)
        # Nobody came.
        Klettertreff.objects.create(
            group=cls.internal, location="Fels", date=datetime.date(2026, 5, 1)
        )
        # Starts at 00:30 local time on 1 July, still 30 June in UTC: the third quarter.
        cls.tour = cls.excursion(at(2026, 7, 1, 0, 30), [cls.j1], cls.counted[:4])
        cls.excursion(at(2026, 3, 1, 9), [], cls.adults[:3])

    @classmethod
    def member(cls, name, birth_date, gender, group, **fields):
        member = Member.objects.create(
            prename=CANARY + name,
            lastname=CANARY + "vogel",
            birth_date=birth_date,
            email=f"{name}@example.org",
            gender=gender,
            **fields,
        )
        member.group.add(group)
        return member

    @classmethod
    def excursion(cls, date, groups, participants):
        excursion = Freizeit.objects.create(
            name=CANARY + "tour",
            difficulty=1,
            tour_type=GEMEINSCHAFTS_TOUR,
            tour_approach=MUSKELKRAFT_ANREISE,
            date=date,
            end=date,
        )
        excursion.groups.set(groups)
        for member in participants:
            excursion.membersonlist.create(member=member)
        return excursion

    def snapshot(self, table, period, revision=1):
        return AnonymisedSnapshot.objects.get(table=table, period=period, revision=revision)

    def cell(self, table, period, row, column, revision=1):
        snapshot = self.snapshot(table, period, revision)
        found = [c for c in snapshot.cells if c["row"] == row and c["column"] == column]
        self.assertEqual(len(found), 1, (row, column))
        return found[0]


@override_settings(API_ANONYMISED_ENABLED=True, API_ANONYMISED_MIN_CELL_SIZE=3)
class TakeSnapshotsTestCase(AnonymisedDataMixin, TestCase):
    def periods(self, table):
        return sorted(
            AnonymisedSnapshot.objects.filter(table=table).values_list("period", flat=True)
        )

    def test_the_member_tables_at_the_end_of_a_quarter(self):
        anonymised.take_snapshots(at(2026, 10, 1, 0, 0))
        self.assertEqual(self.periods(MEMBERS_GROUP_AGE), ["2026-Q3"])
        self.assertEqual(self.periods(MEMBERS_GROUP_GENDER), ["2026-Q3"])
        snapshot = self.snapshot(MEMBERS_GROUP_AGE, "2026-Q3")
        self.assertEqual(snapshot.k, 3)
        self.assertEqual(snapshot.algorithm, anonymised.ALGORITHM)
        self.assertEqual(snapshot.taken_at, at(2026, 10, 1))
        # Neither the unconfirmed, the inactive, who left nor who joined later.
        total = self.cell(MEMBERS_GROUP_AGE, "2026-Q3", self.j1.pk, "total")
        self.assertEqual(total["values"], {"members": 9})
        self.assertEqual(
            self.cell(MEMBERS_GROUP_AGE, "2026-Q3", self.j1.pk, "12-13")["values"], {"members": 5}
        )
        # 1 of 16-17, and the smallest partner to hide it among the zeros.
        self.assertTrue(self.cell(MEMBERS_GROUP_AGE, "2026-Q3", self.j1.pk, "16-17")["suppressed"])
        self.assertTrue(self.cell(MEMBERS_GROUP_AGE, "2026-Q3", self.j1.pk, "18-26")["suppressed"])
        self.assertEqual(
            self.cell(MEMBERS_GROUP_GENDER, "2026-Q3", self.j1.pk, "male")["values"], {"members": 3}
        )
        # The shared total, in both tables.
        self.assertEqual(self.cell(MEMBERS_GROUP_GENDER, "2026-Q3", self.j1.pk, "total"), total)
        # One without a birth date hides the three adults' band too; the total stays.
        internal = [
            self.cell(MEMBERS_GROUP_AGE, "2026-Q3", self.internal.pk, column)
            for column in ("unknown", "27+", "total")
        ]
        self.assertEqual([c["suppressed"] for c in internal], [True, True, False])
        self.assertEqual(internal[2]["values"], {"members": 4})

    def test_not_before_the_quarter_ends_nor_more_than_14_days_late(self):
        anonymised.take_snapshots(at(2026, 9, 30, 23, 59))
        self.assertEqual(self.periods(MEMBERS_GROUP_AGE), [])
        anonymised.take_snapshots(at(2026, 10, 15, 0, 0))
        self.assertEqual(self.periods(MEMBERS_GROUP_AGE), [])
        anonymised.take_snapshots(at(2026, 10, 14, 23, 59))
        self.assertEqual(self.periods(MEMBERS_GROUP_AGE), ["2026-Q3"])

    def test_event_quarters_freeze_after_the_freeze_days(self):
        anonymised.take_snapshots(at(2026, 10, 14, 23, 59))
        self.assertNotIn("2026-Q3", self.periods(KLETTERTREFF))
        self.assertIn("2026-Q2", self.periods(KLETTERTREFF))
        anonymised.take_snapshots(at(2026, 10, 15))
        self.assertIn("2026-Q3", self.periods(KLETTERTREFF))
        self.assertIn("2026-Q3", self.periods(EXCURSIONS))
        self.assertNotIn("2026", self.periods(KLETTERTREFF))
        self.assertNotIn("2026", self.periods(EXCURSION_PARTICIPANTS))
        q3 = self.cell(KLETTERTREFF, "2026-Q3", self.j1.pk, "2026-Q3")
        self.assertEqual(q3["values"], {"sessions": 1, "attendances": 4, "attendees": 4})
        everyone = self.cell(KLETTERTREFF, "2026-Q3", "all", "2026-Q3")
        self.assertEqual(everyone["values"]["attendees"], 4)
        # The excursion at 00:30 local time on 1 July is in the third quarter.
        tour = self.cell(EXCURSIONS, "2026-Q3", self.j1.pk, "2026-Q3")
        self.assertEqual(tour["values"], {"excursions": 1, "participations": 4, "participants": 4})
        empty = self.cell(KLETTERTREFF, "2026-Q2", self.internal.pk, "2026-Q2")
        self.assertEqual(
            empty,
            {
                "row": self.internal.pk,
                "column": "2026-Q2",
                "suppressed": True,
                "values": {"sessions": 1, "attendances": None, "attendees": None},
            },
        )
        none = self.cell(EXCURSIONS, "2026-Q1", "none", "2026-Q1")
        self.assertEqual(none["values"], {"excursions": 1, "participations": 3, "participants": 3})

    def test_the_year_with_its_fourth_quarter(self):
        anonymised.take_snapshots(at(2027, 1, 15))
        self.assertEqual(
            self.periods(KLETTERTREFF)[-5:], ["2026", "2026-Q1", "2026-Q2", "2026-Q3", "2026-Q4"]
        )
        year = self.cell(KLETTERTREFF, "2026", self.j1.pk, "2026")
        self.assertEqual(year["values"], {"sessions": 2, "attendances": 7, "attendees": 4})
        grand = self.cell(EXCURSION_PARTICIPANTS, "2026", "total", "total")
        self.assertEqual(grand["values"], {"participants": 7})
        self.assertEqual(
            self.cell(EXCURSION_PARTICIPANTS, "2026", "12-13", "total")["values"],
            {"participants": 4},
        )
        # The member tables of the last quarter come with the run on 1 January only.
        self.assertEqual(self.periods(MEMBERS_GROUP_AGE), [])

    def test_idempotent(self):
        first = anonymised.take_snapshots(at(2026, 10, 1))
        self.assertTrue(first)
        count = AnonymisedSnapshot.objects.count()
        self.assertEqual(anonymised.take_snapshots(at(2026, 10, 2)), [])
        self.assertEqual(AnonymisedSnapshot.objects.count(), count)
        # Each snapshot once.
        self.assertEqual(
            AnonymisedSnapshot.objects.values("table", "period").distinct().count(), count
        )

    def test_backfills_the_event_years_retention_keeps(self):
        anonymised.take_snapshots(at(2026, 10, 1))
        years = set(
            AnonymisedSnapshot.objects.filter(table=KLETTERTREFF).values_list("year", flat=True)
        )
        self.assertEqual(years, set(range(2020, 2027)))

    @override_settings(API_ANONYMISED_ENABLED=False)
    def test_switched_off_takes_none_but_still_deletes_expired_ones(self):
        old = self.stored(2019)
        kept = self.stored(2020)
        self.assertEqual(anonymised.take_snapshots(at(2026, 10, 1)), [])
        self.assertFalse(AnonymisedSnapshot.objects.filter(pk=old.pk).exists())
        self.assertEqual(list(AnonymisedSnapshot.objects.all()), [kept])

    def stored(self, year, table=KLETTERTREFF):
        return AnonymisedSnapshot.objects.create(
            table=table,
            period=f"{year}-Q1",
            year=year,
            taken_at=at(year, 4, 15),
            k=5,
            algorithm="1",
            cells=[],
        )

    def test_retention_deletes_whole_old_years(self):
        self.stored(2019, MEMBERS_GROUP_AGE)
        self.stored(2019)
        anonymised.take_snapshots(at(2026, 10, 1))
        self.assertFalse(AnonymisedSnapshot.objects.filter(year=2019).exists())
        with override_settings(API_ANONYMISED_SNAPSHOT_YEARS=0):
            anonymised.take_snapshots(at(2026, 10, 2))
        self.assertEqual(
            set(AnonymisedSnapshot.objects.values_list("year", flat=True)), {2025, 2026}
        )

    def test_editing_data_afterwards_changes_no_snapshot(self):
        anonymised.take_snapshots(at(2026, 10, 1))
        before = {(s.table, s.period): s.cells for s in AnonymisedSnapshot.objects.all()}
        KlettertreffAttendee.objects.create(member=self.counted[4], klettertreff=self.treff)
        self.counted[0].birth_date = datetime.date(1980, 1, 1)
        self.counted[0].save()
        anonymised.take_snapshots(at(2026, 10, 3))
        after = {(s.table, s.period): s.cells for s in AnonymisedSnapshot.objects.all()}
        self.assertEqual(after, before)

    def test_no_snapshot_stores_a_suppressed_value(self):
        anonymised.take_snapshots(at(2027, 1, 1))
        suppressed = 0
        for snapshot in AnonymisedSnapshot.objects.all():
            for cell in snapshot.cells:
                if cell["suppressed"]:
                    suppressed += 1
                    persons = anonymised.PERSONS[snapshot.table]
                    self.assertIsNone(cell["values"][persons])
                    self.assertIsNone(cell["values"].get(anonymised.ADDED.get(snapshot.table)))
        self.assertGreater(suppressed, 0)
        self.assertNotIn(CANARY, str([s.cells for s in AnonymisedSnapshot.objects.all()]))

    def test_a_concurrent_run_that_stored_first(self):
        """The daily task and the command at once: the unique constraint stops
        the second, which stores nothing, and then takes what the first left."""
        take = anonymised.take_member_tables
        calls = []

        def raced(*args, **kwargs):
            calls.append(args)
            if len(calls) == 1:
                raise IntegrityError("members_anonymised_snapshot_unique")
            return take(*args, **kwargs)

        with mock.patch.object(anonymised, "take_member_tables", side_effect=raced):
            taken = anonymised.take_snapshots(at(2026, 10, 1))
        self.assertEqual(len(calls), 2)
        self.assertEqual(
            sorted(s.table for s in taken if s.period == "2026-Q3"),
            [MEMBERS_GROUP_AGE, MEMBERS_GROUP_GENDER],
        )
        self.assertEqual(AnonymisedSnapshot.objects.count(), len(taken))

    def test_no_transaction_is_open_while_suppressing(self):
        # A big year's audit may take a while; it holds no database transaction.
        outside = len(connection.atomic_blocks)
        suppress = anonymised.suppress
        depths = []

        def suppressing(*args, **kwargs):
            depths.append(len(connection.atomic_blocks))
            return suppress(*args, **kwargs)

        with mock.patch.object(anonymised, "suppress", side_effect=suppressing):
            anonymised.take_snapshots(at(2027, 1, 15))
            anonymised.revise_events("2026", "Grund", at(2027, 1, 16))
        self.assertGreater(len(depths), 4)
        self.assertEqual(set(depths), {outside})

    def test_a_concurrent_run_that_stored_what_these_depend_on(self):
        """While this run suppresses a quarter's member tables, another stores
        them: this one stores nothing it computed, and then takes the rest."""
        suppress = anonymised.suppress
        calls = []

        def suppressing(*args, **kwargs):
            calls.append(args)
            if len(calls) == 1:
                anonymised.take_member_tables(Quarter(2026, 3), at(2026, 10, 1))
            return suppress(*args, **kwargs)

        with mock.patch.object(anonymised, "suppress", side_effect=suppressing):
            taken = anonymised.take_snapshots(at(2026, 10, 1))
        self.assertEqual(
            sorted(s.table for s in AnonymisedSnapshot.objects.filter(period="2026-Q3")),
            [MEMBERS_GROUP_AGE, MEMBERS_GROUP_GENDER],
        )
        self.assertEqual(
            sorted((s.table, s.period) for s in taken if s.year == 2026),
            sorted((t, q) for q in ("2026-Q1", "2026-Q2") for t in (EXCURSIONS, KLETTERTREFF)),
        )
        self.assertEqual(AnonymisedSnapshot.objects.count(), len(taken) + 2)

    def test_save_refuses_to_change_a_snapshot(self):
        snapshot = self.stored(2026)
        snapshot.cells = [{"row": 1}]
        with self.assertRaises(ValidationError):
            snapshot.save()
        with self.assertRaises(ValidationError):
            AnonymisedSnapshot(
                table=KLETTERTREFF,
                period="2026-Q2",
                year=2026,
                revision=2,
                taken_at=at(2026, 7, 15),
                k=5,
                algorithm="1",
                cells=[],
            ).save()
        self.assertEqual(str(snapshot), "klettertreff 2026-Q1 (1)")

    def test_carry_over_goes_on_after_a_skipped_quarter(self):
        anonymised.take_snapshots(at(2026, 4, 1))
        self.assertTrue(self.cell(MEMBERS_GROUP_AGE, "2026-Q1", self.j1.pk, "16-17")["suppressed"])
        # No run in July: no snapshot of the second quarter.
        for i in range(4):
            self.member(f"teen{i}", datetime.date(2010, 2, 1), FEMALE, self.j1)
        anonymised.take_snapshots(at(2026, 10, 1))
        self.assertFalse(
            AnonymisedSnapshot.objects.filter(period="2026-Q2", table__in=MEMBER_TABLES).exists()
        )
        teens = self.cell(MEMBERS_GROUP_AGE, "2026-Q3", self.j1.pk, "16-17")
        # Five now, but suppressed in the year's last snapshot before.
        self.assertTrue(teens["suppressed"])

    def test_a_new_year_starts_afresh(self):
        anonymised.take_snapshots(at(2026, 10, 1))
        for i in range(4):
            self.member(f"teen{i}", datetime.date(2010, 2, 1), FEMALE, self.j1)
        anonymised.take_snapshots(at(2027, 1, 1))
        teens = self.cell(MEMBERS_GROUP_AGE, "2026-Q4", self.j1.pk, "16-17")
        self.assertTrue(teens["suppressed"])
        anonymised.take_snapshots(at(2027, 4, 1))
        teens = self.cell(MEMBERS_GROUP_AGE, "2027-Q1", self.j1.pk, "16-17")
        self.assertEqual(teens["values"], {"members": 5})

    def test_the_task(self):
        with mock.patch("members.anonymised.timezone.now", return_value=at(2026, 10, 1)):
            self.assertGreater(take_anonymised_snapshots(), 0)
            self.assertEqual(take_anonymised_snapshots(), 0)


@override_settings(API_ANONYMISED_ENABLED=True)
class BeatEntryTestCase(TestCase):
    def ensure(self):
        ensure_beat_schedules(sender=apps.get_app_config("members"), using="default")
        return PeriodicTask.objects.get(task="members.tasks.take_anonymised_snapshots")

    def test_daily_at_midnight_by_default(self):
        entry = self.ensure()
        self.assertTrue(entry.enabled)
        self.assertEqual((entry.crontab.hour, entry.crontab.minute), ("0", "0"))
        self.assertEqual(entry.name, "members: take anonymised snapshots")

    @override_settings(ANONYMISED_SNAPSHOTS_TIME="03:15")
    def test_follows_the_setting(self):
        entry = self.ensure()
        self.assertEqual((entry.crontab.hour, entry.crontab.minute), ("3", "15"))

    @override_settings(ANONYMISED_SNAPSHOTS_TIME="")
    def test_switched_off(self):
        self.assertFalse(self.ensure().enabled)


@override_settings(API_ANONYMISED_ENABLED=True, API_ANONYMISED_MIN_CELL_SIZE=3)
class RevisionTestCase(AnonymisedDataMixin, TestCase):
    def test_revising_a_member_quarter_writes_both_tables(self):
        anonymised.take_snapshots(at(2026, 10, 1))
        self.member("late", datetime.date(2014, 1, 1), FEMALE, self.j1)
        taken = anonymised.revise_members("2026-Q3", "Import kam zu spät", at(2026, 10, 10))
        self.assertEqual(
            sorted((s.table, s.period, s.revision) for s in taken),
            [
                (MEMBERS_GROUP_AGE, "2026-Q3", 2),
                (MEMBERS_GROUP_GENDER, "2026-Q3", 2),
            ],
        )
        self.assertEqual({s.reason for s in taken}, {"Import kam zu spät"})
        # The first revision stays as it was.
        self.assertEqual(
            self.cell(MEMBERS_GROUP_AGE, "2026-Q3", self.j1.pk, "12-13")["values"], {"members": 5}
        )
        # 6 instead of 5: a change by 1 to k - 1 is suppressed.
        self.assertTrue(
            self.cell(MEMBERS_GROUP_AGE, "2026-Q3", self.j1.pk, "12-13", revision=2)["suppressed"]
        )
        for group in (self.j1.pk, self.internal.pk):
            self.assertEqual(
                self.cell(MEMBERS_GROUP_AGE, "2026-Q3", group, "total", revision=2),
                self.cell(MEMBERS_GROUP_GENDER, "2026-Q3", group, "total", revision=2),
            )

    def test_a_member_quarter_cannot_be_revised_more_than_14_days_after_it(self):
        anonymised.take_snapshots(at(2026, 10, 1))
        with self.assertRaises(anonymised.SnapshotError):
            anonymised.revise_members("2026-Q3", "zu spät", at(2026, 10, 15))
        with self.assertRaises(anonymised.SnapshotError):
            anonymised.revise_members("2026-Q2", "zu spät", at(2026, 10, 2))

    def test_nothing_to_revise(self):
        with self.assertRaises(anonymised.SnapshotError):
            anonymised.revise_members("2026-Q3", "Grund", at(2026, 10, 2))
        with self.assertRaises(anonymised.SnapshotError):
            anonymised.revise_events("2026", "Grund", at(2026, 10, 2))
        with self.assertRaises(anonymised.SnapshotError):
            anonymised.revise_events("2027", "Grund", at(2026, 10, 2))

    def test_bad_input(self):
        for call in (
            lambda: anonymised.revise_members("2026-Q3", " ", at(2026, 10, 2)),
            lambda: anonymised.revise_members("2026-3", "Grund", at(2026, 10, 2)),
            lambda: anonymised.revise_events("zwanzig", "Grund", at(2026, 10, 2)),
        ):
            with self.assertRaises(anonymised.SnapshotError):
                call()

    def test_a_reason_names_no_record(self):
        # It is published: with the record named, the agent would know which
        # cell the revision corrected.
        anonymised.take_snapshots(at(2026, 10, 1))
        for reason in (
            "Anwesenheit vom 3. Mai nachgetragen",
            "Klettertreff 12 korrigiert",
            "Canarygruppe nachgetragen",
            "Geburtsdatum von canaryvogel",
            "CanaryA: Geschlecht korrigiert",
        ):
            with self.subTest(reason=reason), self.assertRaises(anonymised.SnapshotError) as caught:
                anonymised.revise_members("2026-Q3", reason, at(2026, 10, 2))
            self.assertNotIn("anary", str(caught.exception))
        taken = anonymised.revise_members(
            "2026-Q3", "Canary: Geburtsdaten korrigiert", at(2026, 10, 2)
        )
        self.assertEqual(taken[0].revision, 2)

    def test_a_concurrent_revision_stores_nothing(self):
        anonymised.take_snapshots(at(2026, 10, 1))
        before = AnonymisedSnapshot.objects.count()
        for name, revise, period in (
            ("take_member_tables", anonymised.revise_members, "2026-Q3"),
            ("take_event_tables", anonymised.revise_events, "2026"),
        ):
            with (
                self.subTest(revise=revise.__name__),
                mock.patch.object(anonymised, name, side_effect=IntegrityError("unique")),
                self.assertRaises(anonymised.SnapshotError),
            ):
                revise(period, "Grund", at(2026, 10, 2))
        self.assertEqual(AnonymisedSnapshot.objects.count(), before)

    def test_a_revision_that_another_stored_first_stores_nothing(self):
        anonymised.take_snapshots(at(2027, 1, 15))
        suppress = anonymised.suppress
        calls = []

        def suppressing(*args, **kwargs):
            calls.append(args)
            if len(calls) == 1:
                anonymised.revise_events("2026", "Grund", at(2027, 1, 16))
            return suppress(*args, **kwargs)

        with (
            mock.patch.object(anonymised, "suppress", side_effect=suppressing),
            self.assertRaises(anonymised.SnapshotError),
        ):
            anonymised.revise_events("2026", "Anderer Grund", at(2027, 1, 16))
        revised = anonymised.snapshots_of(EVENT_TABLES, year=2026).filter(revision__gt=1)
        self.assertEqual({(s.revision, s.reason) for s in revised}, {(2, "Grund")})

    def test_a_run_that_stored_until_the_lock_was_granted(self):
        """A revision and a quarter freeze of the same year at once, with
        different snapshots to store: the year's lock makes them store one
        after the other, and the revision, compared only once it holds the
        lock, finds the frozen quarter and stores nothing."""
        anonymised.take_snapshots(at(2026, 10, 1))
        outside = len(connection.atomic_blocks)
        lock = AnonymisedSnapshotLock.objects.select_for_update
        depths = []

        def locking():
            depths.append(len(connection.atomic_blocks))
            if len(depths) == 1:
                # The quarter freeze held the lock until now, and stored.
                anonymised.take_snapshots(at(2026, 10, 15))
            return lock()

        with (
            mock.patch.object(
                AnonymisedSnapshotLock.objects, "select_for_update", side_effect=locking
            ),
            self.assertRaises(anonymised.SnapshotError),
        ):
            anonymised.revise_events("2026", "Grund", at(2026, 10, 14))
        # Both lock inside the transaction that compares and saves.
        self.assertEqual(depths, [outside + 1, outside + 2])
        self.assertFalse(anonymised.snapshots_of(EVENT_TABLES, revision=2).exists())
        # On one test connection, the freeze stored inside the revision's
        # transaction and was rolled back with it; once more, it stores.
        anonymised.take_snapshots(at(2026, 10, 15))
        self.assertEqual(
            set(
                anonymised.snapshots_of(EVENT_TABLES, year=2026).values_list("revision", flat=True)
            ),
            {1},
        )
        self.assertTrue(anonymised.snapshots_of([KLETTERTREFF], period="2026-Q3").exists())
        self.assertEqual(str(AnonymisedSnapshotLock.objects.get(year=2026)), "2026")

    @override_settings(API_ANONYMISED_ENABLED=False)
    def test_not_while_switched_off(self):
        with self.assertRaises(anonymised.SnapshotError):
            anonymised.revise_events("2026", "Grund", at(2026, 10, 2))

    def test_revising_an_event_year_writes_the_whole_problem(self):
        anonymised.take_snapshots(at(2027, 1, 15))
        KlettertreffAttendee.objects.create(member=self.counted[4], klettertreff=self.treff)
        taken = anonymised.revise_events("2026", "Teilnehmende nachgetragen", at(2027, 2, 1))
        self.assertEqual(
            sorted((s.table, s.period) for s in taken if s.year == 2026),
            sorted(
                [
                    (t, p)
                    for t in (KLETTERTREFF, EXCURSIONS)
                    for p in ["2026", "2026-Q1", "2026-Q2", "2026-Q3", "2026-Q4"]
                ]
                + [(EXCURSION_PARTICIPANTS, "2026")]
            ),
        )
        self.assertEqual({s.revision for s in taken}, {2})
        assertNoSmallCellRecovered(self, 2026, 2, 3)
        # 5 instead of 4 attendees: suppressed, a change by 1.
        self.assertTrue(
            self.cell(KLETTERTREFF, "2026-Q3", self.j1.pk, "2026-Q3", revision=2)["suppressed"]
        )
        self.assertFalse(self.cell(KLETTERTREFF, "2026-Q3", self.j1.pk, "2026-Q3")["suppressed"])

    def test_quarters_frozen_after_a_revision_join_it(self):
        anonymised.take_snapshots(at(2026, 10, 1))
        anonymised.revise_events("2026", "Korrektur", at(2026, 10, 2))
        anonymised.take_snapshots(at(2026, 10, 15))
        q3 = self.snapshot(KLETTERTREFF, "2026-Q3", revision=2)
        self.assertEqual(q3.reason, "Korrektur")
        self.assertFalse(
            AnonymisedSnapshot.objects.filter(
                period="2026-Q3", revision=1, table__in=EVENT_TABLES
            ).exists()
        )
        anonymised.take_snapshots(at(2027, 1, 15))
        assertNoSmallCellRecovered(self, 2026, 2, 3)
        self.assertEqual(
            sorted(
                AnonymisedSnapshot.objects.filter(
                    year=2026, revision=1, table=KLETTERTREFF
                ).values_list("period", flat=True)
            ),
            ["2026-Q1", "2026-Q2"],
        )


@override_settings(API_ANONYMISED_ENABLED=True, API_ANONYMISED_MIN_CELL_SIZE=5)
class SuppressionAuditTestCase(TestCase):
    """Group A met once in Q1 with 2 attendees, group B once in each later
    quarter with the same 6. Before the audit, the stored year gave back
    A's year (all groups minus B's four published quarters: 2 attendances of
    1 session, so 2 attendees) and the Q1 total (the year minus the Q2 to Q4
    totals, each the sum of its published groups)."""

    def test_no_small_cell_is_recovered_from_the_stored_year(self):
        a = Group.objects.create(name="A", show_website=True)
        b = Group.objects.create(name="B", show_website=True)
        people = [
            AnonymisedDataMixin.member(f"p{i}", datetime.date(2012, 1, 1), MALE, a)
            for i in range(8)
        ]

        def treff(group, day, attendees):
            session = Klettertreff.objects.create(group=group, location="Halle", date=day)
            for member in attendees:
                KlettertreffAttendee.objects.create(member=member, klettertreff=session)

        treff(a, datetime.date(2026, 2, 1), people[:2])
        for month in (5, 8, 11):
            treff(b, datetime.date(2026, month, 1), people[2:])
        for when in (at(2026, 4, 20), at(2026, 7, 20), at(2026, 10, 20), at(2027, 1, 20)):
            anonymised.take_snapshots(when)
        stored = anonymised.stored_cells(anonymised.snapshots_of([KLETTERTREFF], year=2026))
        self.assertTrue(stored[(KLETTERTREFF, a.pk, "2026")][0])
        self.assertTrue(stored[(KLETTERTREFF, "all", "2026-Q1")][0])
        assertNoSmallCellRecovered(self, 2026, 1, 5)

    def test_a_revision_publishes_no_total_that_changed_by_fewer_than_k(self):
        """A person who came in Q1 is taken off group A's Q4 session: the
        year's attendances of all groups go from 112 to 111, its persons stay
        34. Published in a revision, 111 and the year before would give A's
        suppressed Q4 exactly, if A's other quarters did not change: a
        change of 1 to k - 1 attendances is suppressed like one of persons."""
        a = Group.objects.create(name="A", show_website=True)
        others = [Group.objects.create(name=name, show_website=True) for name in "BCD"]
        people = [
            AnonymisedDataMixin.member(f"p{i}", datetime.date(2012, 1, 1), MALE, a)
            for i in range(34)
        ]

        def treff(group, day, attendees):
            session = Klettertreff.objects.create(group=group, location="Halle", date=day)
            for member in attendees:
                KlettertreffAttendee.objects.create(member=member, klettertreff=session)
            return session

        treff(a, datetime.date(2026, 2, 1), people[:6])
        treff(a, datetime.date(2026, 5, 1), people[:3])
        treff(a, datetime.date(2026, 8, 1), people[:2])
        q4 = treff(a, datetime.date(2026, 11, 1), people[5:10])
        for i, group in enumerate(others):
            for month in (2, 5, 8, 11):
                treff(group, datetime.date(2026, month, 1), people[10 + 8 * i : 18 + 8 * i])
        for when in (at(2026, 4, 20), at(2026, 7, 20), at(2026, 10, 20), at(2027, 1, 20)):
            anonymised.take_snapshots(when)
        first = anonymised.stored_cells(anonymised.snapshots_of(EVENT_TABLES, year=2026))
        year = (KLETTERTREFF, "all", "2026")
        self.assertEqual(first[year], (False, anonymised.Cell(34, 112, 16)))

        KlettertreffAttendee.objects.filter(klettertreff=q4, member=people[5]).delete()
        anonymised.revise_events("2026", "Korrektur", at(2027, 1, 25))
        second = anonymised.stored_cells(
            anonymised.snapshots_of(EVENT_TABLES, year=2026, revision=2)
        )
        self.assertEqual(second[year], (True, None))
        for key, (hidden, published) in second.items():
            if hidden:
                continue
            before = first[key][1]
            for value in anonymised.values_of(published):
                change = abs(getattr(published, value) - getattr(before, value))
                self.assertFalse(1 <= change < 5, (key, value))
        assertNoSmallCellRecovered(self, 2026, 2, 5)


@override_settings(API_ANONYMISED_ENABLED=True, API_ANONYMISED_MIN_CELL_SIZE=3)
class SnapshotCommandTestCase(AnonymisedDataMixin, TestCase):
    def run_command(self, *args):
        out = StringIO()
        call_command("anonymised_snapshots", *args, stdout=out)
        return out.getvalue()

    def test_takes_what_is_due(self):
        with mock.patch("members.anonymised.timezone.now", return_value=at(2026, 10, 1)):
            self.assertIn("Took members-group-age 2026-Q3, revision 1.", self.run_command())
            self.assertEqual(self.run_command(), "No snapshot was due.\n")
            out = self.run_command("--revise", "members", "2026-Q3", "--reason", "Import")
            self.assertIn("Took members-group-gender 2026-Q3, revision 2.", out)
            out = self.run_command("--revise", "events", "2026", "--reason", "Import")
            self.assertIn("Took klettertreff 2026-Q2, revision 2.", out)

    def test_refusals(self):
        with self.assertRaisesMessage(CommandError, "Revise 'members' or 'events'."):
            self.run_command("--revise", "tables", "2026", "--reason", "x")
        with self.assertRaises(CommandError):
            self.run_command("--revise", "members", "2026-Q3")

    def test_delete_all(self):
        anonymised.take_snapshots(at(2026, 10, 1))
        count = AnonymisedSnapshot.objects.count()
        self.assertEqual(self.run_command("--delete-all"), f"Deleted {count} snapshots.\n")
        self.assertFalse(AnonymisedSnapshot.objects.exists())


class QuarterTestCase(TestCase):
    def test_quarters(self):
        quarter = Quarter.parse("2026-Q4")
        self.assertEqual(quarter.last_day, datetime.date(2026, 12, 31))
        self.assertEqual(quarter.previous, Quarter(2026, 3))
        self.assertEqual(Quarter(2026, 1).previous, Quarter(2025, 4))
        self.assertEqual(quarter.ends, at(2027, 1, 1))
        self.assertIsNone(Quarter.parse("2026-Q5"))
        self.assertIsNone(Quarter.parse(None))
        self.assertEqual(
            anonymised.measures(KLETTERTREFF), ["sessions", "attendances", "attendees"]
        )
        self.assertEqual(anonymised.measures(MEMBERS_GROUP_AGE), ["members"])
