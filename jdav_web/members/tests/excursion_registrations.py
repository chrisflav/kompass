"""Registration for an excursion by a personal link (#120): the invitations, the
public page behind their keys and the command that creates them for a trial."""

import datetime
from io import StringIO

from audit.testing import AuditTestMixin
from contrib.testing import make_member_user
from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError
from django.db import transaction
from django.test import TestCase
from django.utils import timezone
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
        self.assertEqual(self.answer().status_code, 200)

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

    def test_sets_the_deadline(self):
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
