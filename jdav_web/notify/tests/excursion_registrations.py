"""The leaders hear about answers to excursion invitations (#120, phase R5)."""

from importlib import import_module

from contrib.testing import make_member_user
from django.apps import apps
from django.core import mail
from django.core.exceptions import ValidationError
from django.test import override_settings
from django.test import TestCase
from members.models import ExcursionInvitation
from members.models import ExcursionRegistrationSettings
from members.tests.excursion_registrations import registration_excursion
from members.tests.excursion_registrations import registration_member
from notify import delivery
from notify.models import NotificationDelivery
from notify.models import NotificationRule
from notify.triggers import DYNAMIC_SETS
from notify.triggers import get

TRIGGER = "excursion.participant_registered"


class SeededRuleTestCase(TestCase):
    def test_seeded(self):
        rule = NotificationRule.objects.get(trigger=TRIGGER)
        self.assertEqual(rule.dynamic, ["leaders_of_object"])
        self.assertEqual(rule.mode, NotificationRule.DAILY)
        self.assertTrue(rule.active and rule.opt_out_allowed)
        self.assertFalse(get(TRIGGER).duty)

    def test_migration_back_and_forth(self):
        migration = import_module("notify.migrations.0005_seed_excursion_registrations")
        migration.unseed(apps, None)
        self.assertFalse(NotificationRule.objects.filter(trigger=TRIGGER).exists())
        migration.seed(apps, None)
        migration.seed(apps, None)
        self.assertEqual(NotificationRule.objects.filter(trigger=TRIGGER).count(), 1)


@override_settings(FRONTEND_BASE_URL="https://kompass.example")
class ParticipantRegisteredTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.excursion = registration_excursion()
        # A leader, who may view the excursion, and one without an account.
        _user, cls.leader = make_member_user("lea", email="lea@example.com")
        cls.offline = registration_member("Olaf")
        cls.excursion.jugendleiter.add(cls.leader, cls.offline)
        cls.member = registration_member("Mia")
        ExcursionRegistrationSettings.objects.create(excursion=cls.excursion, open=True)
        cls.invitation = ExcursionInvitation.objects.create(
            excursion=cls.excursion, member=cls.member
        )
        cls.rule = NotificationRule.objects.get(trigger=TRIGGER)

    def respond(self, attending):
        with self.captureOnCommitCallbacks(execute=True):
            return self.invitation.respond(attending)

    def deliveries(self):
        return NotificationDelivery.objects.filter(rule=self.rule)

    def test_leaders_of_the_excursion(self):
        reasons = DYNAMIC_SETS["leaders_of_object"].members(self.invitation)
        self.assertEqual({m for m, _reason in reasons}, {self.leader, self.offline})

    def test_register_decline_withdraw(self):
        self.respond(True)
        self.respond(False)
        self.assertEqual(self.deliveries().count(), 2)
        # Withdrawing, then registering again, and declining a new invitation.
        other = ExcursionInvitation.objects.create(
            excursion=self.excursion, member=registration_member("Max")
        )
        self.respond(True)
        with self.captureOnCommitCallbacks(execute=True):
            other.respond(False)
        deliveries = self.deliveries()
        self.assertEqual(deliveries.count(), 4)
        self.assertEqual({d.member for d in deliveries}, {self.leader})
        self.assertEqual(mail.outbox, [])
        # One item per invitation, with how it stands now.
        self.assertEqual(delivery.send_digests(), 1)
        [m] = mail.outbox
        self.assertEqual(m.to, ["lea@example.com"])
        link = f"https://kompass.example/kompass/excursions/{self.excursion.pk}"
        self.assertIn(f"Hüttentour: Mia Tester – Angemeldet\n{link}", m.body)
        self.assertIn(f"Hüttentour: Max Tester – Abgesagt\n{link}", m.body)
        self.assertEqual(m.body.count(link), 2)

    def test_nothing_changed(self):
        self.respond(True)
        self.respond(True)
        self.assertEqual(self.deliveries().count(), 1)

    def test_rolled_back(self):
        full = ExcursionRegistrationSettings.objects.get(excursion=self.excursion)
        full.capacity = 0
        full.save()
        with self.captureOnCommitCallbacks(execute=True), self.assertRaises(ValidationError):
            self.invitation.respond(True)
        self.assertFalse(self.deliveries().exists())

    def test_immediately(self):
        self.rule.mode = NotificationRule.IMMEDIATE
        self.rule.save()
        self.respond(True)
        [m] = mail.outbox
        self.assertEqual(m.subject, "Hüttentour: Mia Tester – Angemeldet")
        self.assertTrue(m.body.startswith("Hallo Lea,"))
        self.assertIn(f"https://kompass.example/kompass/excursions/{self.excursion.pk}", m.body)

    def test_view_filter(self):
        # A recipient the rule names who may not view the excursion gets nothing.
        _user, outsider = make_member_user("otto", email="otto@example.com")
        self.rule.to_members.add(outsider)
        self.respond(True)
        self.assertEqual({d.member for d in self.deliveries()}, {self.leader})
