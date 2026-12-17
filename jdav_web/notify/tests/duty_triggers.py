import datetime
from importlib import import_module

from django.apps import apps
from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from django.core import mail
from django.test import override_settings
from django.test import TestCase
from members.models import DIVERSE
from members.models import Group
from members.models import InvitationToGroup
from members.models import MemberWaitingList
from notify import delivery
from notify.models import NotificationDelivery
from notify.models import NotificationRule

from .dispatching import failing
from .utils import member

SEEDED = {
    "registration.ready": ["leaders_of_object"],
    "invitation.confirmed": ["leaders_of_object", "creator_of_object"],
    "invitation.rejected": ["leaders_of_object", "creator_of_object"],
    "invitation.left_waitinglist": ["leaders_of_object", "creator_of_object"],
}

LEADER_FOOTER = "\n\n-- \nDu erhältst diese Mail als Jugendleiter*in der Gruppe Gipfelstürmer."
CREATOR_FOOTER = "\n\n-- \nDu erhältst diese Mail als Person, die es erstellt hat."


class SeededRulesTestCase(TestCase):
    def test_seeded(self):
        rules = NotificationRule.objects.filter(trigger__in=SEEDED)
        self.assertEqual({r.trigger: r.dynamic for r in rules}, SEEDED)
        self.assertTrue(all(r.active and not r.opt_out_allowed for r in rules))

    def test_migration_back_and_forth(self):
        migration = import_module("notify.migrations.0004_seed_duty_rules")
        migration.unseed(apps, None)
        self.assertFalse(NotificationRule.objects.filter(trigger__in=SEEDED).exists())
        migration.seed(apps, None)
        migration.seed(apps, None)
        self.assertEqual(NotificationRule.objects.filter(trigger__in=SEEDED).count(), 4)

    def test_events_of_earlier_deliveries(self):
        migration = import_module("notify.migrations.0003_delivery_event")
        rule = NotificationRule.objects.get(trigger="registration.ready")
        m = member("Lea", "lea@example.com")
        for pk, event in ((1, ""), (2, "x")):
            NotificationDelivery.objects.create(
                rule=rule,
                event=event,
                member=m,
                content_type=ContentType.objects.get_for_model(m),
                object_id=pk,
            )
        migration.fill_events(apps, None)
        events = set(NotificationDelivery.objects.values_list("event", flat=True))
        self.assertEqual(len(events), 2)
        self.assertNotIn("", events)


@override_settings(FRONTEND_BASE_URL="https://kompass.example")
class DutyTriggersTestCase(TestCase):
    """The seeded rules send what the members app sent itself before (N2).

    The subjects are the German ones the members app sent.
    """

    @classmethod
    def setUpTestData(cls):
        cls.group = Group.objects.create(name="Gipfelstürmer")
        # A leader without an account, with a second address that stays out of it.
        cls.leader = member("Lea", "lea@example.com")
        cls.leader.alternative_email = "lea.alt@example.com"
        cls.leader.save()
        cls.group.leiters.add(cls.leader)
        cls.creator = member("Carl", "carl@example.com", account=True)
        cls.newbie = member("Sam", "sam@example.com")
        cls.newbie.group.add(cls.group)
        cls.waiter = MemberWaitingList.objects.create(
            prename="Wim",
            lastname="Wartend",
            birth_date=datetime.date(2010, 1, 1),
            gender=DIVERSE,
            email="wim@example.com",
        )

    def setUp(self):
        self.invitation = InvitationToGroup.objects.create(
            waiter=self.waiter, group=self.group, created_by=self.creator
        )

    def mails(self):
        return {m.to[0]: m for m in mail.outbox}

    def recipients(self):
        """The addresses mailed, once per mail."""
        return sorted(m.to[0] for m in mail.outbox)

    def test_registration_ready(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.newbie.notify_jugendleiters_about_confirmed_mail()
        [m] = mail.outbox
        self.assertEqual(m.to, ["lea@example.com"])
        self.assertEqual(
            m.subject,
            "Neue unbestätigte Registrierung für Gruppe Gipfelstürmer",
        )
        link = f"https://kompass.example/kompass/registrations/{self.newbie.pk}"
        self.assertEqual(
            m.body,
            settings.NEW_UNCONFIRMED_REGISTRATION.format(
                name="Lea", group="Gipfelstürmer", link=link
            )
            + LEADER_FOOTER,
        )

    def test_registration_ready_again(self):
        """Every call notifies, as before: none is dropped as a repetition."""
        with self.captureOnCommitCallbacks(execute=True):
            self.newbie.notify_jugendleiters_about_confirmed_mail()
        with self.captureOnCommitCallbacks(execute=True):
            self.newbie.notify_jugendleiters_about_confirmed_mail()
        self.assertEqual(len(mail.outbox), 2)

    def check(self, text, subject):
        mails = self.mails()
        values = {"waiter": str(self.waiter), "group": "Gipfelstürmer"}
        for address, name, footer in [
            ("lea@example.com", "Lea", LEADER_FOOTER),
            ("carl@example.com", "Carl", CREATOR_FOOTER),
        ]:
            with self.subTest(address):
                self.assertEqual(mails[address].subject, subject % values)
                self.assertEqual(mails[address].body, text.format(name=name, **values) + footer)

    def test_confirmed(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.assertTrue(self.invitation.confirm())
        self.assertEqual(
            set(self.mails()), {"lea@example.com", "carl@example.com", "wim@example.com"}
        )
        self.check(
            settings.GROUP_INVITATION_CONFIRMED_TEXT,
            "Teilnahme an Schnupperstunde von %(waiter)s bestätigt",
        )

    def test_rejected(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.invitation.reject()
        self.assertEqual(len(mail.outbox), 2)
        self.check(
            settings.GROUP_INVITATION_REJECTED,
            "Einladung zur Schnupperstunde von %(waiter)s abgelehnt",
        )

    def test_left_waitinglist(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.invitation.notify_left_waitinglist()
        self.assertEqual(len(mail.outbox), 2)
        self.check(
            settings.GROUP_INVITATION_LEFT_WAITINGLIST, "%(waiter)s hat die Warteliste verlassen"
        )

    def test_left_waitinglist_after_the_waiter_is_deleted(self):
        """Leaving deletes the waiter and the invitation before the mails go out (taxis #697)."""
        with self.captureOnCommitCallbacks(execute=True):
            self.invitation.notify_left_waitinglist()
            self.waiter.delete()
        self.assertEqual(self.recipients(), ["carl@example.com", "lea@example.com"])
        self.check(
            settings.GROUP_INVITATION_LEFT_WAITINGLIST, "%(waiter)s hat die Warteliste verlassen"
        )

    def test_confirmed_after_the_waiter_is_deleted(self):
        """Registering through the invitation deletes the waiter, also before the mails go out."""
        with self.captureOnCommitCallbacks(execute=True):
            self.invitation.confirm()
            self.waiter.delete()
        self.assertEqual(
            self.recipients(), ["carl@example.com", "lea@example.com", "wim@example.com"]
        )
        self.check(
            settings.GROUP_INVITATION_CONFIRMED_TEXT,
            "Teilnahme an Schnupperstunde von %(waiter)s bestätigt",
        )

    def test_rejected_after_the_waiter_is_deleted(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.invitation.reject()
            self.waiter.delete()
        self.assertEqual(self.recipients(), ["carl@example.com", "lea@example.com"])
        self.check(
            settings.GROUP_INVITATION_REJECTED,
            "Einladung zur Schnupperstunde von %(waiter)s abgelehnt",
        )

    def test_failed_send_after_the_invitation_is_deleted_goes_to_the_digest(self):
        """The digest sends what failed, with the values taken when it happened."""
        with failing(), self.captureOnCommitCallbacks(execute=True):
            self.invitation.reject()
            self.waiter.delete()
        self.assertEqual(mail.outbox, [])
        self.assertEqual(NotificationDelivery.objects.filter(sent_at=None).count(), 2)
        self.assertEqual(delivery.send_digests(), 2)
        self.assertEqual(self.recipients(), ["carl@example.com", "lea@example.com"])
        subject = "Einladung zur Schnupperstunde von %s abgelehnt" % self.waiter
        for m in mail.outbox:
            self.assertIn(subject, m.body)
        # Sent, and the values are not kept.
        self.assertFalse(NotificationDelivery.objects.filter(sent_at=None).exists())
        self.assertFalse(NotificationDelivery.objects.filter(context__isnull=False).exists())
        self.assertEqual(delivery.send_digests(), 0)

    def test_task_queued_without_captured_values(self):
        """A task queued before the values were taken still reads them from the object."""
        delivery.dispatch(
            "invitation.rejected", "members.InvitationToGroup", self.invitation.pk, "e1"
        )
        self.assertEqual(self.recipients(), ["carl@example.com", "lea@example.com"])

    def test_leader_assigned_after_the_invitation(self):
        """The leaders are those of the group when the waiter answers, not when invited."""
        later = member("Nora", "nora@example.com")
        self.group.leiters.add(later)
        with self.captureOnCommitCallbacks(execute=True):
            self.invitation.reject()
        self.assertEqual(
            set(self.mails()), {"lea@example.com", "nora@example.com", "carl@example.com"}
        )

    def test_without_inviter(self):
        self.invitation.created_by = None
        self.invitation.save()
        with self.captureOnCommitCallbacks(execute=True):
            self.invitation.reject()
        self.assertEqual(set(self.mails()), {"lea@example.com"})

    def test_after_commit_only(self):
        """Nothing is sent before the transaction commits."""
        self.invitation.reject()
        self.assertEqual(mail.outbox, [])
