import datetime
from importlib import import_module
from unittest.mock import patch

from audit.models import AuditEntry
from django.apps import apps
from django.contrib.contenttypes.models import ContentType
from django.core import mail
from django.test import override_settings
from django.test import TestCase
from django.utils import timezone
from django_celery_beat.models import PeriodicTask
from mailer.models import MailDeliveryState
from members.models import Member
from notify import delivery
from notify import tasks
from notify.models import NotificationDelivery
from notify.models import NotificationOptOut
from notify.models import NotificationRule
from notify.triggers import REGISTRY

from .utils import DUTY
from .utils import NotifyTestCase
from .utils import VIEWED


def failing():
    return patch("mailer.mailutils.mail.get_connection", side_effect=Exception("down"))


class DispatchTestCase(NotifyTestCase):
    def dispatch(self, trigger, obj=None, event=None):
        """Dispatch, and return the ``notification.sent`` entries it recorded."""
        obj = obj or self.subject
        with self.recorded() as entries:
            tasks.dispatch.apply(args=(trigger.name, "members.Member", obj.pk, event)).get()
        return [e for e in entries if e.action == "notification.sent"]

    def mails(self):
        return {m.to[0]: m for m in mail.outbox}

    def test_duty_trigger(self):
        """Reaches the object's leaders, also without an account, and no static recipient."""
        rule = self.rule(DUTY, ["leaders_of_object"], opt_out_allowed=False)
        rule.to_members.add(self.boss)
        entries = self.dispatch(DUTY)
        mails = self.mails()
        self.assertEqual(set(mails), {"lea@example.com"})
        m = mails["lea@example.com"]
        self.assertEqual(m.subject, "Neu in Gruppe {x}")
        self.assertIn(f"https://kompass.example/m/{self.subject.pk}", m.body)
        self.assertTrue(
            m.body.endswith(
                "-- \nDu erhältst diese Mail als Jugendleiter*in der Gruppe Gipfelstürmer."
            )
        )
        self.assertNotIn("List-Unsubscribe", m.extra_headers)
        self.assertEqual(entries[0].data, {"rule": rule.pk, "recipients": 1, "skipped": 0})
        self.assertEqual(entries[0].kind, AuditEntry.EVENT)
        self.assertTrue(
            NotificationDelivery.objects.get(member=self.leader, rule=rule).sent_at is not None
        )

    def test_retry_sends_nothing_twice(self):
        rule = self.rule(DUTY, ["leaders_of_object"])
        self.assertEqual(len(self.dispatch(DUTY, event="e1")), 1)
        # The retry still records its dispatch, with nobody left to mail.
        [entry] = self.dispatch(DUTY, event="e1")
        self.assertEqual(entry.data, {"rule": rule.pk, "recipients": 0, "skipped": 0})
        self.assertEqual(len(mail.outbox), 1)

    def test_next_event_notifies_again(self):
        """Another emit about the same object is news again, not a retry."""
        self.rule(DUTY, ["leaders_of_object"])
        self.dispatch(DUTY, event="e1")
        self.dispatch(DUTY, event="e2")
        self.assertEqual(len(mail.outbox), 2)

    def test_claimed_by_a_concurrent_dispatch(self):
        """A member another run of the same event already claimed is not mailed again."""
        rule = self.rule(DUTY, ["leaders_of_object"])
        NotificationDelivery.objects.create(
            rule=rule,
            event="e1",
            member=self.leader,
            content_type=ContentType.objects.get_for_model(Member),
            object_id=self.subject.pk,
        )
        [entry] = self.dispatch(DUTY, event="e1")
        self.assertEqual(entry.data["recipients"], 0)
        self.assertEqual(mail.outbox, [])

    def test_unreachable_is_done(self):
        """A recipient without an address to send to is not retried by the digest."""
        rule = self.rule(DUTY, ["leaders_of_object"])
        MailDeliveryState.objects.create(email=self.leader.email, suspended=True)
        self.dispatch(DUTY)
        self.assertEqual(mail.outbox, [])
        self.assertIsNotNone(NotificationDelivery.objects.get(rule=rule).sent_at)
        self.assertEqual(delivery.send_digests(), 0)

    def test_view_filter(self):
        """Only members whose account may view the object get a configurable notification."""
        rule = self.rule(VIEWED, ["leaders_of_object"])
        rule.to_groups.add(self.board)
        self.boss.user.is_active = False
        self.boss.user.save()
        [entry] = self.dispatch(VIEWED)
        # Everybody skipped is recorded too.
        self.assertEqual(entry.data, {"rule": rule.pk, "recipients": 0, "skipped": 3})
        self.assertEqual(mail.outbox, [])
        self.boss.user.is_active = True
        self.boss.user.save()
        entries = self.dispatch(VIEWED)
        mails = self.mails()
        self.assertEqual(set(mails), {"bea@example.com"})
        key = NotificationOptOut.objects.get(rule=rule, member=self.boss).key
        self.assertIn(
            f"https://kompass.example/benachrichtigung/abbestellen?key={key}",
            mails["bea@example.com"].body,
        )
        self.assertEqual(entries[0].data, {"rule": rule.pk, "recipients": 1, "skipped": 2})

    def test_opt_out(self):
        rule = self.rule(VIEWED)
        rule.to_members.add(self.boss)
        NotificationOptOut.objects.create(rule=rule, member=self.boss, opted_out=True)
        self.dispatch(VIEWED)
        self.assertEqual(mail.outbox, [])
        rule.opt_out_allowed = False
        rule.save()
        self.dispatch(VIEWED)
        self.assertTrue(
            mail.outbox[0].body.endswith(
                "Du erhältst diese Mail als Empfänger*in der Benachrichtigungsregel „Viewed“."
            )
        )

    def test_inactive_rule_and_deleted_object(self):
        self.rule(DUTY, ["leaders_of_object"], active=False)
        self.dispatch(DUTY)
        tasks.dispatch.apply(args=(DUTY.name, "members.Member", 0)).get()
        self.assertEqual(mail.outbox, [])

    def test_send_failure_waits_for_the_digest(self):
        self.rule(DUTY, ["leaders_of_object"])
        with failing():
            self.dispatch(DUTY)
        self.assertEqual(NotificationDelivery.objects.filter(sent_at=None).count(), 1)
        self.assertEqual(tasks.send_digests.apply().get(), 1)
        self.assertEqual(NotificationDelivery.objects.filter(sent_at=None).count(), 0)

    @override_settings(NOTIFY_MAX_PER_RULE_PER_HOUR=1)
    def test_flood_guard(self):
        """Beyond the hourly limit a rule's mails go to the digest."""
        rule = self.rule(VIEWED)
        rule.to_members.add(self.boss)
        self.dispatch(VIEWED)
        self.assertEqual(len(mail.outbox), 1)
        with self.assertLogs("notify.delivery", "WARNING"):
            self.dispatch(VIEWED, obj=self.leader)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(NotificationDelivery.objects.filter(sent_at=None).count(), 1)

    @override_settings(NOTIFY_MAX_PER_RULE_PER_HOUR=2)
    def test_flood_guard_is_sticky(self):
        """Once beyond the limit, a rule stays held back for the rest of the hour."""
        rule = self.rule(VIEWED)
        rule.to_members.add(self.boss)
        content_type = ContentType.objects.get_for_model(Member)
        for event in ("a", "b", "c"):
            NotificationDelivery.objects.create(
                rule=rule,
                event=event,
                member=self.boss,
                content_type=content_type,
                object_id=self.leader.pk,
            )
        with self.assertLogs("notify.delivery", "WARNING"):
            self.dispatch(VIEWED)
        self.assertEqual(mail.outbox, [])

    @override_settings(NOTIFY_MAX_PER_RULE_PER_HOUR=0)
    def test_duty_rules_are_not_held_back(self):
        self.rule(DUTY, ["leaders_of_object"])
        self.dispatch(DUTY)
        self.assertEqual(len(mail.outbox), 1)


class DigestTestCase(NotifyTestCase):
    def queue(self, trigger, *objs, **kwargs):
        rule = self.rule(trigger, mode=NotificationRule.DAILY, **kwargs)
        rule.to_members.add(self.boss)
        for obj in objs:
            delivery.dispatch(trigger.name, "members.Member", obj.pk)
        return rule

    def test_digest(self):
        """One mail per rule and member, with every waiting notification."""
        self.queue(VIEWED, self.subject, self.leader)
        self.assertEqual(mail.outbox, [])
        self.assertEqual(delivery.send_digests(), 1)
        m = mail.outbox[0]
        self.assertEqual(m.to, ["bea@example.com"])
        self.assertEqual(m.subject, "Benachrichtigungen: Viewed")
        self.assertIn(
            f"Mitglied Gruppe {{x}}\nhttps://kompass.example/m/{self.subject.pk}\n\n"
            f"Mitglied Gruppe {{x}}\nhttps://kompass.example/m/{self.leader.pk}",
            m.body,
        )
        self.assertEqual(delivery.send_digests(), 0)

    def test_dropped(self):
        """Deleted objects and lost rights send nothing, and are done with."""
        self.queue(VIEWED, self.subject, self.leader)
        self.leader.delete()
        self.boss.user.user_permissions.clear()
        self.assertEqual(delivery.send_digests(), 0)
        self.assertFalse(NotificationDelivery.objects.filter(sent_at=None).exists())

    def test_opted_out_since(self):
        rule = self.queue(VIEWED, self.subject)
        NotificationOptOut.objects.create(rule=rule, member=self.boss, opted_out=True)
        self.assertEqual(delivery.send_digests(), 0)

    def test_trigger_no_longer_declared(self):
        self.queue(VIEWED, self.subject)
        del REGISTRY[VIEWED.name]
        try:
            self.assertEqual(delivery.send_digests(), 0)
        finally:
            REGISTRY[VIEWED.name] = VIEWED

    def test_same_object_once(self):
        """Two events about one object are one item of the digest."""
        self.queue(VIEWED, self.subject, self.subject)
        self.assertEqual(delivery.send_digests(), 1)
        self.assertEqual(mail.outbox[0].body.count("Mitglied Gruppe"), 1)

    def test_unreachable_is_done(self):
        self.queue(VIEWED, self.subject)
        MailDeliveryState.objects.create(email=self.boss.email, suspended=True)
        self.assertEqual(delivery.send_digests(), 0)
        self.assertFalse(NotificationDelivery.objects.filter(sent_at=None).exists())

    def test_failed_digest_stays(self):
        self.queue(VIEWED, self.subject)
        with failing():
            self.assertEqual(delivery.send_digests(), 0)
        self.assertTrue(NotificationDelivery.objects.filter(sent_at=None).exists())


class PruneTestCase(NotifyTestCase):
    def test_prune(self):
        self.rule(DUTY, ["leaders_of_object"])
        delivery.dispatch(DUTY.name, "members.Member", self.subject.pk)
        NotificationDelivery.objects.update(created_at=timezone.now() - datetime.timedelta(days=91))
        self.leader.group.add(self.group)
        delivery.dispatch(DUTY.name, "members.Member", self.leader.pk)
        self.assertEqual(tasks.prune_deliveries.apply().get(), 1)
        self.assertEqual(
            list(NotificationDelivery.objects.values_list("object_id", flat=True)),
            [self.leader.pk],
        )


class ScheduleMigrationTestCase(TestCase):
    def test_forwards_and_back(self):
        migration = import_module("notify.migrations.0002_schedule_digests_and_pruning")
        names = {"notify: send daily digests", "notify: prune deliveries"}
        migration.remove_schedules(apps, None)
        self.assertFalse(PeriodicTask.objects.filter(name__in=names).exists())
        migration.create_schedules(apps, None)
        self.assertEqual(
            set(PeriodicTask.objects.filter(name__in=names).values_list("task", flat=True)),
            {"notify.tasks.send_digests", "notify.tasks.prune_deliveries"},
        )
        migration.remove_schedules(apps, None)
        self.assertFalse(PeriodicTask.objects.filter(name__in=names).exists())
