"""The DAV membership number: that it is one of the section's, and the office's
confirmation of it (``members.dav``)."""

import datetime
import uuid
from unittest import mock

from audit.testing import AuditTestMixin
from contrib.testing import ApiTestMixin
from contrib.testing import make_member_user
from django.conf import settings
from django.contrib.auth.models import User
from django.core import mail
from django.core.exceptions import ValidationError
from django.db import transaction
from django.test import override_settings
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from members import dav
from members.admin import DavNumberAdminForm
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
class DavCleanNumberTestCase(TestCase):
    def assertRefused(self, number, previous=""):
        with self.assertRaises(ValidationError) as caught:
            dav.clean_number(number, previous)
        return caught.exception.message_dict["dav_badge_no"]

    def test_a_number_of_the_section_passes(self):
        self.assertEqual(dav.clean_number("114/00/123456"), "114/00/123456")
        self.assertEqual(dav.clean_number(" 114/00/123456 ", "999/00/1"), "114/00/123456")

    def test_a_new_number_is_normalised(self):
        self.assertEqual(dav.clean_number(" 114 / 00 /123456\t"), "114/00/123456")

    def test_a_number_of_another_section_is_refused(self):
        self.assertEqual(self.assertRefused("115/00/123456"), [WRONG_SECTION])

    def test_the_prefix_alone_is_refused(self):
        self.assertEqual(
            self.assertRefused("114 / "), ["Bitte gib die vollständige DAV-Mitgliedsnummer an."]
        )

    def test_the_number_a_member_already_has_is_kept_as_it_is(self):
        self.assertEqual(dav.clean_number("12345", "12345"), "12345")
        self.assertEqual(dav.clean_number(" 12345", "12345 "), "12345 ")
        self.assertEqual(dav.clean_number("12 / 345", "12/345"), "12/345")
        self.assertEqual(dav.clean_number("12/345", "12 / 345"), "12 / 345")

    def test_an_empty_number_passes(self):
        self.assertEqual(dav.clean_number("", "114/00/1"), "")
        self.assertEqual(dav.clean_number(None), "")

    @override_settings(SEKTION_DAV_NUMBER_PREFIX="")
    def test_without_a_prefix_nothing_is_checked(self):
        self.assertEqual(dav.clean_number(" any / thing "), "any/thing")

    def test_needs_confirmation(self):
        self.assertTrue(dav.needs_confirmation("114/1", "114/2"))
        self.assertFalse(dav.needs_confirmation("114/1", "114/1"))
        self.assertFalse(dav.needs_confirmation("", "114/1"))

    def test_prefilled(self):
        self.assertEqual(dav.prefilled(""), "114/")
        self.assertEqual(dav.prefilled("12345"), "12345")


class DavMemberSaveTestCase(TestCase):
    """``Member.save`` drops the confirmation and its link whenever the number changes."""

    def setUp(self):
        self.member = new_member(
            dav_badge_no="114/00/1",
            dav_badge_confirmed_date=datetime.date(2020, 1, 1),
            dav_confirmation_key="k" * 32,
            dav_confirmation_key_expire=timezone.now() + datetime.timedelta(days=1),
        )

    def assertConfirmed(self, confirmed):
        member = Member.all_objects.get(pk=self.member.pk)
        if confirmed:
            self.assertEqual(member.dav_badge_confirmed_date, datetime.date(2020, 1, 1))
            self.assertEqual(member.dav_confirmation_key, "k" * 32)
        else:
            self.assertIsNone(member.dav_badge_confirmed_date)
            self.assertEqual(member.dav_confirmation_key, "")
            self.assertIsNone(member.dav_confirmation_key_expire)

    def test_a_save_without_a_change_keeps_the_confirmation(self):
        self.member.town = "Ludwigsburg"
        self.member.save()
        self.assertConfirmed(True)

    def test_a_changed_number_is_unconfirmed(self):
        self.member.dav_badge_no = "114/00/2"
        self.member.save()
        self.assertConfirmed(False)

    def test_a_changed_number_saved_by_field_is_unconfirmed(self):
        self.member.dav_badge_no = "114/00/2"
        self.member.save(update_fields=["dav_badge_no"])
        self.assertConfirmed(False)

    def test_a_save_of_other_fields_ignores_a_stale_number(self):
        self.member.dav_badge_no = "114/00/2"
        self.member.town = "Ludwigsburg"
        self.member.save(update_fields=["town"])
        self.assertConfirmed(True)

    def test_a_new_member_is_saved(self):
        member = Member(
            pk=987654,
            prename="Neu",
            lastname="Dav",
            email=settings.TEST_MAIL,
            gender=DIVERSE,
            birth_date=datetime.date(2005, 4, 3),
            dav_badge_no="114/00/3",
            dav_badge_confirmed_date=datetime.date(2020, 1, 1),
        )
        member.save()
        self.assertEqual(
            Member.all_objects.get(pk=987654).dav_badge_confirmed_date, datetime.date(2020, 1, 1)
        )


@override_settings(SEKTION_DAV_NUMBER_PREFIX="114/")
class DavAdminTestCase(TestCase):
    """The old administration checks the number and shows the confirmation read-only."""

    class Form(DavNumberAdminForm):
        class Meta(DavNumberAdminForm.Meta):
            fields = ["dav_badge_no"]

    @classmethod
    def setUpTestData(cls):
        cls.member = new_member(
            dav_badge_no="12345", dav_badge_confirmed_date=datetime.date(2020, 1, 1)
        )
        cls.superuser = User.objects.create_superuser("davadmin", "davadmin@example.org", "pw")

    def form(self, number):
        return self.Form(data={"dav_badge_no": number}, instance=self.member)

    def test_a_number_of_another_section_is_refused(self):
        form = self.form("115/00/1")
        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors["dav_badge_no"], [WRONG_SECTION])

    def test_a_legacy_number_passes_unchanged(self):
        form = self.form("12345")
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        self.member.refresh_from_db()
        self.assertEqual(self.member.dav_badge_confirmed_date, datetime.date(2020, 1, 1))

    def test_a_changed_number_is_normalised_and_unconfirmed(self):
        form = self.form(" 114 / 00/7 ")
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        self.member.refresh_from_db()
        self.assertEqual(self.member.dav_badge_no, "114/00/7")
        self.assertIsNone(self.member.dav_badge_confirmed_date)

    def test_a_form_without_the_number_is_not_checked(self):
        class Form(DavNumberAdminForm):
            class Meta(DavNumberAdminForm.Meta):
                fields = ["town"]

        self.assertTrue(Form(data={"town": "Ludwigsburg"}, instance=self.member).is_valid())

    def test_the_change_pages_show_the_confirmation(self):
        self.assertTrue(self.client.login(username="davadmin", password="pw"))
        for name in ("members_member_change", "members_memberunconfirmedproxy_change"):
            if name == "members_memberunconfirmedproxy_change":
                Member.all_objects.filter(pk=self.member.pk).update(confirmed=False)
            r = self.client.get(reverse("admin:" + name, args=(self.member.pk,)))
            self.assertEqual(r.status_code, 200, name)
            self.assertContains(r, "field-dav_badge_confirmed_date")
            self.assertNotIn("dav_badge_confirmed_date", r.context["adminform"].form.fields)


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

    def submit(self, number, commit=True):
        payload = {
            "password": self.member.echo_password,
            "prename": "Dora",
            "lastname": "Dav",
            "gender": DIVERSE,
            "dav_badge_no": number,
            "emergency_contacts": CONTACTS,
        }
        url = "{}/echo/{}".format(PUBLIC, self.member.echo_key)
        if not commit:
            return json_post(self.client, url, payload)
        with self.captureOnCommitCallbacks(execute=True):
            return json_post(self.client, url, payload)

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
            r = self.submit("114/00/123456", commit=False)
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
        with self.captureOnCommitCallbacks(execute=True):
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
        r = self.patch({"dav_badge_no": " 114 / 00/123456 "})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIsNone(r.json()["dav_badge_confirmed_date"])
        self.assertEqual(r.json()["dav_badge_no"], "114/00/123456")
        self.assertEqual([m.to for m in mail.outbox], [[OFFICE]])

    def test_a_legacy_number_entered_with_other_blanks_is_kept(self):
        Member.all_objects.filter(pk=self.member.pk).update(dav_badge_no="12 / 345")
        r = self.patch({"dav_badge_no": "12/345"})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["dav_badge_no"], "12 / 345")
        self.assertEqual(r.json()["dav_badge_confirmed_date"], "2020-01-01")
        self.assertEqual(mail.outbox, [])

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
        with self.captureOnCommitCallbacks(execute=True):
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

    def test_the_link_names_neither_the_member_nor_the_number(self):
        key = self.key()
        self.member.refresh_from_db()
        self.assertEqual(key, self.member.dav_confirmation_key)
        self.assertRegex(key, "^[0-9a-f]{32}$")
        self.assertNotIn("123456", key)

    def test_a_blank_key_is_unknown(self):
        self.assertEqual(self.client.get(self.url(" ")).status_code, 404)

    def expired(self, key, days):
        later = timezone.now() + datetime.timedelta(days=days)
        with mock.patch("members.dav.timezone.now", return_value=later):
            return self.client.post(self.url(key))

    def test_an_expired_key_is_refused(self):
        key = self.key()
        self.assertEqual(self.expired(key, 29).status_code, 200)
        Member.all_objects.filter(pk=self.member.pk).update(dav_badge_confirmed_date=None)
        r = self.expired(key, 31)
        self.assertEqual(r.status_code, 422, r.content)
        self.member.refresh_from_db()
        self.assertIsNone(self.member.dav_badge_confirmed_date)

    @override_settings(SEKTION_DAV_CONFIRMATION_DAYS=3)
    def test_the_validity_is_configurable(self):
        key = self.key()
        self.assertEqual(self.expired(key, 4).status_code, 422)

    def test_a_key_for_a_changed_number_is_unknown(self):
        key = self.key()
        self.member.refresh_from_db()
        self.member.dav_badge_no = "114/00/999"
        self.member.save()
        self.assertEqual(self.client.get(self.url(key)).status_code, 404)
        self.assertEqual(self.client.post(self.url(key)).status_code, 404)
        self.member.refresh_from_db()
        self.assertIsNone(self.member.dav_badge_confirmed_date)

    def test_a_key_for_a_deleted_member_is_unknown(self):
        key = self.key()
        Member.objects.filter(pk=self.member.pk).delete()
        self.assertEqual(self.client.get(self.url(key)).status_code, 404)

    def test_a_rolled_back_request_mails_nobody(self):
        with self.captureOnCommitCallbacks(execute=True):
            with self.assertRaises(RuntimeError):
                with transaction.atomic():
                    dav.request_confirmation(self.member)
                    raise RuntimeError("rolled back")
        self.assertEqual(mail.outbox, [])
        self.member.refresh_from_db()
        self.assertEqual(self.member.dav_confirmation_key, "")

    def test_the_mail_waits_for_the_commit(self):
        with self.captureOnCommitCallbacks(execute=True):
            dav.request_confirmation(self.member)
            self.assertEqual(mail.outbox, [])
        self.assertEqual([m.to for m in mail.outbox], [[OFFICE]])
