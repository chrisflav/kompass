"""The DAV membership number: that it is one of the section's, and the office's
confirmation of it (``members.dav``)."""

import datetime
import uuid
from unittest import mock

from audit.models import AuditEntry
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
WRONG_FORM = "Die DAV-Mitgliedsnummer muss die Form 123/45/678901 haben."


def new_member(**fields):
    fields = {"prename": "Dora", "lastname": "Dav", **fields}
    return Member.objects.create(
        email=settings.TEST_MAIL,
        gender=DIVERSE,
        birth_date=datetime.date(2005, 4, 3),
        **fields,
    )


@override_settings(SEKTION_DAV_NUMBER_PREFIX="114/")
class DavCleanNumberTestCase(TestCase):
    def assertRefused(self, number, previous="", other_section=False):
        with self.assertRaises(ValidationError) as caught:
            dav.clean_number(number, previous, other_section)
        return caught.exception.message_dict["dav_badge_no"]

    def test_a_number_of_the_section_passes(self):
        self.assertEqual(dav.clean_number("114/00/123456"), "114/00/123456")
        self.assertEqual(dav.clean_number(" 114/00/123456 ", "999/00/000001"), "114/00/123456")

    def test_a_new_number_is_normalised(self):
        self.assertEqual(dav.clean_number(" 114 / 00 /123456\t"), "114/00/123456")

    def test_a_number_of_another_section_is_refused(self):
        self.assertEqual(self.assertRefused("115/00/123456"), [WRONG_SECTION])

    def test_an_incomplete_number_is_refused(self):
        for number in ("114 / ", "114/00/1", "114/0/123456", "114/00/1234567", "114/00/12345a"):
            self.assertEqual(self.assertRefused(number), [WRONG_FORM], number)

    def test_a_guest_from_another_section_passes_the_prefix_but_not_the_form(self):
        self.assertEqual(dav.clean_number("115/00/123456", "", True), "115/00/123456")
        self.assertEqual(self.assertRefused("115/00/1", other_section=True), [WRONG_FORM])

    def test_the_number_a_member_already_has_is_kept_as_it_is(self):
        self.assertEqual(dav.clean_number("12345", "12345"), "12345")
        self.assertEqual(dav.clean_number(" 12345", "12345 "), "12345 ")
        self.assertEqual(dav.clean_number("12 / 345", "12/345"), "12/345")
        self.assertEqual(dav.clean_number("12/345", "12 / 345"), "12 / 345")

    def test_an_empty_number_passes(self):
        self.assertEqual(dav.clean_number("", "114/00/1"), "")
        self.assertEqual(dav.clean_number(None), "")

    @override_settings(SEKTION_DAV_NUMBER_PREFIX="")
    def test_without_a_prefix_only_the_form_is_checked(self):
        self.assertEqual(dav.clean_number(" 999 / 00/123456 "), "999/00/123456")
        self.assertEqual(self.assertRefused("any/thing"), [WRONG_FORM])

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
            dav_confirmation_requested=timezone.now(),
        )

    def assertConfirmed(self, confirmed):
        member = Member.all_objects.get(pk=self.member.pk)
        if confirmed:
            self.assertEqual(member.dav_badge_confirmed_date, datetime.date(2020, 1, 1))
            self.assertEqual(member.dav_confirmation_key, "k" * 32)
            self.assertIsNotNone(member.dav_confirmation_requested)
        else:
            self.assertIsNone(member.dav_badge_confirmed_date)
            self.assertEqual(member.dav_confirmation_key, "")
            self.assertIsNone(member.dav_confirmation_key_expire)
            self.assertIsNone(member.dav_confirmation_requested)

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
        form = self.form(" 114 / 00/000007 ")
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        self.member.refresh_from_db()
        self.assertEqual(self.member.dav_badge_no, "114/00/000007")
        self.assertIsNone(self.member.dav_badge_confirmed_date)

    def test_a_guest_from_another_section_is_checked_for_the_form_only(self):
        class Form(DavNumberAdminForm):
            class Meta(DavNumberAdminForm.Meta):
                fields = ["dav_badge_no", "dav_other_section"]

        data = {"dav_badge_no": "115/00/000007", "dav_other_section": "on"}
        self.assertTrue(Form(data=data, instance=self.member).is_valid())
        data["dav_badge_no"] = "115/00/7"
        form = Form(data=data, instance=self.member)
        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors["dav_badge_no"], [WRONG_FORM])

    def test_the_guest_flag_needs_the_organisational_permission(self):
        from members.admin import MemberAdmin

        self.assertEqual(
            MemberAdmin.field_change_permissions["dav_other_section"],
            "members.may_change_organizationals",
        )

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
        r = self.submit("115/00/123456")
        self.assertEqual(r.status_code, 422, r.content)
        self.assertEqual(r.json()["errors"]["dav_badge_no"], [WRONG_SECTION])
        self.member.refresh_from_db()
        self.assertEqual(self.member.dav_badge_no, "12345")

    def test_a_guest_from_another_section_enters_their_number(self):
        Member.all_objects.filter(pk=self.member.pk).update(dav_other_section=True)
        r = self.submit("115/00/123456")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["name"], "Dora")
        self.assertFalse(dav.pending().filter(pk=self.member.pk).exists())

    def test_the_unchanged_legacy_number_is_kept_without_a_request(self):
        r = self.submit("12345")
        self.assertEqual(r.status_code, 200, r.content)
        self.member.refresh_from_db()
        self.assertEqual(self.member.dav_badge_confirmed_date, datetime.date(2020, 1, 1))
        self.assertEqual([m for m in mail.outbox if m.to == [OFFICE]], [])

    def test_a_new_number_waits_for_the_digest(self):
        r = self.submit("114/00/123456", commit=False)
        self.assertEqual(r.status_code, 200, r.content)
        self.member.refresh_from_db()
        self.assertEqual(self.member.dav_badge_no, "114/00/123456")
        self.assertIsNone(self.member.dav_badge_confirmed_date)
        self.assertEqual([m for m in mail.outbox if m.to == [OFFICE]], [])
        self.assertEqual(list(dav.pending()), [self.member])


@override_settings(SEKTION_DAV_NUMBER_PREFIX="114/")
class DavEchoViewTestCase(TestCase):
    """The old echo page checks the number like the frontend's."""

    def test_the_form_checks_a_new_number(self):
        from members.views import MemberForm

        member = new_member(dav_badge_no="12345")
        data = {"prename": "Dora", "lastname": "Dav", "gender": DIVERSE, "dav_badge_no": "12345"}
        self.assertTrue(MemberForm(data=data, instance=member).is_valid())
        data["dav_badge_no"] = "115/00/123456"
        form = MemberForm(data=data, instance=member)
        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors["dav_badge_no"], [WRONG_SECTION])
        member.dav_other_section = True
        self.assertTrue(MemberForm(data=data, instance=member).is_valid())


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
        r = self.patch({"dav_badge_no": "115/00/123456"})
        self.assertEqual(r.status_code, 422, r.content)
        self.assertEqual(r.json()["errors"]["dav_badge_no"], [WRONG_SECTION])
        self.member.refresh_from_db()
        self.assertEqual(self.member.dav_badge_no, "12345")

    def test_the_guest_flag_needs_the_organisational_permission(self):
        r = self.patch({"dav_other_section": True, "dav_badge_no": "115/00/123456"})
        self.assertEqual(r.status_code, 403, r.content)
        self.editor = grant(self.editor, "may_change_organizationals")
        r = self.patch({"dav_other_section": True, "dav_badge_no": "115/00/123456"})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["dav_other_section"])
        self.assertEqual(r.json()["dav_badge_no"], "115/00/123456")
        r = self.patch({"dav_badge_no": "115/00/1"})
        self.assertEqual(r.json()["errors"]["dav_badge_no"], [WRONG_FORM])
        self.assertFalse(dav.pending().filter(pk=self.member.pk).exists())

    def test_other_fields_save_beside_a_legacy_number(self):
        r = self.patch({"town": "Ludwigsburg", "dav_badge_no": "12345"})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["dav_badge_confirmed_date"], "2020-01-01")
        r = self.patch({"street": "Weg 1"})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(mail.outbox, [])

    def test_a_new_number_is_unconfirmed_and_waits_for_the_digest(self):
        r = self.patch({"dav_badge_no": " 114 / 00/123456 "})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIsNone(r.json()["dav_badge_confirmed_date"])
        self.assertEqual(r.json()["dav_badge_no"], "114/00/123456")
        self.assertEqual(mail.outbox, [])
        self.assertEqual(list(dav.pending()), [self.member])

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
        self.assertFalse(dav.pending().exists())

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
            dav.send_digest()
        body = mail.outbox[-1].body
        return body.split(member.dav_badge_no, 1)[1].split("/dav/bestaetigen?key=", 1)[1].split()[0]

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
        registration = new_member(dav_badge_no="114/00/000007", confirmed=False)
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
        self.member.dav_badge_no = "114/00/000999"
        self.member.save()
        self.assertEqual(self.client.get(self.url(key)).status_code, 404)
        self.assertEqual(self.client.post(self.url(key)).status_code, 404)
        self.member.refresh_from_db()
        self.assertIsNone(self.member.dav_badge_confirmed_date)

    def test_a_key_for_a_deleted_member_is_unknown(self):
        key = self.key()
        Member.objects.filter(pk=self.member.pk).delete()
        self.assertEqual(self.client.get(self.url(key)).status_code, 404)

    def test_a_rolled_back_digest_mails_nobody_and_notes_nothing(self):
        with self.captureOnCommitCallbacks(execute=True):
            with self.assertRaises(RuntimeError):
                with transaction.atomic():
                    self.assertEqual(dav.send_digest(), 1)
                    raise RuntimeError("rolled back")
        self.assertEqual(mail.outbox, [])
        self.member.refresh_from_db()
        self.assertEqual(self.member.dav_confirmation_key, "")
        self.assertIsNone(self.member.dav_confirmation_requested)

    def test_the_mail_waits_for_the_commit(self):
        with self.captureOnCommitCallbacks(execute=True):
            dav.send_digest()
            self.assertEqual(mail.outbox, [])
        self.assertEqual([m.to for m in mail.outbox], [[OFFICE]])


@override_settings(SEKTION_DAV_CONFIRMATION_MAIL=OFFICE)
class DavDigestTestCase(AuditTestMixin, TestCase):
    """The office gets one mail a day with every number to confirm, each listed once."""

    def digest(self):
        with self.captureOnCommitCallbacks(execute=True):
            return dav.send_digest()

    def test_one_mail_lists_every_pending_number_with_its_own_link(self):
        first = new_member(dav_badge_no="114/00/000001", lastname="Adler")
        second = new_member(dav_badge_no="114/00/000002", lastname="Berg")
        new_member(dav_badge_no="", lastname="Cee")
        new_member(
            dav_badge_no="114/00/000003",
            lastname="Dach",
            dav_badge_confirmed_date=datetime.date(2020, 1, 1),
        )
        new_member(dav_badge_no="115/00/000004", lastname="Eis", dav_other_section=True)
        with self.recorded() as entries:
            self.assertEqual(dav.send_digest(), 2)
        [message] = mail.outbox
        self.assertEqual(message.to, [OFFICE])
        self.assertEqual(message.subject, "Bitte bestätigt 2 DAV-Mitgliedschaften")
        self.assertIn("(2)", message.body)
        for member in (first, second):
            member.refresh_from_db()
            self.assertIn("{}, {}\n".format(member.name, member.dav_badge_no), message.body)
            self.assertIn("/dav/bestaetigen?key=" + member.dav_confirmation_key, message.body)
            self.assertIsNotNone(member.dav_confirmation_requested)
            entry = self.assertEvent(entries, "member.dav_confirmation_requested", member)
            self.assertNotStored(entry, member.dav_badge_no)
        self.assertLess(message.body.index("Adler"), message.body.index("Berg"))

    def test_nobody_is_listed_twice_unless_the_number_changes(self):
        member = new_member(dav_badge_no="114/00/000001")
        self.assertEqual(self.digest(), 1)
        self.assertEqual(self.digest(), 0)
        self.assertEqual(len(mail.outbox), 1)
        member.refresh_from_db()
        member.dav_badge_no = "114/00/000002"
        member.save()
        self.assertEqual(self.digest(), 1)
        self.assertIn("Bitte bestätigt 1 DAV-Mitgliedschaft", mail.outbox[-1].subject)

    @override_settings(SEKTION_DAV_CONFIRMATION_MAIL="")
    def test_without_an_office_nothing_is_sent_or_noted(self):
        member = new_member(dav_badge_no="114/00/000001")
        self.assertEqual(self.digest(), 0)
        self.assertEqual(mail.outbox, [])
        member.refresh_from_db()
        self.assertIsNone(member.dav_confirmation_requested)

    def test_the_task_sends_the_digest(self):
        from members.tasks import send_dav_confirmation_digest

        new_member(dav_badge_no="114/00/000001")
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(send_dav_confirmation_digest.apply().get(), 1)
        self.assertEqual(len(mail.outbox), 1)

    def test_the_schedule_is_created_and_removed_by_its_migration(self):
        from importlib import import_module

        from django.apps import apps
        from django_celery_beat.models import PeriodicTask

        migration = import_module("members.migrations.0063_schedule_dav_confirmation_digest")
        migration.remove_schedule(apps, None)
        self.assertFalse(PeriodicTask.objects.filter(name=migration.TASK_NAME).exists())
        migration.create_schedule(apps, None)
        task = PeriodicTask.objects.get(name=migration.TASK_NAME)
        self.assertEqual(task.task, "members.tasks.send_dav_confirmation_digest")
        self.assertTrue(task.enabled)

    def test_the_numbers_known_before_are_not_listed(self):
        from importlib import import_module

        from django.apps import apps

        migration = import_module("members.migrations.0062_dav_other_section_and_digest")
        known = new_member(dav_badge_no="12345")
        new_member(dav_badge_no="", lastname="Leer")
        migration.mark_known_numbers(apps, None)
        known.refresh_from_db()
        self.assertIsNotNone(known.dav_confirmation_requested)
        self.assertFalse(dav.pending().exists())


class DavConfirmationActionTestCase(ApiTestMixin, AuditTestMixin, TestCase):
    """The holders of ``confirm_dav_membership`` confirm the number on the member's page, or
    take it back; never their own (the four-eyes rule), unless they are a superuser."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.member = new_member(dav_badge_no="114/00/123456")
        user, cls.own = make_member_user("u{}".format(uuid.uuid4().hex[:8]))
        cls.own.dav_badge_no = "114/00/654321"
        cls.own.save()
        cls.editor = grant(user, "view_global_member", "confirm_dav_membership")
        cls.viewer, _ = make_member_user("u{}".format(uuid.uuid4().hex[:8]))
        user, _ = make_member_user("u{}".format(uuid.uuid4().hex[:8]))
        cls.changer = grant(user, "view_global_member", "change_global_member")

    def call(self, method, user=None, member=None):
        url = "/api/members/{}/dav-confirmation".format((member or self.member).pk)
        return getattr(self.client, method)(url, **self.auth(user or self.editor))

    def test_confirming_sets_the_date_once(self):
        with self.recorded() as entries:
            r = self.call("post")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["dav_badge_confirmed_date"], timezone.localdate().isoformat())
        entry = self.assertEvent(entries, "member.dav_membership_confirmed", self.member)
        self.assertNotStored(entry, "114/00/123456")
        later = timezone.now() + datetime.timedelta(days=3)
        with mock.patch("members.dav.timezone.localdate", return_value=later.date()):
            with self.recorded() as entries:
                r = self.call("post")
        self.assertEqual(r.json()["dav_badge_confirmed_date"], timezone.localdate().isoformat())
        self.assertEqual([e.action for e in entries if e.kind == AuditEntry.EVENT], [])

    def test_taking_the_confirmation_back(self):
        self.call("post")
        with self.recorded() as entries:
            r = self.call("delete")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIsNone(r.json()["dav_badge_confirmed_date"])
        entry = self.assertEvent(entries, "member.dav_membership_unconfirmed", self.member)
        self.assertNotStored(entry, "114/00/123456")
        with self.recorded() as entries:
            self.assertEqual(self.call("delete").status_code, 200)
        self.assertEqual([e.action for e in entries if e.kind == AuditEntry.EVENT], [])

    def test_a_member_without_a_number_cannot_be_confirmed(self):
        member = new_member(dav_badge_no="")
        r = self.call("post", member=member)
        self.assertEqual(r.status_code, 422, r.content)
        self.assertEqual(r.json()["detail"], ["Das Mitglied hat keine DAV-Mitgliedsnummer."])

    def test_only_the_holders_of_the_permission(self):
        """Editing the member, and so the number, is not enough."""
        for user in (self.viewer, self.changer):
            self.assertEqual(self.call("post", user).status_code, 403)
            self.assertEqual(self.call("delete", user).status_code, 403)
        self.member.refresh_from_db()
        self.assertIsNone(self.member.dav_badge_confirmed_date)

    def test_holders_must_see_the_member(self):
        holder = grant(self.viewer, "confirm_dav_membership")
        self.assertEqual(self.call("post", holder).status_code, 403)

    def test_never_ones_own_membership(self):
        """The four-eyes rule: the permission does not reach one's own membership."""
        r = self.call("post", member=self.own)
        self.assertEqual(r.status_code, 403, r.content)
        self.assertEqual(
            r.json()["detail"], "Niemand darf die eigene DAV-Mitgliedschaft bestätigen."
        )
        self.assertEqual(self.call("delete", member=self.own).status_code, 403)
        self.own.refresh_from_db()
        self.assertIsNone(self.own.dav_badge_confirmed_date)
        r = self.client.get("/api/members/{}".format(self.own.pk), **self.auth(self.editor))
        self.assertFalse(r.json()["permissions"]["confirm_dav_membership"])

    def test_a_superuser_confirms_their_own(self):
        self.editor.is_superuser = True
        self.editor.save()
        r = self.call("post", member=self.own)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["permissions"]["confirm_dav_membership"])

    def test_the_flag_follows_the_permission(self):
        url = "/api/members/{}".format(self.member.pk)
        self.assertTrue(self.call("post").json()["permissions"]["confirm_dav_membership"])
        for user in (grant(self.viewer, "view_global_member"), self.changer):
            r = self.client.get(url, **self.auth(user))
            self.assertFalse(r.json()["permissions"]["confirm_dav_membership"])

    def test_the_capability(self):
        def capability(user):
            r = self.client.get("/api/members/me", **self.auth(user))
            return r.json()["capabilities"]["confirm_dav_membership"]

        self.assertTrue(capability(self.editor))
        self.assertFalse(capability(self.changer))
