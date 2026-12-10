from datetime import date
from datetime import datetime
from datetime import timedelta
from importlib import import_module

from django.apps import apps
from django.conf import settings
from django.core import mail
from django.test import override_settings
from django.test import TestCase
from django.utils import timezone
from django.utils import translation
from django_celery_beat.models import PeriodicTask
from finance.models import Statement
from finance.models import StatementReminder
from finance.reminders import excursions_to_remind
from finance.reminders import send_statement_reminders
from finance.tasks import remind_missing_statements
from members.models import Freizeit
from members.models import GEMEINSCHAFTS_TOUR
from members.models import MALE
from members.models import Member
from members.models import MUSKELKRAFT_ANREISE

TODAY = date(2026, 6, 30)


def at(day, hour=12):
    return timezone.make_aware(datetime.combine(day, datetime.min.time()).replace(hour=hour))


@override_settings(
    FINANCE_STATEMENT_REMINDER_DAYS=14,
    FINANCE_STATEMENT_REMINDER_COUNT=3,
    FRONTEND_BASE_URL="https://spa.example.org",
)
class StatementReminderTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.leader = Member.objects.create(
            prename="Lea",
            lastname="Leiterin",
            birth_date=date(1990, 1, 1),
            email=settings.TEST_MAIL,
            gender=MALE,
        )
        cls.other = Member.objects.create(
            prename="Otto",
            lastname="Leiter",
            birth_date=date(1990, 1, 1),
            email="otto@example.org",
            gender=MALE,
        )

    def excursion(self, ended_days_ago=14, leaders=True, **kwargs):
        end = at(TODAY - timedelta(days=ended_days_ago))
        excursion = Freizeit.objects.create(
            name="Hüttentour",
            date=end - timedelta(days=2),
            end=end,
            tour_type=GEMEINSCHAFTS_TOUR,
            tour_approach=MUSKELKRAFT_ANREISE,
            difficulty=1,
            **kwargs,
        )
        if leaders:
            excursion.jugendleiter.add(self.leader, self.other)
        return excursion

    def due(self, today=TODAY):
        return list(excursions_to_remind(today))

    def test_ended_without_statement(self):
        excursion = self.excursion()
        self.assertEqual(self.due(), [excursion])
        self.assertIsNone(self.due()[0].statement_pk)

    def test_not_ended_long_enough(self):
        self.excursion(ended_days_ago=13)
        self.assertEqual(self.due(), [])

    def test_ended_late_in_the_evening_counts_by_day(self):
        excursion = self.excursion()
        excursion.end = at(TODAY - timedelta(days=14), hour=23)
        excursion.save()
        self.assertEqual(self.due(), [excursion])

    def test_draft_is_reminded_about(self):
        excursion = self.excursion()
        statement = Statement.objects.create(short_description="Tour", excursion=excursion)
        due = self.due()
        self.assertEqual(due, [excursion])
        self.assertEqual(due[0].statement_pk, statement.pk)

    def test_submitted_and_confirmed_are_not(self):
        for status in (Statement.SUBMITTED, Statement.CONFIRMED):
            Statement.objects.create(
                short_description="Tour", excursion=self.excursion(), status=status
            )
        self.assertEqual(self.due(), [])

    def test_rejected_and_leaderless_are_not(self):
        self.excursion(approved=False)
        self.excursion(leaders=False)
        approved = self.excursion(approved=True)
        self.assertEqual(self.due(), [approved])

    def test_off(self):
        self.excursion()
        for days, count in ((0, 3), (14, 0), (None, 3)):
            with self.subTest(days=days, count=count):
                with override_settings(
                    FINANCE_STATEMENT_REMINDER_DAYS=days, FINANCE_STATEMENT_REMINDER_COUNT=count
                ):
                    self.assertEqual(self.due(), [])
                    self.assertEqual(send_statement_reminders(TODAY), 0)
        self.assertEqual(len(mail.outbox), 0)

    def test_end_before_begin_in_the_future_is_not_reminded_about(self):
        # the end was left at its default, the creation time, months before the trip
        excursion = self.excursion(ended_days_ago=60)
        excursion.date = at(TODAY + timedelta(days=30))
        excursion.save()
        self.assertEqual(self.due(), [])
        self.assertEqual(send_statement_reminders(TODAY), 0)
        self.assertEqual(len(mail.outbox), 0)

    def test_end_before_begin_counts_from_the_begin(self):
        excursion = self.excursion(ended_days_ago=60)
        excursion.date = at(TODAY - timedelta(days=14))
        excursion.save()
        self.assertEqual(self.due(TODAY - timedelta(days=1)), [])
        self.assertEqual(self.due(), [excursion])
        with translation.override("de"):
            self.assertEqual(send_statement_reminders(TODAY), 1)
        body = mail.outbox[0].body
        self.assertIn("Hüttentour (16.06.2026)", body)
        self.assertIn("seit dem 16.06.2026 vorbei", body)

    def test_leaders_without_address_use_up_no_reminder(self):
        excursion = self.excursion(leaders=False)
        excursion.jugendleiter.add(
            Member.objects.create(
                prename="Nora",
                lastname="Ohnemail",
                birth_date=date(1990, 1, 1),
                email="",
                gender=MALE,
            )
        )
        self.assertEqual(send_statement_reminders(TODAY), 0)
        self.assertEqual(len(mail.outbox), 0)
        self.assertFalse(StatementReminder.objects.filter(excursion=excursion).exists())

    def test_old_excursions_are_left_alone(self):
        # three intervals of 14 days: the last reminder is due 42 days after the end
        inside = self.excursion(ended_days_ago=42)
        self.excursion(ended_days_ago=43)
        self.assertEqual(self.due(), [inside])

    def test_repeats_every_interval_at_most_count_times(self):
        excursion = self.excursion()
        sent = {}
        for offset in range(0, 60):
            day = TODAY + timedelta(days=offset)
            if send_statement_reminders(day):
                sent[offset] = StatementReminder.objects.get(excursion=excursion).count
        self.assertEqual(sent, {0: 1, 14: 2, 28: 3})
        reminder = StatementReminder.objects.get(excursion=excursion)
        self.assertEqual(reminder.last_sent, TODAY + timedelta(days=28))
        self.assertEqual(str(reminder), "Hüttentour: 3")
        # one mail per leader and reminder
        self.assertEqual(len(mail.outbox), 6)

    def test_late_reminder_restarts_the_interval(self):
        excursion = self.excursion(ended_days_ago=20)
        StatementReminder.objects.create(excursion=excursion, count=1, last_sent=TODAY)
        self.assertEqual(self.due(TODAY + timedelta(days=13)), [])
        self.assertEqual(self.due(TODAY + timedelta(days=14)), [excursion])

    def test_submitting_stops_the_reminders(self):
        excursion = self.excursion()
        statement = Statement.objects.create(short_description="Tour", excursion=excursion)
        self.assertEqual(send_statement_reminders(TODAY), 1)
        statement.status = Statement.SUBMITTED
        statement.save()
        self.assertEqual(send_statement_reminders(TODAY + timedelta(days=14)), 0)

    def test_mail_without_statement(self):
        excursion = self.excursion()
        with translation.override("de"):
            self.assertEqual(send_statement_reminders(TODAY), 1)
        self.assertEqual(len(mail.outbox), 2)
        message = next(m for m in mail.outbox if m.to == [settings.TEST_MAIL])
        self.assertEqual(message.subject, "Abrechnung für Hüttentour fehlt")
        self.assertIn("Hallo Lea,", message.body)
        self.assertIn("Hüttentour (14.06.2026 - 16.06.2026)", message.body)
        self.assertIn("seit dem 16.06.2026 vorbei", message.body)
        self.assertIn("Für sie gibt es noch keine Abrechnung.", message.body)
        self.assertIn(
            f"https://spa.example.org/kompass/finance/statements/new?excursion={excursion.pk}",
            message.body,
        )
        self.assertIn(settings.SEKTION_FINANCE_MAIL, message.body)
        self.assertEqual({m.to[0] for m in mail.outbox}, {settings.TEST_MAIL, "otto@example.org"})

    def test_mail_with_draft(self):
        excursion = self.excursion()
        statement = Statement.objects.create(short_description="Tour", excursion=excursion)
        with translation.override("de"):
            send_statement_reminders(TODAY)
        body = mail.outbox[0].body
        self.assertIn("Ihre Abrechnung ist noch in Vorbereitung", body)
        self.assertIn(
            f"https://spa.example.org/kompass/finance/statements/{statement.pk}/edit", body
        )

    def test_task(self):
        self.excursion(ended_days_ago=14 + (TODAY - timezone.localdate()).days)
        self.assertEqual(remind_missing_statements.apply().get(), 1)


class ScheduleStatementRemindersMigrationTestCase(TestCase):
    """The beat entry for the reminders, created and removed by its migration."""

    def test_forwards_and_back(self):
        migration = import_module("finance.migrations.0031_schedule_statement_reminders")
        migration.remove_schedule(apps, None)
        self.assertFalse(PeriodicTask.objects.filter(name=migration.TASK_NAME).exists())
        migration.create_schedule(apps, None)
        task = PeriodicTask.objects.get(name=migration.TASK_NAME)
        self.assertEqual(task.task, "finance.tasks.remind_missing_statements")
        self.assertTrue(task.enabled)
        migration.remove_schedule(apps, None)
        self.assertFalse(PeriodicTask.objects.filter(name=migration.TASK_NAME).exists())
