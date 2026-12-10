"""The DAV membership number: that it is one of the section's, and the office's
confirmation of it (``members.dav``)."""

import datetime
import time
import uuid
from unittest import mock

from audit.testing import AuditTestMixin
from contrib.testing import ApiTestMixin
from contrib.testing import make_member_user
from django.conf import settings
from django.core import mail
from django.core.exceptions import ValidationError
from django.test import override_settings
from django.test import TestCase
from django.utils import timezone
from members import dav
from members.models import DIVERSE
from members.models import Member
from members.models import MemberUnconfirmedProxy

from .api import grant
from .api_public import CONTACTS
from .api_public import json_post

PUBLIC = "/api/members/public"
OFFICE = "office@jdav-town.de"
WRONG_SECTION = "Die DAV-Mitgliedsnummer muss eine Nummer der Sektion sein und mit 114/ beginnen."


def new_member(**fields):
    return Member.objects.create(
        prename="Dora",
        lastname="Dav",
        email=settings.TEST_MAIL,
        gender=DIVERSE,
        birth_date=datetime.date(2005, 4, 3),
        **fields,
    )


@override_settings(SEKTION_DAV_NUMBER_PREFIX="114/")
class DavCheckNumberTestCase(TestCase):
    def assertRefused(self, number, previous=""):
        with self.assertRaises(ValidationError) as caught:
            dav.check_number(number, previous)
        return caught.exception.message_dict["dav_badge_no"]

    def test_a_number_of_the_section_passes(self):
        dav.check_number("114/00/123456")
        dav.check_number(" 114/00/123456 ", "999/00/1")

    def test_a_number_of_another_section_is_refused(self):
        self.assertEqual(self.assertRefused("115/00/123456"), [WRONG_SECTION])

    def test_the_prefix_alone_is_refused(self):
        self.assertEqual(
            self.assertRefused("114/ "), ["Bitte gib die vollständige DAV-Mitgliedsnummer an."]
        )

    def test_the_number_a_member_already_has_passes(self):
        dav.check_number("12345", "12345")
        dav.check_number(" 12345", "12345 ")

    def test_an_empty_number_passes(self):
        dav.check_number("", "114/00/1")
        dav.check_number(None)

    @override_settings(SEKTION_DAV_NUMBER_PREFIX="")
    def test_without_a_prefix_nothing_is_checked(self):
        dav.check_number("anything")

    def test_prefilled(self):
        self.assertEqual(dav.prefilled(""), "114/")
        self.assertEqual(dav.prefilled("12345"), "12345")


@override_settings(SEKTION_DAV_NUMBER_PREFIX="114/", SEKTION_DAV_CONFIRMATION_MAIL=OFFICE)
class DavEchoTestCase(AuditTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.member = new_member(
            echo_key="davechokey",
            echo_expire=timezone.now() + datetime.timedelta(days=5),
            dav_badge_no="12345",
            dav_badge_confirmed_date=datetime.date(2020, 1, 1),
        )

    def prefill(self):
        url = "{}/echo/{}/prefill".format(PUBLIC, self.member.echo_key)
        return json_post(self.client, url, {"password": self.member.echo_password})

    def submit(self, number):
        payload = {
            "password": self.member.echo_password,
            "prename": "Dora",
            "lastname": "Dav",
            "gender": DIVERSE,
            "dav_badge_no": number,
            "emergency_contacts": CONTACTS,
        }
        return json_post(self.client, "{}/echo/{}".format(PUBLIC, self.member.echo_key), payload)

    def test_prefill_keeps_the_members_number(self):
        self.assertEqual(self.prefill().json()["member"]["dav_badge_no"], "12345")

    def test_prefill_offers_the_prefix_without_a_number(self):
        Member.objects.filter(pk=self.member.pk).update(dav_badge_no="")
        self.assertEqual(self.prefill().json()["member"]["dav_badge_no"], "114/")

    def test_a_number_of_another_section_is_refused(self):
        r = self.submit("115/00/1")
        self.assertEqual(r.status_code, 422, r.content)
        self.assertEqual(r.json()["errors"]["dav_badge_no"], [WRONG_SECTION])
        self.member.refresh_from_db()
        self.assertEqual(self.member.dav_badge_no, "12345")
        self.assertEqual([m for m in mail.outbox if m.to == [OFFICE]], [])

    def test_the_unchanged_legacy_number_is_kept_without_a_request(self):
        r = self.submit("12345")
        self.assertEqual(r.status_code, 200, r.content)
        self.member.refresh_from_db()
        self.assertEqual(self.member.dav_badge_confirmed_date, datetime.date(2020, 1, 1))
        self.assertEqual([m for m in mail.outbox if m.to == [OFFICE]], [])

    def test_a_new_number_is_sent_to_the_office(self):
        with self.recorded() as entries:
            r = self.submit("114/00/123456")
        self.assertEqual(r.status_code, 200, r.content)
        self.member.refresh_from_db()
        self.assertEqual(self.member.dav_badge_no, "114/00/123456")
        self.assertIsNone(self.member.dav_badge_confirmed_date)
        [message] = [m for m in mail.outbox if m.to == [OFFICE]]
        self.assertIn("Dora Dav", message.subject)
        self.assertIn("114/00/123456", message.body)
        self.assertIn("/dav/bestaetigen?key=", message.body)
        entry = self.assertEvent(entries, "member.dav_confirmation_requested", self.member)
        self.assertNotStored(entry, "114/00/123456")


@override_settings(SEKTION_DAV_NUMBER_PREFIX="114/", SEKTION_DAV_CONFIRMATION_MAIL=OFFICE)
class DavMemberApiTestCase(ApiTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.member = new_member(
            dav_badge_no="12345", dav_badge_confirmed_date=datetime.date(2020, 1, 1)
        )
        user, _ = make_member_user("u{}".format(uuid.uuid4().hex[:8]))
        cls.editor = grant(user, "change_global_member")

    def patch(self, payload, member=None):
        return self.client.patch(
            "/api/members/{}".format((member or self.member).pk),
            payload,
            content_type="application/json",
            **self.auth(self.editor),
        )

    def test_a_number_of_another_section_is_refused(self):
        r = self.patch({"dav_badge_no": "115/00/1"})
        self.assertEqual(r.status_code, 422, r.content)
        self.assertEqual(r.json()["errors"]["dav_badge_no"], [WRONG_SECTION])
        self.member.refresh_from_db()
        self.assertEqual(self.member.dav_badge_no, "12345")

    def test_other_fields_save_beside_a_legacy_number(self):
        r = self.patch({"town": "Ludwigsburg", "dav_badge_no": "12345"})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["dav_badge_confirmed_date"], "2020-01-01")
        r = self.patch({"street": "Weg 1"})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(mail.outbox, [])

    def test_a_new_number_is_unconfirmed_and_sent_to_the_office(self):
        r = self.patch({"dav_badge_no": "114/00/123456"})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIsNone(r.json()["dav_badge_confirmed_date"])
        self.assertEqual([m.to for m in mail.outbox], [[OFFICE]])

    def test_clearing_the_number_asks_nobody(self):
        r = self.patch({"dav_badge_no": ""})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIsNone(r.json()["dav_badge_confirmed_date"])
        self.assertEqual(mail.outbox, [])

    @override_settings(SEKTION_DAV_CONFIRMATION_MAIL="")
    def test_without_an_office_no_mail_is_sent(self):
        r = self.patch({"dav_badge_no": "114/00/123456"})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(mail.outbox, [])

    def test_the_confirmation_is_read_only(self):
        r = self.patch({"dav_badge_confirmed_date": None})
        self.assertEqual(r.status_code, 200, r.content)
        self.member.refresh_from_db()
        self.assertEqual(self.member.dav_badge_confirmed_date, datetime.date(2020, 1, 1))

    def test_public_site_names_the_prefix(self):
        r = self.client.get("/api/startpage/public/site")
        self.assertEqual(r.json()["dav_number_prefix"], "114/")


@override_settings(SEKTION_DAV_CONFIRMATION_MAIL=OFFICE)
class DavConfirmationTestCase(AuditTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.member = new_member(dav_badge_no="114/00/123456")

    def key(self, member=None):
        member = member or self.member
        dav.request_confirmation(member)
        body = mail.outbox[-1].body
        return body.split("/dav/bestaetigen?key=", 1)[1].split()[0]

    def url(self, key):
        return "{}/dav-confirmation/{}".format(PUBLIC, key)

    def test_the_office_sees_whom_it_confirms(self):
        r = self.client.get(self.url(self.key()))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(
            r.json(),
            {"name": "Dora Dav", "dav_badge_no": "114/00/123456", "already_confirmed": False},
        )
        self.member.refresh_from_db()
        self.assertIsNone(self.member.dav_badge_confirmed_date)

    def test_confirming_sets_the_date_once(self):
        key = self.key()
        with self.recorded() as entries:
            r = self.client.post(self.url(key))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(r.json()["already_confirmed"])
        self.member.refresh_from_db()
        self.assertEqual(self.member.dav_badge_confirmed_date, timezone.localdate())
        entry = self.assertEvent(entries, "member.dav_membership_confirmed", self.member)
        self.assertNotStored(entry, "114/00/123456")
        self.assertTrue(self.client.post(self.url(key)).json()["already_confirmed"])
        self.assertTrue(self.client.get(self.url(key)).json()["already_confirmed"])

    def test_an_unconfirmed_registration_can_be_confirmed(self):
        registration = new_member(dav_badge_no="114/00/7", confirmed=False)
        r = self.client.post(self.url(self.key(registration)))
        self.assertEqual(r.status_code, 200, r.content)
        registration = MemberUnconfirmedProxy.objects.get(pk=registration.pk)
        self.assertIsNotNone(registration.dav_badge_confirmed_date)

    def test_a_forged_key_is_unknown(self):
        self.assertEqual(self.client.get(self.url("forged")).status_code, 404)
        self.assertEqual(self.client.post(self.url("forged")).status_code, 404)

    def test_an_expired_key_is_refused(self):
        key = self.key()
        later = time.time() + 31 * 24 * 3600
        with mock.patch("django.core.signing.time.time", return_value=later):
            r = self.client.post(self.url(key))
        self.assertEqual(r.status_code, 422, r.content)
        self.member.refresh_from_db()
        self.assertIsNone(self.member.dav_badge_confirmed_date)

    def test_a_key_for_a_changed_number_is_refused(self):
        key = self.key()
        Member.objects.filter(pk=self.member.pk).update(dav_badge_no="114/00/999")
        self.assertEqual(self.client.post(self.url(key)).status_code, 422)

    def test_a_key_for_a_deleted_member_is_refused(self):
        key = self.key()
        Member.objects.filter(pk=self.member.pk).delete()
        self.assertEqual(self.client.get(self.url(key)).status_code, 422)
