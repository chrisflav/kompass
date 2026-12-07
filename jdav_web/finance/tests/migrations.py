from decimal import Decimal

import django.test
from django.conf import settings
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone
from finance.engine.versions import version_hash


class MigrationTestCase(django.test.TransactionTestCase):
    """Leaves the database at the latest migrations again after each test.

    The flush between tests truncates the tables of the current models. On an older
    schema, PostgreSQL refuses to truncate a table another one still references,
    while MySQL does not check foreign keys during the flush at all.
    """

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(executor.loader.graph.leaf_nodes())


class StatusMigrationTestCase(MigrationTestCase):
    """Test the migration from submitted/confirmed fields to status field."""

    app = "finance"
    migrate_from = [("finance", "0009_statement_ljp_to")]
    migrate_to = [("finance", "0010_statement_status")]

    def setUp(self):
        # Get the state before migration
        executor = MigrationExecutor(connection)
        executor.migrate(self.migrate_from)

        # Get the old models (before migration)
        old_apps = executor.loader.project_state(self.migrate_from).apps
        self.Statement = old_apps.get_model(self.app, "Statement")

        # Create statements with different combinations of submitted/confirmed
        # created_by is nullable, so we don't need to create a Member
        self.unsubmitted = self.Statement.objects.create(
            short_description="Unsubmitted Statement", submitted=False, confirmed=False
        )

        self.submitted = self.Statement.objects.create(
            short_description="Submitted Statement", submitted=True, confirmed=False
        )

        self.confirmed = self.Statement.objects.create(
            short_description="Confirmed Statement", submitted=True, confirmed=True
        )

    def test_status_field_migration(self):
        """Test that status field is correctly set from old submitted/confirmed fields."""
        # Run the migration
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(self.migrate_to)

        # Get the new models (after migration)
        new_apps = executor.loader.project_state(self.migrate_to).apps
        Statement = new_apps.get_model(self.app, "Statement")

        # Constants from the Statement model
        UNSUBMITTED = 0
        SUBMITTED = 1
        CONFIRMED = 2

        # Verify the migration worked correctly
        unsubmitted = Statement.objects.get(pk=self.unsubmitted.pk)
        self.assertEqual(
            unsubmitted.status,
            UNSUBMITTED,
            "Statement with submitted=False, confirmed=False should have status=UNSUBMITTED",
        )

        submitted = Statement.objects.get(pk=self.submitted.pk)
        self.assertEqual(
            submitted.status,
            SUBMITTED,
            "Statement with submitted=True, confirmed=False should have status=SUBMITTED",
        )

        confirmed = Statement.objects.get(pk=self.confirmed.pk)
        self.assertEqual(
            confirmed.status,
            CONFIRMED,
            "Statement with submitted=True, confirmed=True should have status=CONFIRMED",
        )


class StatementSettingsSnapshotMigrationTestCase(MigrationTestCase):
    app = "finance"
    migrate_from = [("finance", "0012_statementonexcursionproxy")]
    migrate_to = [("finance", "0013_statement_settings_snapshot")]

    def setUp(self):
        executor = MigrationExecutor(connection)
        executor.migrate(self.migrate_from)
        old_apps = executor.loader.project_state(self.migrate_from).apps
        self.Statement = old_apps.get_model(self.app, "Statement")

        self.unsubmitted = self.Statement.objects.create(
            short_description="Unsubmitted Statement",
            status=0,
        )
        self.submitted = self.Statement.objects.create(
            short_description="Submitted Statement",
            status=1,
        )
        self.confirmed = self.Statement.objects.create(
            short_description="Confirmed Statement",
            status=2,
        )

    def test_settings_snapshot_backfilled_for_submitted_and_confirmed(self):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(self.migrate_to)

        new_apps = executor.loader.project_state(self.migrate_to).apps
        Statement = new_apps.get_model(self.app, "Statement")

        submitted = Statement.objects.get(pk=self.submitted.pk)
        confirmed = Statement.objects.get(pk=self.confirmed.pk)
        unsubmitted = Statement.objects.get(pk=self.unsubmitted.pk)

        self.assertIsInstance(submitted.settings_snapshot, dict)
        self.assertIn("ALLOWANCE_PER_DAY", submitted.settings_snapshot)
        self.assertIn("captured_at", submitted.settings_snapshot)
        self.assertEqual(
            confirmed.settings_snapshot["MAX_NIGHT_COST"],
            float(settings.MAX_NIGHT_COST),
        )
        self.assertEqual(unsubmitted.settings_snapshot, {})


class RulesetStoreMigrationTestCase(MigrationTestCase):
    """What ``0016`` does to a database that already holds statements.

    The four things the migration promises, in order: the reference ruleset
    becomes the first stored version, every statement is bound to it, a
    settled statement keeps the numbers it was submitted with, and a paid
    statement's transactions become its obligations.
    """

    app = "finance"
    migrate_from = [("finance", "0015_ruleset_store")]
    migrate_to = [("finance", "0016_import_reference_ruleset")]

    def setUp(self):
        executor = MigrationExecutor(connection)
        executor.migrate(self.migrate_from)
        old_apps = executor.loader.project_state(self.migrate_from).apps
        Statement = old_apps.get_model(self.app, "Statement")
        Transaction = old_apps.get_model(self.app, "Transaction")
        Member = old_apps.get_model("members", "Member")

        self.member = Member.objects.create(
            prename="Alt", lastname="Bestand", email=settings.TEST_MAIL, gender=0
        )
        self.draft = Statement.objects.create(short_description="Entwurf", status=0)
        self.submitted = Statement.objects.create(
            short_description="Eingereicht",
            status=1,
            settings_snapshot={"ALLOWANCE_PER_DAY": 17.0, "captured_at": "2020-01-01T00:00:00"},
        )
        self.paid = Statement.objects.create(
            short_description="Bezahlt",
            status=2,
            settings_snapshot={"ALLOWANCE_PER_DAY": 19.0},
        )
        Transaction.objects.create(
            reference="Beleg", amount=Decimal("42.00"), member=self.member, statement=self.paid
        )
        Transaction.objects.create(
            reference="abzüglich Org-Beitrag",
            amount=Decimal("-12.00"),
            member=self.member,
            statement=self.paid,
        )
        # A paid statement with nothing booked against it: there is nothing to
        # materialise, and that has to be as uneventful as it sounds.
        self.paid_without_transactions = Statement.objects.create(
            short_description="Bezahlt, leer", status=2
        )

    def _migrate(self):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(self.migrate_to)
        return executor.loader.project_state(self.migrate_to).apps

    def test_the_reference_ruleset_becomes_the_first_version(self):
        apps = self._migrate()
        RuleSet = apps.get_model(self.app, "RuleSet")
        version = RuleSet.objects.get()
        self.assertEqual(version.name, "heidelberg")
        self.assertEqual(version.state, 1)
        self.assertIn("__init__.py", version.sources)
        self.assertEqual(version.params["ALLOWANCE_PER_DAY"], str(settings.ALLOWANCE_PER_DAY))
        self.assertEqual(version.hash, version_hash(version.sources, version.params))

    def test_every_statement_is_bound_and_keeps_its_own_numbers(self):
        apps = self._migrate()
        Statement = apps.get_model(self.app, "Statement")
        draft = Statement.objects.get(pk=self.draft.pk)
        submitted = Statement.objects.get(pk=self.submitted.pk)
        paid = Statement.objects.get(pk=self.paid.pk)
        self.assertTrue(draft.ruleset_hash)
        self.assertEqual(
            draft.ruleset_snapshot["params"]["ALLOWANCE_PER_DAY"], str(settings.ALLOWANCE_PER_DAY)
        )
        # A statement that was submitted keeps what it was submitted with.
        self.assertEqual(submitted.ruleset_snapshot["params"]["ALLOWANCE_PER_DAY"], "17.0")
        self.assertEqual(paid.ruleset_snapshot["params"]["ALLOWANCE_PER_DAY"], "19.0")
        self.assertNotIn("captured_at", submitted.ruleset_snapshot["params"])

    def test_a_paid_statements_transactions_become_its_obligations(self):
        apps = self._migrate()
        Obligation = apps.get_model(self.app, "Obligation")
        rows = list(Obligation.objects.filter(statement_id=self.paid.pk).order_by("position"))
        self.assertEqual(len(rows), 3, "two transactions and the balancing row")
        self.assertEqual(rows[0].amount_cents, 4200)
        self.assertEqual(rows[0].source_kind, "section")
        self.assertEqual(rows[0].destination_member_id, self.member.pk)
        self.assertEqual(rows[0].destination_name, "Alt Bestand")
        self.assertEqual(rows[0].category, "legacy")
        self.assertIsNotNone(rows[0].frozen_at)
        # A negative transaction is money charged against the member.
        self.assertEqual(rows[1].amount_cents, 1200)
        self.assertEqual(rows[1].source_member_id, self.member.pk)
        self.assertEqual(rows[1].destination_kind, "section")
        # And the books close at what the section paid out net.
        self.assertEqual(rows[2].rule_id, "balance")
        self.assertEqual(rows[2].amount_cents, 3000)
        self.assertEqual(rows[2].source_kind, "participants")
        # Statements that are not paid out keep their figures the rules'.
        self.assertEqual(Obligation.objects.filter(statement_id=self.draft.pk).count(), 0)
        self.assertEqual(Obligation.objects.filter(statement_id=self.submitted.pk).count(), 0)
        self.assertEqual(
            Obligation.objects.filter(statement_id=self.paid_without_transactions.pk).count(), 0
        )

    def test_the_data_can_be_unwound_again(self):
        self._migrate()
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(self.migrate_from)
        apps = executor.loader.project_state(self.migrate_from).apps
        Statement = apps.get_model(self.app, "Statement")
        Obligation = apps.get_model(self.app, "Obligation")
        self.assertEqual(Obligation.objects.count(), 0)
        self.assertEqual(Statement.objects.exclude(ruleset_hash="").count(), 0)


class AnswersFromColumnsMigrationTestCase(django.test.TransactionTestCase):
    """What ``0021`` and ``0022`` do to a database that already holds statements.

    The one thing ``0021`` must not do is read ``Statement.inputs``. That field
    was written beside the four columns and read by nothing for three releases,
    so it drifts: the fixture below gives one statement a stale ``inputs`` that
    disagrees with its columns on every key, and the assertions say the columns
    won. Neuter the migration by having it start from ``statement.inputs``
    instead and ``test_the_columns_win_over_a_stale_inputs_field`` goes red on
    all four keys.
    """

    app = "finance"
    migrate_from = [("finance", "0020_approval_signers")]
    migrate_to = [("finance", "0022_remove_statement_heidelberg_columns")]

    def setUp(self):
        executor = MigrationExecutor(connection)
        executor.migrate(self.migrate_from)
        old_apps = executor.loader.project_state(self.migrate_from).apps
        Statement = old_apps.get_model(self.app, "Statement")
        Member = old_apps.get_model("members", "Member")

        self.anna = Member.objects.create(
            prename="Anna", lastname="Ärmel", email=settings.TEST_MAIL, gender=0
        )
        self.bodo = Member.objects.create(
            prename="Bodo", lastname="Biwak", email=settings.TEST_MAIL, gender=0
        )
        self.filled = Statement.objects.create(
            short_description="Alles ausgefüllt",
            status=0,
            night_cost=Decimal("27.00"),
            subsidy_to=self.anna,
            ljp_to=self.bodo,
        )
        self.filled.allowance_to.set([self.bodo, self.anna])
        # The drift this migration exists to not believe: every key disagrees
        # with the column beside it, plus one key no ruleset asks for.
        self.drifted = Statement.objects.create(
            short_description="Veraltete Antworten",
            status=1,
            night_cost=Decimal("9.50"),
            subsidy_to=self.bodo,
            inputs={
                "night_cost": "99.00",
                "allowance_to": [self.anna.pk],
                "subsidy_to": self.anna.pk,
                "ljp_to": self.anna.pk,
                "retired_question": "nobody asks this any more",
            },
        )
        self.empty = Statement.objects.create(short_description="Nichts davon", status=0)
        # Leave the database where the suite expects it. The through table that
        # reversing ``0022`` re-creates is not in the current model state, so
        # the flush between tests does not clear it and the next test's member
        # rows trip its foreign key.
        self.addCleanup(self._migrate)

    def _migrate(self, target=None):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(target or self.migrate_to)
        return executor.loader.project_state(target or self.migrate_to).apps

    def test_every_answer_arrives_under_the_key_the_rules_declare(self):
        apps = self._migrate()
        Statement = apps.get_model(self.app, "Statement")
        answers = Statement.objects.get(pk=self.filled.pk).inputs
        self.assertEqual(answers["night_cost"], "27.00")
        # Sorted, which is the order the engine fed the rules before this, so
        # the migration cannot change an amount.
        self.assertEqual(answers["allowance_to"], sorted([self.anna.pk, self.bodo.pk]))
        self.assertEqual(answers["subsidy_to"], self.anna.pk)
        self.assertEqual(answers["ljp_to"], self.bodo.pk)

    def test_a_statement_that_answered_nothing_says_so(self):
        apps = self._migrate()
        Statement = apps.get_model(self.app, "Statement")
        answers = Statement.objects.get(pk=self.empty.pk).inputs
        self.assertEqual(answers["night_cost"], "0.00")
        self.assertEqual(answers["allowance_to"], [])
        self.assertIsNone(answers["subsidy_to"])
        self.assertIsNone(answers["ljp_to"])

    def test_the_columns_win_over_a_stale_inputs_field(self):
        apps = self._migrate()
        Statement = apps.get_model(self.app, "Statement")
        answers = Statement.objects.get(pk=self.drifted.pk).inputs
        self.assertEqual(answers["night_cost"], "9.50")
        self.assertEqual(answers["allowance_to"], [])
        self.assertEqual(answers["subsidy_to"], self.bodo.pk)
        self.assertIsNone(answers["ljp_to"])
        # A key no column holds is nobody's to overwrite, so it stays.
        self.assertEqual(answers["retired_question"], "nobody asks this any more")

    def test_the_columns_are_gone(self):
        apps = self._migrate()
        Statement = apps.get_model(self.app, "Statement")
        names = {field.name for field in Statement._meta.get_fields()}
        self.assertFalse(
            names & {"night_cost", "allowance_to", "subsidy_to", "ljp_to"},
            "the Heidelberg columns are still on the table",
        )

    def test_the_data_can_be_unwound_again(self):
        self._migrate()
        apps = self._migrate(self.migrate_from)
        Statement = apps.get_model(self.app, "Statement")
        filled = Statement.objects.get(pk=self.filled.pk)
        self.assertEqual(filled.night_cost, Decimal("27.00"))
        self.assertEqual(filled.subsidy_to_id, self.anna.pk)
        self.assertEqual(filled.ljp_to_id, self.bodo.pk)
        self.assertEqual(
            sorted(member.pk for member in filled.allowance_to.all()),
            sorted([self.anna.pk, self.bodo.pk]),
        )
        empty = Statement.objects.get(pk=self.empty.pk)
        self.assertEqual(empty.night_cost, Decimal(0))
        self.assertIsNone(empty.subsidy_to_id)

    def test_a_recipient_deleted_in_between_comes_back_as_nobody(self):
        """What reversing cannot restore, and why that is the right answer.

        The columns were ``SET_NULL`` and the through rows cascaded, so a
        member deleted while the answers lived in JSON would not have been in a
        foreign key either.
        """
        self._migrate()
        apps = self._migrate(self.migrate_to)
        Member = apps.get_model("members", "Member")
        Member.objects.filter(pk=self.anna.pk).delete()
        apps = self._migrate(self.migrate_from)
        Statement = apps.get_model(self.app, "Statement")
        filled = Statement.objects.get(pk=self.filled.pk)
        self.assertIsNone(filled.subsidy_to_id)
        self.assertEqual([member.pk for member in filled.allowance_to.all()], [self.bodo.pk])


class RetiredAtMigrationTestCase(django.test.TransactionTestCase):
    """``retired_at`` is back-filled from the import that closed the row.

    Before a backdated ``valid_from`` was possible, a version's ``valid_to``
    was both "its rules ended here" and "Kompass was told here", so the two
    can be separated for existing rows without guessing: the successor's
    ``imported_at`` *is* the moment Kompass stopped applying the older
    version. Where no successor is recorded, the column stays ``NULL`` —
    "not recorded" rather than a timestamp nobody can stand behind.
    """

    app = "finance"
    migrate_from = [("finance", "0023_approval_constraint_superseded")]
    migrate_to = [("finance", "0024_ruleset_retired_at")]

    def setUp(self):
        executor = MigrationExecutor(connection)
        executor.migrate(self.migrate_from)
        old_apps = executor.loader.project_state(self.migrate_from).apps
        RuleSet = old_apps.get_model(self.app, "RuleSet")
        now = timezone.now()
        self.replaced = RuleSet.objects.create(
            name="januar",
            hash="a" * 64,
            state=2,
            valid_from=now - timezone.timedelta(days=120),
            valid_to=now - timezone.timedelta(days=60),
        )
        self.successor = RuleSet.objects.create(
            name="maerz",
            hash="b" * 64,
            state=1,
            valid_from=now - timezone.timedelta(days=60),
            supersedes=self.replaced,
        )
        # `imported_at` is `auto_now_add`, so it is moved afterwards: the
        # point of the fixture is that the two instants differ.
        self.told_on = now - timezone.timedelta(days=59)
        RuleSet.objects.filter(pk=self.successor.pk).update(imported_at=self.told_on)
        self.in_force = RuleSet.objects.create(name="jetzt", hash="c" * 64, state=1)
        self.orphan = RuleSet.objects.create(
            name="ohne-nachfolger",
            hash="d" * 64,
            state=2,
            valid_from=now - timezone.timedelta(days=10),
            valid_to=now - timezone.timedelta(days=5),
        )

    def test_when_kompass_stopped_applying_each_version(self):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(self.migrate_to)
        apps = executor.loader.project_state(self.migrate_to).apps
        RuleSet = apps.get_model(self.app, "RuleSet")
        replaced = RuleSet.objects.get(pk=self.replaced.pk)
        self.assertEqual(replaced.retired_at, self.told_on)
        self.assertLess(replaced.valid_to, replaced.retired_at)
        self.assertIsNone(RuleSet.objects.get(pk=self.in_force.pk).retired_at)
        self.assertIsNone(
            RuleSet.objects.get(pk=self.orphan.pk).retired_at,
            "not recorded, rather than a timestamp nobody can stand behind",
        )


class LegacyObligationsMigrationTestCase(MigrationTestCase):
    """What ``0027`` does to statements paid out under 2.0.1.

    The fixture is built on the 2.0.1 schema (``0013``): the four answer
    columns, the float snapshot ``submit()`` captured, and the transactions
    ``generate_transactions`` booked, reduced per member as the finance officer
    did. Then the whole chain runs, and the paid statement has to show what
    2.0.1 showed — read through today's models, the way the summary, the LJP
    proof, the seminar report and the Excel export read it.
    """

    app = "finance"
    migrate_from = [("finance", "0013_statement_settings_snapshot")]
    #: What 2.0.1 captured at ``submit()``, as floats.
    snapshot = {
        "ALLOWANCE_PER_DAY": 22.0,
        "MAX_NIGHT_COST": 11.0,
        "AID_PER_KM_TRAIN": 0.15,
        "AID_PER_KM_CAR": 0.1,
        "EXCURSION_ORG_FEE": 10.0,
        "LJP_CONTRIBUTION_PER_DAY": 25.0,
        "LJP_TAX": 0.0,
        "captured_at": "2025-07-20T10:00:00+00:00",
    }

    def setUp(self):
        executor = MigrationExecutor(connection)
        executor.migrate(self.migrate_from)
        others = [node for node in executor.loader.graph.leaf_nodes() if node[0] != self.app]
        apps = executor.loader.project_state(self.migrate_from + others).apps
        self.Statement = apps.get_model(self.app, "Statement")
        self.Bill = apps.get_model(self.app, "Bill")
        self.Transaction = apps.get_model(self.app, "Transaction")
        self.Member = apps.get_model("members", "Member")
        self.Freizeit = apps.get_model("members", "Freizeit")
        self.NewMemberOnList = apps.get_model("members", "NewMemberOnList")
        self.LJPProposal = apps.get_model("members", "LJPProposal")
        self.Intervention = apps.get_model("members", "Intervention")
        ContentType = apps.get_model("contenttypes", "ContentType")
        self.on_excursions, _ = ContentType.objects.get_or_create(
            app_label="members", model="freizeit"
        )
        self.paid_on = timezone.make_aware(timezone.datetime(2025, 8, 1, 10))

        # A weekend trip by car, two leaders, eight participants of whom two are
        # 27 or older, an LJP application, a covered hut and uncovered material.
        trip = self._trip(
            "Wochenende",
            start=(2025, 7, 4, 8),
            end=(2025, 7, 6, 17),
            kilometers=120,
            approach=2,
            leaders=2,
            births=[2010, 2010, 2011, 2009, 2008, 2012, 1995, 1985],
        )
        self.anna, self.bodo = trip["leaders"]
        proposal = self.LJPProposal.objects.create(
            title="Wochenende", category=1, goal=2, excursion=trip["excursion"]
        )
        for day in range(3):
            self.Intervention.objects.create(
                date_start=timezone.make_aware(timezone.datetime(2025, 7, 4 + day, 9)),
                duration=Decimal("6.00"),
                activity="Programm",
                ljp_proposal=proposal,
            )
        self.paid = self._statement(
            "Bezahlt unter 2.0.1",
            excursion=trip["excursion"],
            night_cost=Decimal("12.50"),
            subsidy_to=self.anna,
            ljp_to=self.bodo,
            allowance_to=[self.anna, self.bodo],
        )
        self._bill(self.paid, "Hütte", "300.00", covered=True, paid_by=self.anna)
        self._bill(self.paid, "Material", "80.05", covered=False, paid_by=self.bodo)
        # Hut 300.00 + allowance 66.00 + subsidy 68.00 - org fee 60.00, reduced.
        self._booked(self.paid, self.anna, "374.00")
        self._booked(self.paid, self.bodo, "66.00")
        self._booked(self.paid, self.bodo, "80.05")

        # A day trip by train for a qualification: one leader, two participants,
        # so nobody is refinanced and the LJP contribution is nil. 2.0.1 still
        # booked the two zeros.
        day = self._trip(
            "Kurs",
            start=(2025, 5, 10, 13),
            end=(2025, 5, 10, 18),
            kilometers=40,
            approach=0,
            leaders=1,
            births=[1990, None],
        )
        (self.carla,) = day["leaders"]
        self.LJPProposal.objects.create(
            title="Kurs", category=1, goal=1, excursion=day["excursion"]
        )
        self.course = self._statement(
            "Kurs",
            excursion=day["excursion"],
            subsidy_to=self.carla,
            ljp_to=self.carla,
            allowance_to=[self.carla],
        )
        self._booked(self.course, self.carla, "11.00")
        self._booked(self.course, self.carla, "0.00")
        self._booked(self.course, self.carla, "0.00")

        # Receipts only: one covered with a payer, one covered without, one not.
        self.dora = self._member("Dora", 1980)
        self.receipts = self._statement("Nur Belege")
        self._bill(self.receipts, "Bus", "12.35", covered=True, paid_by=self.dora)
        self._bill(self.receipts, "Kasse", "5.00", covered=True, paid_by=None)
        self._bill(self.receipts, "Snack", "3.33", covered=False, paid_by=self.dora)
        self._booked(self.receipts, self.dora, "12.35")

        # Booked by hand: the transactions say something the figures do not.
        hand = self._trip(
            "Von Hand",
            start=(2025, 6, 1, 14),
            end=(2025, 6, 2, 10),
            kilometers=0,
            approach=0,
            leaders=1,
            births=[2010, 2010, 2010, 2010, 2010],
        )
        (self.emil,) = hand["leaders"]
        self.by_hand = self._statement(
            "Von Hand", excursion=hand["excursion"], allowance_to=[self.emil]
        )
        self._booked(self.by_hand, self.emil, "50.00")

        # The 90 % cap on an exact half cent: 0.9 × 80.05 = 72.045, which
        # 2.0.1's float rounded up. Nobody claims an allowance or a subsidy.
        self.half_cent, self.half_cent_leader = self._ljp_only(
            "Halber Cent", seminar_hours="6.00", uncovered="80.05"
        )
        self._booked(self.half_cent, self.half_cent_leader, "72.05")

        # The per-day cap: 25.00 € × 6 people × half a seminar day = 75.00 €,
        # well under 90 % of the 200.00 € the trip cost.
        self.per_day, leader = self._ljp_only("Pro Tag", seminar_hours="3.00", uncovered="200.00")
        self._booked(self.per_day, leader, "75.00")

        # The organisation fee with two allowance recipients and no subsidy:
        # 2.0.1 charged it to the one with the lowest id, whatever the order.
        fee = self._trip(
            "Gebühr",
            start=(2025, 6, 21, 8),
            end=(2025, 6, 21, 18),
            kilometers=0,
            approach=0,
            leaders=2,
            births=[2010, 2010, 2010, 1985],
        )
        self.fee_first, self.fee_second = fee["leaders"]
        self.org_fee = self._statement(
            "Gebühr",
            excursion=fee["excursion"],
            allowance_to=[self.fee_second, self.fee_first],
        )
        # 22.00 € allowance each, less 10.00 € × 1 day × 1 participant of 40.
        self._booked(self.org_fee, self.fee_first, "12.00")
        self._booked(self.org_fee, self.fee_second, "22.00")

        # Nothing to categorise: no receipts, no claims, one zero booked.
        self.nothing = self._statement("Nichts")
        self._booked(self.nothing, self.dora, "0.00")

        self.paid_without_transactions = self._statement("Bezahlt, leer")
        self.submitted = self._statement("Eingereicht", status=1)
        self._bill(self.submitted, "Bus", "9.00", covered=True, paid_by=self.dora)

    def _ljp_only(self, name, *, seminar_hours, uncovered):
        """A day trip, one leader and five 15-year-olds, that claims only the LJP."""
        trip = self._trip(
            name,
            start=(2025, 6, 14, 9),
            end=(2025, 6, 14, 18),
            kilometers=0,
            approach=0,
            leaders=1,
            births=[2010] * 5,
        )
        (leader,) = trip["leaders"]
        proposal = self.LJPProposal.objects.create(
            title=name, category=1, goal=2, excursion=trip["excursion"]
        )
        self.Intervention.objects.create(
            date_start=timezone.make_aware(timezone.datetime(2025, 6, 14, 10)),
            duration=Decimal(seminar_hours),
            activity="Programm",
            ljp_proposal=proposal,
        )
        statement = self._statement(name, excursion=trip["excursion"], ljp_to=leader)
        self._bill(statement, "Material", uncovered, covered=False, paid_by=leader)
        return statement, leader

    def _member(self, name, born):
        return self.Member.objects.create(
            prename=name,
            lastname="Bestand",
            email=settings.TEST_MAIL,
            gender=0,
            birth_date=timezone.datetime(born, 3, 1).date() if born else None,
        )

    def _trip(self, name, *, start, end, kilometers, approach, leaders, births):
        excursion = self.Freizeit.objects.create(
            name=name,
            kilometers_traveled=kilometers,
            tour_type=0,
            tour_approach=approach,
            difficulty=1,
            date=timezone.make_aware(timezone.datetime(*start)),
            end=timezone.make_aware(timezone.datetime(*end)),
        )
        staff = [self._member(f"{name} JL{index}", 2000) for index in range(leaders)]
        excursion.jugendleiter.set(staff)
        for index, born in enumerate(births):
            self.NewMemberOnList.objects.create(
                member=self._member(f"{name} TN{index}", born),
                content_type=self.on_excursions,
                object_id=excursion.pk,
            )
        return {"excursion": excursion, "leaders": staff}

    def _statement(self, name, *, status=2, allowance_to=(), **columns):
        statement = self.Statement.objects.create(
            short_description=name,
            status=status,
            settings_snapshot=self.snapshot,
            confirmed_date=self.paid_on if status == 2 else None,
            **columns,
        )
        statement.allowance_to.set(allowance_to)
        return statement

    def _bill(self, statement, description, amount, *, covered, paid_by):
        self.Bill.objects.create(
            statement=statement,
            short_description=description,
            amount=Decimal(amount),
            costs_covered=covered,
            paid_by=paid_by,
        )

    def _booked(self, statement, member, amount):
        self.Transaction.objects.create(
            reference="2.0.1", amount=Decimal(amount), member=member, statement=statement
        )

    def _migrate(self, target=None):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        if target is not None:
            executor.migrate(target)
            return None
        with self.assertLogs("finance.migrations", level="WARNING") as logged:
            executor.migrate(executor.loader.graph.leaf_nodes())
        return logged.output

    def _rows(self, statement, **filters):
        from finance.store import Obligation

        return list(
            Obligation.objects.filter(statement_id=statement.pk, **filters).order_by("position")
        )

    def test_a_statement_paid_under_v201_keeps_its_totals(self):
        from finance.legacy_arithmetic import legacy
        from finance.models import Statement

        self._migrate()
        statement = Statement.objects.get(pk=self.paid.pk)
        expected = {
            "total_allowance": Decimal("132.00"),
            "total_subsidies": Decimal("68.00"),
            "total_org_fee": Decimal("60.00"),
            "paid_ljp_contributions": Decimal("80.05"),
            "total_staff": Decimal("200.00"),
            "total_staff_paid": Decimal("140.00"),
            "total_theoretic": Decimal("512.05"),
            "total": Decimal("520.05"),
        }
        self.assertEqual({key: getattr(statement, key) for key in expected}, expected)
        # The same figures the 2.0.1 properties compute from the migrated data.
        for figure in ("total_allowance", "total_subsidies", "total_staff", "total"):
            self.assertEqual(getattr(statement, figure), getattr(legacy, figure)(statement))
        self.assertEqual(statement.paid_ljp_contributions, legacy.paid_ljp_contributions(statement))
        self.assertEqual(statement.total_org_fee, legacy.total_org_fee(statement))
        self.assertEqual(statement.org_fee_payant.pk, self.anna.pk)
        self.assertEqual(statement.transaction_issues, [])
        # The receipt is listed once, as a receipt, not again as a payout line.
        self.assertEqual(
            [(line["category"], line["amount"]) for line in statement.payout_lines()],
            [
                ("allowance", Decimal("66.00")),
                ("allowance", Decimal("66.00")),
                ("subsidy", Decimal("68.00")),
                ("org_fee", Decimal("-60.00")),
                ("ljp", Decimal("80.05")),
            ],
        )
        self.assertEqual(statement.payout_lines()[0]["explanation"], "3.0 Tage × 22.0 €")

    def test_the_legacy_record_is_superseded_not_deleted(self):
        self._migrate()
        old = self._rows(self.paid, superseded_at__isnull=False)
        self.assertEqual(
            [row.category for row in old], ["legacy"] * 3 + ["participant_contribution"]
        )
        new = self._rows(self.paid, superseded_at=None)
        self.assertEqual({row.frozen_at for row in new}, {self.paid_on})
        self.assertEqual({row.rule_id for row in new[:-1]}, {"legacy"})
        self.assertEqual(new[-1].rule_id, "balance")
        self.assertEqual(new[-1].amount_cents, 52005)
        self.assertEqual(new[0].destination_name, "Wochenende JL0 Bestand")
        self.assertEqual(new[4].source_member_id, self.anna.pk)

    def test_a_course_without_refinanced_leaders(self):
        from finance.models import Statement

        self._migrate()
        statement = Statement.objects.get(pk=self.course.pk)
        self.assertEqual(statement.total_allowance, Decimal("11.00"))
        self.assertEqual(statement.total_subsidies, Decimal("0.00"))
        self.assertEqual(statement.total_org_fee, Decimal("0.00"))
        self.assertEqual(statement.paid_ljp_contributions, Decimal("0.00"))
        self.assertEqual(statement.total, Decimal("11.00"))

    def test_receipts_without_a_payer_still_count(self):
        from finance.legacy_arithmetic import legacy
        from finance.models import Statement

        self._migrate()
        statement = Statement.objects.get(pk=self.receipts.pk)
        self.assertEqual(statement.total, Decimal("17.35"))
        self.assertEqual(statement.total, legacy.total(statement))
        self.assertEqual(
            [
                (row.category, row.destination_kind)
                for row in self._rows(statement, superseded_at=None)
            ],
            [("bill", "member"), ("bill", "participants"), ("participant_contribution", "section")],
        )

    def test_a_statement_that_does_not_reconcile_keeps_its_legacy_rows(self):
        logged = self._migrate()
        self.assertEqual(len(logged), 1)
        self.assertIn(f"statement {self.by_hand.pk} (Von Hand)", logged[0])
        rows = self._rows(self.by_hand)
        self.assertEqual([row.category for row in rows], ["legacy", "participant_contribution"])
        self.assertTrue(all(row.superseded_at is None for row in rows))
        # Nothing else is touched.
        self.assertEqual(self._rows(self.paid_without_transactions), [])
        self.assertEqual(self._rows(self.submitted), [])

    def _live(self, statement):
        return [
            (row.category, row.source_member_id, row.destination_member_id, row.amount_cents)
            for row in self._rows(statement, superseded_at=None)
        ]

    def test_the_ljp_share_rounds_a_half_cent_as_v201_did(self):
        from finance.legacy_arithmetic import legacy
        from finance.models import Statement
        from finance.rulesets.heidelberg import ljp_share

        self._migrate()
        statement = Statement.objects.get(pk=self.half_cent.pk)
        self.assertEqual(statement.paid_ljp_contributions, Decimal("72.05"))
        self.assertEqual(legacy.paid_ljp_contributions(statement), Decimal("72.05"))
        # The figure the reference ruleset pays since #428.
        share = ljp_share(Decimal(0), Decimal("80.05"), Decimal(0))
        self.assertEqual(
            share.quantize(Decimal(".01"), rounding="ROUND_HALF_DOWN"), Decimal("72.05")
        )
        self.assertEqual(self._live(statement)[0], ("ljp", None, self.half_cent_leader.pk, 7205))

    def test_the_migration_computes_the_ljp_share_like_the_ruleset(self):
        from importlib import import_module

        from finance.rulesets.heidelberg import ljp_share

        migration = import_module("finance.migrations.0027_categorise_legacy_obligations")
        for tax in ("0", "0.1", "0.2"):
            for cents in (95, 8005, 10005, 12345, 99995):
                for staff in ("0", "66.00", "134.50"):
                    with self.subTest(tax=tax, cents=cents, staff=staff):
                        amount = Decimal(cents) / 100
                        self.assertEqual(
                            Decimal(
                                migration._ljp_share(float(tax), float(amount), Decimal(staff))
                            ),
                            ljp_share(Decimal(tax), amount, Decimal(staff)),
                        )

    def test_the_ljp_contribution_is_capped_per_day(self):
        from finance.legacy_arithmetic import legacy
        from finance.models import Statement

        self._migrate()
        statement = Statement.objects.get(pk=self.per_day.pk)
        self.assertEqual(statement.paid_ljp_contributions, Decimal("75.00"))
        self.assertEqual(legacy.paid_ljp_contributions(statement), Decimal("75.00"))

    def test_the_org_fee_falls_to_the_first_allowance_recipient(self):
        from finance.legacy_arithmetic import legacy
        from finance.models import Statement

        self._migrate()
        statement = Statement.objects.get(pk=self.org_fee.pk)
        self.assertEqual(statement.total_org_fee, Decimal("10.00"))
        self.assertEqual(statement.org_fee_payant.pk, self.fee_first.pk)
        self.assertEqual(legacy.org_fee_payant(statement).pk, self.fee_first.pk)
        self.assertEqual(
            self._live(statement),
            [
                ("allowance", None, self.fee_first.pk, 2200),
                ("allowance", None, self.fee_second.pk, 2200),
                ("org_fee", self.fee_first.pk, None, 1000),
                ("participant_contribution", None, None, 3400),
            ],
        )

    def test_a_statement_with_nothing_to_categorise_stays_legacy(self):
        self._migrate()
        rows = self._rows(self.nothing)
        self.assertEqual([row.category for row in rows], ["legacy", "participant_contribution"])
        self.assertTrue(all(row.superseded_at is None for row in rows))

    def test_the_split_can_be_unwound_again(self):
        self._migrate()
        self._migrate([("finance", "0026_rebind_rejected_drafts")])
        rows = self._rows(self.paid)
        self.assertEqual(
            [row.category for row in rows], ["legacy"] * 3 + ["participant_contribution"]
        )
        self.assertTrue(all(row.superseded_at is None for row in rows))
