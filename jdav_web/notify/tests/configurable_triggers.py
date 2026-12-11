from django.core import mail
from django.test import override_settings
from django.test import TestCase
from finance.models import Statement
from members.models import Freizeit
from members.models import Group
from members.models.excursion import GEMEINSCHAFTS_TOUR
from members.models.excursion import MUSKELKRAFT_ANREISE
from notify import triggers
from notify.models import NotificationRule
from notify.triggers import DYNAMIC_SETS

from .utils import member


def excursion(name="Hüttentour"):
    return Freizeit.objects.create(
        name=name,
        kilometers_traveled=1,
        tour_type=GEMEINSCHAFTS_TOUR,
        tour_approach=MUSKELKRAFT_ANREISE,
        difficulty=1,
    )


@override_settings(FRONTEND_BASE_URL="https://kompass.example")
class ConfigurableTriggersTestCase(TestCase):
    """``statement.submitted`` and ``excursion.created`` (N4): rules, view filter, texts."""

    @classmethod
    def setUpTestData(cls):
        cls.board = Group.objects.create(name="Vorstand")
        cls.leader = member("Lea", "lea@example.com", account=True)
        cls.creator = member("Carl", "carl@example.com", account=True)
        cls.treasurer = member(
            "Tina",
            "tina@example.com",
            account=True,
            perms=["finance.view_global_statement", "members.view_global_freizeit"],
        )
        cls.nobody = member("Nora", "nora@example.com", account=True)
        # A leader without an account sees nothing, so gets nothing.
        cls.offline = member("Olaf", "olaf@example.com")
        for m in (cls.treasurer, cls.nobody):
            m.group.add(cls.board)
        cls.excursion = excursion()
        cls.excursion.jugendleiter.add(cls.leader, cls.offline)

    def recipients(self):
        return sorted(m.to[0] for m in mail.outbox)

    def test_declared(self):
        statement = triggers.get("statement.submitted")
        self.assertEqual(statement.view, "statements.view")
        self.assertEqual(statement.dynamic, ("leaders_of_object", "creator_of_object"))
        created = triggers.get("excursion.created")
        self.assertEqual(
            (created.view, created.dynamic, created.on), ("excursions.view", (), "create")
        )
        # Freizeit declares no creator.
        self.assertFalse(DYNAMIC_SETS["creator_of_object"].offered_for(Freizeit))
        self.assertNotIn("training.created", triggers.REGISTRY)

    def test_statement_submitted(self):
        rule = NotificationRule.objects.create(
            trigger="statement.submitted", dynamic=["leaders_of_object", "creator_of_object"]
        )
        rule.to_groups.add(self.board)
        statement = Statement.objects.create(
            short_description="Hütte", excursion=self.excursion, created_by=self.creator
        )
        with self.captureOnCommitCallbacks(execute=True):
            statement.submit(submitter=self.creator)
        self.assertEqual(
            self.recipients(), ["carl@example.com", "lea@example.com", "tina@example.com"]
        )
        mail_ = next(m for m in mail.outbox if m.to == ["carl@example.com"])
        self.assertEqual(mail_.subject, "Abrechnung eingereicht: Ausfahrt Hüttentour")
        self.assertIn("Hallo Carl,", mail_.body)
        self.assertIn(
            f"https://kompass.example/kompass/finance/statements/{statement.pk}", mail_.body
        )
        self.assertNotIn("IBAN", mail_.body)

    def test_leaders_of_a_statement(self):
        """The leaders of the excursion a statement settles; none without one."""
        leaders = DYNAMIC_SETS["leaders_of_object"]
        self.assertTrue(leaders.offered_for(Statement))
        self.assertEqual(
            [(m, str(r)) for m, r in leaders.members(Statement(excursion=self.excursion))],
            [
                (self.leader, "als Jugendleiter*in der Ausfahrt Hüttentour"),
                (self.offline, "als Jugendleiter*in der Ausfahrt Hüttentour"),
            ],
        )
        self.assertEqual(leaders.members(Statement()), [])

    def test_statement_submitted_without_rule(self):
        statement = Statement.objects.create(short_description="Seil", created_by=self.creator)
        with self.captureOnCommitCallbacks(execute=True):
            statement.submit(submitter=self.creator)
        self.assertEqual(mail.outbox, [])

    def test_excursion_created(self):
        rule = NotificationRule.objects.create(trigger="excursion.created")
        rule.to_groups.add(self.board)
        with self.captureOnCommitCallbacks(execute=True):
            new = excursion("Klettersteig")
        self.assertEqual(self.recipients(), ["tina@example.com"])
        [mail_] = mail.outbox
        self.assertEqual(mail_.subject, "Neue Ausfahrt: Klettersteig")
        self.assertIn("Hallo Tina,", mail_.body)
        self.assertIn(f"https://kompass.example/kompass/excursions/{new.pk}", mail_.body)
        # A change is no create.
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            new.name = "Klettersteig 2"
            new.save()
        self.assertEqual(mail.outbox, [])
