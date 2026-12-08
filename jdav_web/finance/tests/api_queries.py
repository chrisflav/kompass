"""Query-count tests for the finance API statements, bills and transactions."""

import datetime
import json
from unittest.mock import patch

from django.contrib.auth.models import Permission
from django.contrib.auth.models import User
from django.contrib.contenttypes.models import ContentType
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from finance.models import Bill
from finance.models import Ledger
from finance.models import Statement
from finance.models import Transaction
from members.models import Freizeit
from members.models import Intervention
from members.models import LJPProposal
from members.models import NewMemberOnList
from members.tests.api import make_member_user
from members.tests.api_queries import QueryCountMixin


class StatementListQueryCountTestCase(QueryCountMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.manager_user, cls.manager = make_member_user("manager")
        for codename in ("list_global_statement", "view_global_statement", "view_transaction"):
            cls.manager_user.user_permissions.add(
                Permission.objects.get(content_type__app_label="finance", codename=codename)
            )
        cls.manager_user = User.objects.get(pk=cls.manager_user.pk)

    def make_statement(self, with_excursion, with_ljp):
        leaders = [self.make_member("leader"), self.make_member("leader")]
        leaders[0].group.set([self.make_group()])
        excursion = None
        if with_excursion:
            participants = [self.make_member() for _ in range(4)]
            excursion = self.make_excursion(participants=participants, leaders=leaders)
        statement = Statement.objects.create(
            short_description="Abrechnung",
            explanation="",
            excursion=excursion,
            created_by=leaders[0],
            inputs={
                "night_cost": "20",
                "subsidy_to": leaders[0].pk,
                "ljp_to": leaders[1].pk if with_ljp else None,
                "allowance_to": sorted(leader.pk for leader in leaders),
            },
        )
        for covered in (True, False):
            Bill.objects.create(
                statement=statement,
                short_description="Beleg",
                amount=12,
                paid_by=leaders[1],
                costs_covered=covered,
            )
        if with_ljp:
            proposal = LJPProposal.objects.create(
                title="Seminar",
                category=LJPProposal.LJP_STAFF_TRAINING,
                goal=LJPProposal.LJP_ENVIRONMENT,
                goal_strategy="Strategie",
                not_bw_reason=LJPProposal.NOT_BW_ROOMS,
                excursion=excursion,
            )
            # Two seminar days: one full (5 hours), one half (3 hours).
            for day, hours in ((0, 3), (0, 2), (1, 3)):
                Intervention.objects.create(
                    date_start=excursion.date + datetime.timedelta(days=day),
                    duration=hours,
                    activity="Einheit",
                    ljp_proposal=proposal,
                )
        return statement

    def test_list_statements(self):
        def make_rows(n):
            # Equally many without excursion, with one and with an LJP proposal.
            for i in range(n):
                self.make_statement(with_excursion=i % 3 > 0, with_ljp=i % 3 == 2)

        body = self.assertConstantQueries("/api/finance/statements", self.manager_user, make_rows)
        self.assertEqual(len(body), 9)
        statements = Statement.objects.all()
        self.assertEqual(
            {s["id"]: s["total"] for s in body}, {s.pk: float(s.total) for s in statements}
        )
        ljp = [s for s in statements if s.inputs.get("ljp_to")]
        self.assertEqual(len(ljp), 3)
        self.assertTrue(all(s.excursion.total_seminar_days == 1.5 for s in ljp))
        self.assertTrue(all(s.paid_ljp_contributions > 0 for s in ljp))
        self.assertTrue(all(set(s["created_by"]) == {"id", "name"} for s in body))

    def test_list_statements_scoped(self):
        """A member without global permissions lists their own statements, once each.

        Half of them belong to an excursion with two youth leaders, which
        listed them twice before.
        """
        user, member = make_member_user("creator")
        # Somebody else's statement is not listed.
        self.make_statement(with_excursion=True, with_ljp=False)
        own = []

        def make_rows(n):
            for i in range(n):
                statement = self.make_statement(with_excursion=i % 2 == 0, with_ljp=False)
                Statement.objects.filter(pk=statement.pk).update(created_by=member)
                own.append(statement.pk)

        body = self.assertConstantQueries("/api/finance/statements", user, make_rows)
        self.assertEqual(sorted(s["id"] for s in body), sorted(own))
        self.assertEqual(
            {s["id"]: s["total"] for s in body},
            {s.pk: float(s.total) for s in Statement.objects.filter(pk__in=own)},
        )

    def test_list_statements_as_youth_leader(self):
        """A youth leader of the excursion lists its statement once."""
        user, member = make_member_user("yl")
        statement = self.make_statement(with_excursion=True, with_ljp=False)
        statement.excursion.jugendleiter.add(member)
        r = self.client.get("/api/finance/statements", **self.auth(user))
        self.assertEqual([s["id"] for s in r.json()], [statement.pk])

    def add_bill_and_transaction(self, statement):
        """A covered bill and a transaction, each naming members with a group."""
        payer, recipient, confirmer = (self.make_member() for _ in range(3))
        for member in (payer, recipient, confirmer):
            member.group.set([self.make_group()])
        Bill.objects.create(
            statement=statement,
            short_description="Beleg",
            amount=10,
            paid_by=payer,
            costs_covered=True,
        )
        Transaction.objects.create(
            statement=statement,
            member=recipient,
            amount=10,
            reference="Erstattung",
            ledger=Ledger.objects.create(name="Konto {}".format(self.counter)),
            confirmed_by=confirmer,
        )

    def test_retrieve_statement(self):
        statement = self.make_statement(with_excursion=True, with_ljp=True)

        def make_rows(n):
            for _ in range(n):
                self.add_bill_and_transaction(statement)

        body = self.assertConstantQueries(
            "/api/finance/statements/{}".format(statement.pk), self.manager_user, make_rows
        )
        statement = Statement.objects.get(pk=statement.pk)
        self.assertEqual(len(body["bills"]), 2 + 9)
        self.assertTrue(all(set(b["paid_by"]) == {"id", "name"} for b in body["bills"][2:]))
        self.assertEqual(body["total"], float(statement.total))
        self.assertEqual(body["total_bills"], float(statement.total_bills))
        self.assertEqual(body["paid_ljp_contributions"], float(statement.paid_ljp_contributions))
        self.assertEqual(body["validity"], statement.validity)
        self.assertEqual(len(body["transaction_issues"]), len(statement.transaction_issues))
        self.assertEqual(len(body["excursion"]["participant_ids"]), 6)

    def test_list_bills(self):
        def make_rows(n):
            for _ in range(n):
                self.add_bill_and_transaction(
                    self.make_statement(with_excursion=False, with_ljp=False)
                )

        body = self.assertConstantQueries("/api/finance/bills", self.manager_user, make_rows)
        self.assertEqual(len(body), 9 * 3)
        self.assertEqual(
            {b["id"]: b["paid_by"]["name"] for b in body},
            {b.pk: b.paid_by.name for b in Bill.objects.all()},
        )

    def test_list_transactions(self):
        statement = self.make_statement(with_excursion=False, with_ljp=False)

        def make_rows(n):
            for _ in range(n):
                self.add_bill_and_transaction(statement)

        body = self.assertConstantQueries("/api/finance/transactions", self.manager_user, make_rows)
        self.assertEqual(len(body), 9)
        self.assertTrue(all(set(t["member"]) == {"id", "name"} for t in body))
        self.assertTrue(all(set(t["confirmed_by"]) == {"id", "name"} for t in body))
        self.assertTrue(all(t["ledger"] for t in body))

    def test_list_statement_transactions(self):
        statement = self.make_statement(with_excursion=False, with_ljp=False)
        # Another statement's transactions are not listed.
        self.add_bill_and_transaction(self.make_statement(with_excursion=False, with_ljp=False))

        def make_rows(n):
            for _ in range(n):
                self.add_bill_and_transaction(statement)

        body = self.assertConstantQueries(
            "/api/finance/statements/{}/transactions".format(statement.pk),
            self.manager_user,
            make_rows,
        )
        expected = list(statement.transaction_set.order_by("id"))
        self.assertEqual([t["id"] for t in body], [t.pk for t in expected])
        self.assertEqual([t["member"]["name"] for t in body], [t.member.name for t in expected])


class StatementWriteQueryCountTestCase(QueryCountMixin, TestCase):
    """Saving a statement and the routes that answer with one, as its excursion grows.

    Each read the rules' result anew per figure, and every read walked the
    excursion's list one query per participant: a statement of a 40-person
    excursion cost some 400 queries per save and 1400 per ``PATCH``.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.office, _ = make_member_user("office")
        for codename in (
            "view_global_statement",
            "change_global_statement",
            "process_statementsubmitted",
            "may_manage_confirmed_statements",
        ):
            cls.office.user_permissions.add(
                Permission.objects.get(content_type__app_label="finance", codename=codename)
            )
        cls.office = User.objects.get(pk=cls.office.pk)
        cls.leaders = [cls.make_member("leader"), cls.make_member("leader")]
        cls.excursion = cls.make_excursion(leaders=cls.leaders)
        cls.statement = Statement.objects.create(
            short_description="Abrechnung",
            excursion=cls.excursion,
            created_by=cls.leaders[0],
            inputs={
                "night_cost": "20",
                "subsidy_to": cls.leaders[0].pk,
                "ljp_to": None,
                "allowance_to": sorted(leader.pk for leader in cls.leaders),
            },
        )
        Bill.objects.create(
            statement=cls.statement,
            short_description="Beleg",
            amount=12,
            paid_by=cls.leaders[1],
            costs_covered=True,
        )

    def add_participants(self, n):
        content_type = ContentType.objects.get_for_model(Freizeit)
        for _ in range(n):
            NewMemberOnList.objects.create(
                member=self.make_member(), content_type=content_type, object_id=self.excursion.pk
            )

    def count(self, method, url, body=None):
        headers = self.auth(self.office)
        with CaptureQueriesContext(connection) as ctx:
            if body is None:
                r = self.client.generic(method, url, **headers)
            else:
                r = self.client.generic(
                    method, url, json.dumps(body), "application/json", **headers
                )
        self.assertEqual(r.status_code, 200, r.content)
        return len(ctx.captured_queries), r.json()

    def assertConstant(self, measure):
        """``measure()`` costs the same with 8 and with 24 participants.

        At least 8, so that the rules accept both leaders as recipients of the
        allowance and the statement may be submitted.
        """
        self.add_participants(8)
        measure()
        few, _ = measure()
        self.add_participants(16)
        many, body = measure()
        self.assertEqual(few, many, "{} queries with 8 participants, {} with 24".format(few, many))
        return body

    def test_save_draft(self):
        def measure():
            statement = Statement.objects.get(pk=self.statement.pk)
            with CaptureQueriesContext(connection) as ctx:
                statement.save()
            return len(ctx.captured_queries), None

        self.assertConstant(measure)

    def test_overview(self):
        url = "/api/finance/statements/{}/overview".format(self.statement.pk)
        body = self.assertConstant(lambda: self.count("GET", url))
        self.assertEqual(body["old_participant_count"], self.excursion.old_participant_count)
        self.assertEqual(body["real_staff_count"], Statement.objects.get().real_staff_count)

    def test_update(self):
        url = "/api/finance/statements/{}".format(self.statement.pk)
        body = self.assertConstant(lambda: self.count("PATCH", url, {"explanation": "neu"}))
        statement = Statement.objects.get(pk=self.statement.pk)
        self.assertEqual(body["explanation"], "neu")
        self.assertEqual(body["total"], float(statement.total))

    def test_submit_and_reject(self):
        submit = "/api/finance/statements/{}/submit".format(self.statement.pk)
        reject = "/api/finance/statements/{}/reject".format(self.statement.pk)

        def measure():
            submitted, body = self.count("POST", submit)
            self.assertTrue(body["submitted"])
            rejected, body = self.count("POST", reject)
            self.assertFalse(body["submitted"])
            return submitted + rejected, body

        body = self.assertConstant(measure)
        self.assertEqual(body["total"], float(Statement.objects.get().total))

    def test_create(self):
        url = "/api/finance/statements"
        body = {"short_description": "Neu", "excursion_id": None}
        self.office.user_permissions.add(
            Permission.objects.get(
                content_type__app_label="finance", codename="add_global_statement"
            )
        )
        self.office = User.objects.get(pk=self.office.pk)

        def measure():
            queries, response = self.count("POST", url, body)
            Statement.objects.get(pk=response["id"]).delete()
            return queries, response

        body = self.assertConstant(measure)
        self.assertEqual(body["short_description"], "Neu")

    def test_processing(self):
        """Every step of paying a statement out, and back."""
        base = "/api/finance/statements/{}/".format(self.statement.pk)
        steps = (
            "submit",
            "generate-transactions",
            "reduce-transactions",
            "confirm",
            "unconfirm",
            "reject",
        )
        ledger = Ledger.objects.create(name="Kasse")

        def measure():
            total = 0
            for step in steps:
                if step == "confirm":
                    # What the finance office books them on before paying out.
                    Transaction.objects.filter(statement=self.statement).update(ledger=ledger)
                queries, body = self.count("POST", base + step)
                total += queries
            # Back to the draft it was, for the next measurement.
            Transaction.objects.filter(statement=self.statement).delete()
            return total, body

        body = self.assertConstant(measure)
        self.assertFalse(body["submitted"])
        self.assertEqual(body["total"], float(Statement.objects.get().total))

    def test_confirm_waiting_for_a_second_signature(self):
        """The ``200`` that records one signature of two answers with the statement too."""
        submit = "/api/finance/statements/{}/submit".format(self.statement.pk)
        generate = "/api/finance/statements/{}/generate-transactions".format(self.statement.pk)
        confirm = "/api/finance/statements/{}/confirm".format(self.statement.pk)
        reject = "/api/finance/statements/{}/reject".format(self.statement.pk)

        ledger = Ledger.objects.create(name="Kasse")

        def measure():
            self.count("POST", submit)
            self.count("POST", generate)
            Transaction.objects.filter(statement=self.statement).update(ledger=ledger)
            with patch.object(Statement, "confirm", return_value=False):
                queries, body = self.count("POST", confirm)
            self.assertFalse(body["confirmed"])
            self.count("POST", reject)
            Transaction.objects.filter(statement=self.statement).delete()
            return queries, body

        body = self.assertConstant(measure)
        self.assertEqual(body["total"], float(Statement.objects.get().total))
