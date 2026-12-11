"""Registration for an excursion by a personal link (#120): the invitations, the
public page behind their keys and the command that creates them for a trial."""

import datetime
from io import StringIO

from audit.testing import AuditTestMixin
from contrib.testing import make_member_user
from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError
from django.db import transaction
from django.test import TestCase
from django.utils import timezone
from django.utils import translation
from members.models import DIVERSE
from members.models import ExcursionInvitation
from members.models import ExcursionRegistrationSettings
from members.models import Freizeit
from members.models import GEMEINSCHAFTS_TOUR
from members.models import Member
from members.models import NewMemberOnList
from members.models.excursion_registration import with_answer

from .api_public import json_post

PUBLIC = "/api/members/public/excursion-registration/"


def registration_member(prename, **fields):
    return Member.objects.create(
        prename=prename,
        lastname="Tester",
        email=settings.TEST_MAIL,
        gender=DIVERSE,
        birth_date=datetime.date(2008, 5, 1),
        **fields,
    )


def registration_excursion(**fields):
    begin = timezone.now() + datetime.timedelta(days=14)
    return Freizeit.objects.create(
        name="Hüttentour",
        place="Allgäu",
        description="Zwei Tage auf der Hütte.",
        date=begin,
        end=begin + datetime.timedelta(days=2),
        tour_type=GEMEINSCHAFTS_TOUR,
        kilometers_traveled=10,
        difficulty=1,
        **fields,
    )


class ExcursionRegistrationTestCase(AuditTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.excursion = registration_excursion()
        cls.leader = registration_member("Lea")
        cls.excursion.jugendleiter.add(cls.leader)
        cls.member = registration_member("Mia", street="Geheimweg 1")
        cls.registration = ExcursionRegistrationSettings.objects.create(
            excursion=cls.excursion, open=True, question="Essenswünsche?"
        )
        cls.invitation = ExcursionInvitation.objects.create(
            excursion=cls.excursion, member=cls.member, created_by=cls.leader
        )

    def url(self, invitation=None):
        return PUBLIC + (invitation or self.invitation).key

    def answer(self, attending=True, answer="", invitation=None):
        return json_post(
            self.client, self.url(invitation), {"attending": attending, "answer": answer}
        )

    def entries(self, member=None):
        return NewMemberOnList.objects.filter(
            content_type=ContentType.objects.get_for_model(Freizeit),
            object_id=self.excursion.pk,
            member=member or self.member,
        )

    def test_the_page_shows_the_excursion_and_the_prename_only(self):
        r = self.client.get(self.url())
        self.assertEqual(r.status_code, 200, r.content)
        data = r.json()
        self.assertEqual(data["prename"], "Mia")
        self.assertEqual(data["excursion"], "Hüttentour")
        self.assertEqual(data["place"], "Allgäu")
        self.assertEqual(data["description"], "Zwei Tage auf der Hütte.")
        self.assertEqual(data["leaders"], ["Lea Tester"])
        self.assertEqual(data["question"], "Essenswünsche?")
        self.assertEqual(data["status"], "pending")
        self.assertEqual(data["answer"], "")
        self.assertEqual(data["consent_text"], "")
        self.assertFalse(data["consent"])
        self.assertFalse(data["full"])
        deadline = datetime.datetime.fromisoformat(data["deadline"])
        self.assertLess(abs(deadline - self.excursion.date), datetime.timedelta(milliseconds=1))
        self.assertNotIn("Geheimweg", r.content.decode())
        self.assertNotIn("Tester", data["prename"])
        # Opening the link changes nothing.
        self.assertFalse(self.entries().exists())
        self.invitation.refresh_from_db()
        self.assertIsNone(self.invitation.responded_at)

    def test_an_unknown_or_blank_key_is_not_found(self):
        self.assertEqual(self.client.get(PUBLIC + "unknown").status_code, 404)
        self.assertEqual(self.client.get(PUBLIC + "%20").status_code, 404)
        self.assertEqual(
            json_post(self.client, PUBLIC + "unknown", {"attending": True}).status_code, 404
        )

    def test_a_cleared_key_finds_nobody(self):
        self.invitation.key = ""
        self.invitation.save()
        self.assertEqual(self.client.get(PUBLIC + "%20").status_code, 404)

    def test_the_link_works_only_while_registration_is_open(self):
        self.registration.open = False
        self.registration.save()
        self.assertEqual(self.client.get(self.url()).status_code, 422)
        self.assertEqual(self.answer().status_code, 422)
        self.assertFalse(self.entries().exists())

    def test_the_link_works_only_before_the_deadline(self):
        self.registration.deadline = timezone.now() - datetime.timedelta(minutes=1)
        self.registration.save()
        self.assertEqual(self.client.get(self.url()).status_code, 422)
        self.assertEqual(self.answer().status_code, 422)

    def test_the_deadline_is_the_begin_by_default(self):
        self.excursion.date = timezone.now() - datetime.timedelta(minutes=1)
        self.excursion.save()
        self.assertEqual(self.client.get(self.url()).status_code, 422)

    def test_the_link_stops_working_once_the_excursion_is_over(self):
        # A deadline set before the dates of the excursion moved forward.
        self.registration.deadline = timezone.now() + datetime.timedelta(days=30)
        self.registration.save()
        self.excursion.date = timezone.now() - datetime.timedelta(days=2)
        self.excursion.end = timezone.now() - datetime.timedelta(minutes=1)
        self.excursion.save()
        self.registration.refresh_from_db()
        self.assertEqual(self.registration.effective_deadline(), self.excursion.end)
        self.assertEqual(self.client.get(self.url()).status_code, 422)
        self.assertEqual(self.answer().status_code, 422)

    def test_a_deadline_after_the_end_is_refused(self):
        self.registration.deadline = self.excursion.end + datetime.timedelta(minutes=1)
        with self.assertRaises(ValidationError) as caught:
            self.registration.full_clean()
        self.assertIn("deadline", caught.exception.message_dict)
        self.registration.deadline = self.excursion.end
        self.registration.full_clean()
        self.assertEqual(self.registration.effective_deadline(), self.excursion.end)

    def test_an_excursion_without_registration_settings_is_closed(self):
        other = registration_excursion()
        invitation = ExcursionInvitation.objects.create(excursion=other, member=self.member)
        self.assertEqual(self.client.get(self.url(invitation)).status_code, 422)

    def test_registering_puts_the_member_on_the_list_with_the_answer(self):
        with self.recorded() as entries:
            r = self.answer(answer="  vegetarisch,\n ab Bahnhof  ")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["status"], "registered")
        self.assertEqual(r.json()["answer"], "vegetarisch, ab Bahnhof")
        entry = self.entries().get()
        self.assertEqual(entry.comments, "Anmeldung: vegetarisch, ab Bahnhof")
        self.invitation.refresh_from_db()
        self.assertEqual(self.invitation.status, ExcursionInvitation.REGISTERED)
        self.assertEqual(self.invitation.participant, entry)
        self.assertIsNotNone(self.invitation.responded_at)
        event = self.assertEvent(entries, "excursion.registered", self.excursion)
        self.assertEqual(event.data, {"member": self.member.pk})
        for written in entries:
            self.assertNotStored(written, "vegetarisch")

    def test_answering_again_replaces_the_answer_and_keeps_the_leaders_notes(self):
        self.answer(answer="vegan")
        entry = self.entries().get()
        entry.comments = "Fährt bei Lea mit\n" + entry.comments
        entry.save()
        with self.recorded() as entries:
            r = self.answer(answer="doch vegetarisch")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(
            self.entries().get().comments, "Fährt bei Lea mit\nAnmeldung: doch vegetarisch"
        )
        self.assertEqual([e for e in entries if e.action == "excursion.registered"], [])

    def test_an_empty_answer_drops_the_registrations_line(self):
        self.answer(answer="vegan")
        self.answer(answer="")
        self.assertEqual(self.entries().get().comments, "")

    def test_a_member_the_leader_added_already_keeps_the_entry(self):
        entry = NewMemberOnList.objects.create(
            memberlist=self.excursion, member=self.member, comments="Bringt Seil mit"
        )
        r = self.answer(answer="nichts")
        self.assertEqual(r.status_code, 200, r.content)
        entry.refresh_from_db()
        self.assertEqual(entry.comments, "Bringt Seil mit\nAnmeldung: nichts")
        self.assertEqual(self.entries().count(), 1)

    def test_withdrawing_keeps_an_entry_the_leader_added(self):
        entry = NewMemberOnList.objects.create(
            memberlist=self.excursion, member=self.member, comments="Bringt Seil mit"
        )
        self.answer(answer="nichts")
        with self.recorded() as entries:
            r = self.answer(attending=False)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["status"], "declined")
        self.assertEvent(entries, "excursion.registration_withdrawn", self.excursion)
        # The leader's entry stays, without the registration's answer.
        entry.refresh_from_db()
        self.assertEqual(entry.comments, "Bringt Seil mit")
        self.invitation.refresh_from_db()
        self.assertIsNone(self.invitation.participant)
        self.assertFalse(self.invitation.participant_created)
        # Registering again reuses it, and still does not own it.
        self.answer()
        self.invitation.refresh_from_db()
        self.assertEqual(self.invitation.participant, entry)
        self.assertFalse(self.invitation.participant_created)

    def test_declining_keeps_an_entry_the_leader_added(self):
        entry = NewMemberOnList.objects.create(memberlist=self.excursion, member=self.member)
        r = self.answer(attending=False)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(NewMemberOnList.objects.filter(pk=entry.pk).exists())

    def test_a_leader_entry_added_after_their_own_was_removed_is_kept(self):
        self.answer()
        self.entries().delete()
        entry = NewMemberOnList.objects.create(memberlist=self.excursion, member=self.member)
        self.answer()
        self.invitation.refresh_from_db()
        self.assertEqual(self.invitation.participant, entry)
        self.assertFalse(self.invitation.participant_created)
        self.answer(attending=False)
        self.assertTrue(NewMemberOnList.objects.filter(pk=entry.pk).exists())

    def test_answers_through_a_stale_instance_see_the_current_state(self):
        stale = ExcursionInvitation.objects.get(pk=self.invitation.pk)
        self.invitation.respond(True, "vegan")
        # The second answer was loaded before the first one was saved.
        with self.recorded() as entries:
            event = stale.respond(False)
        self.assertEqual(event, "excursion.registration_withdrawn")
        self.assertFalse(self.entries().exists())
        self.invitation.refresh_from_db()
        self.assertEqual(self.invitation.status, ExcursionInvitation.DECLINED)
        self.assertIsNone(self.invitation.participant)
        self.assertEvent(entries, "excursion.registration_withdrawn", self.excursion)
        # A double registration records one event and makes one entry.
        stale = ExcursionInvitation.objects.get(pk=self.invitation.pk)
        self.assertEqual(self.invitation.respond(True), "excursion.registered")
        self.assertIsNone(stale.respond(True))
        self.assertEqual(self.entries().count(), 1)

    def test_without_a_question_no_answer_is_stored(self):
        self.registration.question = ""
        self.registration.save()
        r = self.answer(answer="ungefragt")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.entries().get().comments, "")
        self.assertEqual(r.json()["answer"], "")

    def test_a_too_long_answer_is_refused(self):
        self.assertEqual(self.answer(answer="x" * 501).status_code, 422)
        self.assertFalse(self.entries().exists())

    def test_declining_records_only_the_status(self):
        with self.recorded() as entries:
            r = self.answer(attending=False, answer="keine Zeit")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["status"], "declined")
        self.assertEqual(r.json()["answer"], "")
        self.assertFalse(self.entries().exists())
        self.assertEvent(entries, "excursion.registration_declined", self.excursion)
        for written in entries:
            self.assertNotStored(written, "keine Zeit")
        # Declining again changes nothing worth recording.
        with self.recorded() as entries:
            self.answer(attending=False)
        self.assertEqual([e for e in entries if e.kind == "event"], [])

    def test_withdrawing_takes_the_member_off_the_list(self):
        self.answer(answer="vegan")
        with self.recorded() as entries:
            r = self.answer(attending=False)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(self.entries().exists())
        self.invitation.refresh_from_db()
        self.assertEqual(self.invitation.status, ExcursionInvitation.DECLINED)
        self.assertIsNone(self.invitation.participant)
        self.assertEvent(entries, "excursion.registration_withdrawn", self.excursion)
        # And registering again after changing one's mind.
        self.assertEqual(self.answer().json()["status"], "registered")
        self.assertTrue(self.entries().exists())

    def test_withdrawing_after_the_leader_removed_the_entry(self):
        self.answer()
        self.entries().delete()
        with self.recorded() as entries:
            r = self.answer(attending=False)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEvent(entries, "excursion.registration_withdrawn", self.excursion)

    def test_a_full_excursion_refuses_new_registrations(self):
        self.registration.capacity = 1
        self.registration.save()
        other = registration_member("Ole")
        NewMemberOnList.objects.create(memberlist=self.excursion, member=other)
        # The leader on the list takes no place.
        NewMemberOnList.objects.create(memberlist=self.excursion, member=self.leader)
        self.assertTrue(self.client.get(self.url()).json()["full"])
        r = self.answer()
        self.assertEqual(r.status_code, 422)
        self.assertIn("ausgebucht", r.content.decode())
        self.assertFalse(self.entries().exists())
        self.invitation.refresh_from_db()
        self.assertEqual(self.invitation.status, ExcursionInvitation.PENDING)
        # A participant already on the list may still change the answer or withdraw.
        invitation = ExcursionInvitation.objects.create(excursion=self.excursion, member=other)
        self.assertEqual(self.answer(answer="vegan", invitation=invitation).status_code, 200)
        self.assertEqual(self.answer(attending=False, invitation=invitation).status_code, 200)
        # The leader added Ole by hand, so the entry and the place stay theirs to free.
        self.assertEqual(self.answer().status_code, 422)
        NewMemberOnList.objects.filter(member=other).delete()
        self.assertEqual(self.answer().status_code, 200)

    def test_registering_needs_the_consent_when_asked_for(self):
        self.registration.consent_text = "Meine Eltern sind einverstanden."
        self.registration.save()
        data = self.client.get(self.url()).json()
        self.assertEqual(data["consent_text"], "Meine Eltern sind einverstanden.")
        self.assertFalse(data["consent"])
        r = self.answer()
        self.assertEqual(r.status_code, 422, r.content)
        self.assertFalse(self.entries().exists())
        self.invitation.refresh_from_db()
        self.assertEqual(self.invitation.status, ExcursionInvitation.PENDING)
        self.assertIsNone(self.invitation.consent_at)
        before = timezone.now()
        r = json_post(self.client, self.url(), {"attending": True, "consent": True})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["consent"])
        self.assertTrue(self.entries().exists())
        self.invitation.refresh_from_db()
        self.assertGreaterEqual(self.invitation.consent_at, before)
        # Withdrawing takes the consent back with the registration.
        r = self.answer(attending=False)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(r.json()["consent"])
        self.invitation.refresh_from_db()
        self.assertIsNone(self.invitation.consent_at)

    def test_a_tick_is_not_stored_when_no_consent_is_asked_for(self):
        r = json_post(self.client, self.url(), {"attending": True, "consent": True})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(r.json()["consent"])
        self.invitation.refresh_from_db()
        self.assertIsNone(self.invitation.consent_at)

    def test_the_answer_is_read_from_the_registrations_line(self):
        entry = NewMemberOnList.objects.create(
            memberlist=self.excursion, member=self.member, comments="nur eine Notiz"
        )
        self.invitation.participant = entry
        self.assertEqual(self.invitation.answer(), "")

    def test_with_answer(self):
        self.assertEqual(with_answer("", "a"), "Anmeldung: a")
        self.assertEqual(with_answer("x\nAnmeldung: a\ny", "b"), "x\ny\nAnmeldung: b")
        self.assertEqual(with_answer("x\nAnmeldung: a", " "), "x")

    def test_names(self):
        self.assertEqual(str(self.registration), str(self.excursion))
        self.assertEqual(str(self.invitation), "{} – {}".format(self.excursion, self.member))

    def test_a_member_is_invited_to_an_excursion_once(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            ExcursionInvitation.objects.create(excursion=self.excursion, member=self.member)

    def test_leaders_may_manage_the_registration(self):
        leader_user, leader = make_member_user("leiter")
        self.excursion.jugendleiter.add(leader)
        other_user, _ = make_member_user("fremd")
        for perm, obj in [
            ("members.change_obj_excursioninvitation", self.invitation),
            ("members.change_obj_excursionregistrationsettings", self.registration),
        ]:
            self.assertTrue(leader_user.has_perm(perm, obj))
            self.assertFalse(other_user.has_perm(perm, obj))


class InviteToExcursionCommandTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.excursion = registration_excursion()
        cls.mia = registration_member("Mia")
        cls.ole = registration_member("Ole")

    def run_command(self, *args):
        out = StringIO()
        call_command("invite_to_excursion", *map(str, args), stdout=out)
        return out.getvalue()

    def test_invites_the_members_and_prints_their_links(self):
        out = self.run_command(
            self.excursion.pk,
            self.mia.pk,
            self.ole.pk,
            "--question",
            "Abfahrtsort?",
            "--capacity",
            "12",
        )
        registration = self.excursion.registration_settings
        self.assertTrue(registration.open)
        self.assertEqual(registration.question, "Abfahrtsort?")
        self.assertEqual(registration.capacity, 12)
        for member in (self.mia, self.ole):
            invitation = ExcursionInvitation.objects.get(excursion=self.excursion, member=member)
            self.assertIn("{} (new): ".format(member.name), out)
            self.assertIn("/freizeit/anmelden?key={}".format(invitation.key), out)
        # Running it again makes no new keys and shows where each member stands.
        keys = set(ExcursionInvitation.objects.values_list("key", flat=True))
        out = self.run_command(self.excursion.pk, self.mia.pk)
        self.assertIn("Mia Tester (pending)", out)
        self.assertEqual(set(ExcursionInvitation.objects.values_list("key", flat=True)), keys)
        self.assertEqual(self.excursion.registration_settings.question, "Abfahrtsort?")

    def test_skips_the_excursions_leaders(self):
        self.excursion.jugendleiter.add(self.ole)
        out = self.run_command(self.excursion.pk, self.mia.pk, self.ole.pk)
        self.assertIn("Ole Tester (leader): skipped", out)
        self.assertIn("Mia Tester (new)", out)
        self.assertEqual(
            list(ExcursionInvitation.objects.values_list("member", flat=True)), [self.mia.pk]
        )

    def test_refuses_a_deadline_after_the_end(self):
        deadline = (self.excursion.end + datetime.timedelta(hours=1)).isoformat()
        with (
            translation.override("en"),
            self.assertRaisesMessage(CommandError, "after the end of the excursion"),
        ):
            self.run_command(self.excursion.pk, self.mia.pk, "--deadline", deadline)
        self.assertFalse(ExcursionInvitation.objects.exists())

    def test_sets_the_deadline(self):
        self.excursion.date = datetime.datetime(2030, 1, 10, tzinfo=datetime.UTC)
        self.excursion.end = datetime.datetime(2030, 1, 12, tzinfo=datetime.UTC)
        self.excursion.save()
        out = self.run_command(self.excursion.pk, self.mia.pk, "--deadline", "2030-01-02T03:04")
        deadline = self.excursion.registration_settings.deadline
        self.assertEqual(
            timezone.localtime(deadline).replace(tzinfo=None), datetime.datetime(2030, 1, 2, 3, 4)
        )
        self.assertIn("open until 2030-01-02", out)
        self.run_command(self.excursion.pk, self.mia.pk, "--deadline", "2030-01-02T03:04:00+00:00")
        self.excursion.registration_settings.refresh_from_db()
        self.assertEqual(
            self.excursion.registration_settings.deadline,
            datetime.datetime(2030, 1, 2, 3, 4, tzinfo=datetime.UTC),
        )

    def test_refuses_what_it_cannot_do(self):
        for args, message in [
            ((0, self.mia.pk), "There is no excursion 0."),
            ((self.excursion.pk, self.mia.pk, 0), "There are no members [0]."),
            ((self.excursion.pk, self.mia.pk, "--deadline", "soon"), "not a date and time"),
            ((self.excursion.pk, self.mia.pk, "--question", "x" * 201), "200"),
        ]:
            with self.subTest(args=args), self.assertRaisesMessage(CommandError, message):
                self.run_command(*args)
        self.assertFalse(ExcursionInvitation.objects.exists())


class ClearRegistrationKeysTestCase(TestCase):
    """The nightly task clears the links of the excursions that are over."""

    def test_clears_the_keys_of_excursions_that_are_over(self):
        from members.tasks import clear_excursion_registration_keys

        member = registration_member("Mia")
        coming = registration_excursion()
        over = registration_excursion()
        over.date = timezone.now() - datetime.timedelta(days=3)
        over.end = timezone.now() - datetime.timedelta(minutes=1)
        over.save()
        upcoming = ExcursionInvitation.objects.create(excursion=coming, member=member)
        past = ExcursionInvitation.objects.create(
            excursion=over, member=member, status=ExcursionInvitation.DECLINED
        )
        self.assertEqual(clear_excursion_registration_keys.apply().get(), 1)
        past.refresh_from_db()
        self.assertEqual(past.key, "")
        self.assertEqual(past.status, ExcursionInvitation.DECLINED)
        key = upcoming.key
        upcoming.refresh_from_db()
        self.assertEqual(upcoming.key, key)
        # Cleared keys are not counted again.
        self.assertEqual(clear_excursion_registration_keys.apply().get(), 0)

    def test_the_schedule_is_created_and_removed_by_its_migration(self):
        from importlib import import_module

        from django.apps import apps
        from django_celery_beat.models import PeriodicTask

        migration = import_module(
            "members.migrations.0066_schedule_excursion_registration_key_cleanup"
        )
        migration.remove_schedule(apps, None)
        self.assertFalse(PeriodicTask.objects.filter(name=migration.TASK_NAME).exists())
        migration.create_schedule(apps, None)
        task = PeriodicTask.objects.get(name=migration.TASK_NAME)
        self.assertEqual(task.task, "members.tasks.clear_excursion_registration_keys")
        self.assertTrue(task.enabled)
