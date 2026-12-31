"""End-to-end tests for the members app's PUBLIC (unauthenticated) API.

These exercise the secret-key self-service flows (``members/api/public.py``)
without any OAuth token — the possession of a valid secret token is the whole
authorization, exactly as the underlying views in the former ``members/views.py`` operate.
Each flow is covered on its happy path and its invalid-key path.
"""

import datetime
import os
import shutil
import uuid
from unittest import mock
from unittest import skipUnless

from audit.testing import AuditTestMixin
from contrib.testing import body
from contrib.testing import html_upload
from contrib.testing import PDF_BYTES
from contrib.testing import pdf_upload
from django.conf import settings
from django.contrib.auth.models import User
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.test import TestCase
from django.utils import timezone
from members.models import DIVERSE
from members.models import Group
from members.models import InvitationToGroup
from members.models import Member
from members.models import MemberWaitingList
from members.models import RegistrationPassword
from members.tests.tex_injection import pdf_text
from oauth2_provider.models import get_access_token_model
from oauth2_provider.models import get_application_model

Application = get_application_model()
AccessToken = get_access_token_model()

BASE = "/api/members/public"


def json_post(client, url, payload):
    return client.post(url, data=payload, content_type="application/json")


CONTACTS = [{"prename": "Anna", "lastname": "Contact", "phone_number": "+49 1", "email": ""}]


HAS_PDFLATEX = shutil.which("pdflatex") is not None

# A section's config directory overrides `members/registration_form.tex` by putting its own
# version first in the "tex" engine's template `DIRS` (see jdav_web/jdav_web/settings/components
# base.py and docs/source/development_manual/deployment.rst). Ludwigsburg's form loads tikz and
# pbox, so this fixture does the same, to catch the production image missing either package.
SECTION_TEMPLATES_DIR = os.path.join(os.path.dirname(__file__), "fixtures", "config", "templates")


def with_section_registration_form(test_func):
    templates = [
        {**engine, "DIRS": [SECTION_TEMPLATES_DIR, *engine["DIRS"]]}
        if engine.get("NAME") == "tex"
        else engine
        for engine in settings.TEMPLATES
    ]
    return override_settings(TEMPLATES=templates)(test_func)


class PublicEchoApiTestCase(AuditTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.member = Member.objects.create(
            prename="Echo",
            lastname="Test",
            email=settings.TEST_MAIL,
            gender=DIVERSE,
            birth_date=datetime.date(2005, 4, 3),
            echo_key="echokey123",
            echo_expire=timezone.now() + datetime.timedelta(days=5),
            confirmed=True,
        )
        cls.password = cls.member.echo_password

    def test_verify_valid_key(self):
        r = self.client.get("{}/echo/{}".format(BASE, self.member.echo_key))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["valid"])

    def test_verify_invalid_key(self):
        r = self.client.get("{}/echo/nope".format(BASE))
        self.assertEqual(r.status_code, 404)

    def test_no_auth_required(self):
        # No Authorization header at all still succeeds (auth=None).
        r = self.client.get("{}/echo/{}".format(BASE, self.member.echo_key))
        self.assertEqual(r.status_code, 200)

    def test_prefill_correct_password(self):
        r = json_post(
            self.client,
            "{}/echo/{}/prefill".format(BASE, self.member.echo_key),
            {"password": self.password},
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["member"]["prename"], "Echo")

    def test_prefill_wrong_password(self):
        r = json_post(
            self.client,
            "{}/echo/{}/prefill".format(BASE, self.member.echo_key),
            {"password": "wrong"},
        )
        self.assertEqual(r.status_code, 422)

    def test_prefill_expired_key(self):
        self.member.echo_expire = timezone.now() - datetime.timedelta(days=1)
        self.member.save()
        r = json_post(
            self.client,
            "{}/echo/{}/prefill".format(BASE, self.member.echo_key),
            {"password": self.password},
        )
        self.assertEqual(r.status_code, 422)

    def test_submit_updates_member_and_contacts(self):
        r = json_post(
            self.client,
            "{}/echo/{}".format(BASE, self.member.echo_key),
            {
                "password": self.password,
                "prename": "Echo",
                "lastname": "Test",
                "gender": DIVERSE,
                "street": "Mainstreet 1",
                "plz": "71634",
                "town": "Ludwigsburg",
                "phone_number": "+49 700",
                "dav_badge_no": "123/00/456789",
                "photos_may_be_taken": True,
                "emergency_contacts": CONTACTS,
            },
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.member.refresh_from_db()
        self.assertEqual(self.member.town, "Ludwigsburg")
        self.assertTrue(self.member.echoed)
        self.assertEqual(self.member.emergencycontact_set.count(), 1)
        # No registration form yet, so the caller is pointed at the upload flow.
        self.assertTrue(r.json()["needs_registration_form_upload"])
        self.assertTrue(r.json()["upload_registration_form_key"])

    def _submit_payload(self, **overrides):
        payload = {
            "password": self.password,
            "prename": "Echo",
            "lastname": "Test",
            "gender": DIVERSE,
            "street": "Mainstreet 1",
            "plz": "71634",
            "town": "Ludwigsburg",
            "phone_number": "+49 700",
            "dav_badge_no": "123/00/456789",
            "photos_may_be_taken": True,
            "emergency_contacts": CONTACTS,
        }
        payload.update(overrides)
        return payload

    def test_submit_wrong_password(self):
        r = json_post(
            self.client,
            "{}/echo/{}".format(BASE, self.member.echo_key),
            self._submit_payload(password="falsch"),
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.member.refresh_from_db()
        # `echoed` defaults to True, so the tell is that nothing was written.
        self.assertEqual(self.member.town, "")

    def test_submit_expired_key(self):
        self.member.echo_expire = timezone.now() - datetime.timedelta(days=1)
        self.member.save()
        r = json_post(
            self.client,
            "{}/echo/{}".format(BASE, self.member.echo_key),
            self._submit_payload(),
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.member.refresh_from_db()
        self.assertEqual(self.member.town, "")

    def test_submit_without_emergency_contacts(self):
        r = json_post(
            self.client,
            "{}/echo/{}".format(BASE, self.member.echo_key),
            self._submit_payload(emergency_contacts=[]),
        )
        self.assertEqual(r.status_code, 422, r.content)

    def test_submit_with_a_registration_form_already_on_file(self):
        # The other arm of the success response: nothing left to upload, so the
        # caller is not pointed at the upload flow.
        self.member.registration_form = pdf_upload("anmeldung.pdf")
        self.member.save()
        with self.recorded() as entries:
            r = json_post(
                self.client,
                "{}/echo/{}".format(BASE, self.member.echo_key),
                self._submit_payload(),
            )
        self.assertEqual(r.status_code, 200, r.content)
        entry = self.assertEvent(entries, "member.echo_answered", self.member)
        # Anonymous, from the link in the mail.
        self.assertEqual((entry.actor_label, entry.client), ("", ""))
        self.assertIn("fields", self.assertWrite(entries, self.member).data)
        self.assertFalse(r.json()["needs_registration_form_upload"])

    def test_submit_requires_the_dav_badge_number(self):
        # `MemberForm` listed it in `Meta.required`: missing and blank are refused.
        url = "{}/echo/{}".format(BASE, self.member.echo_key)
        missing = self._submit_payload()
        del missing["dav_badge_no"]
        for payload in (
            missing,
            self._submit_payload(dav_badge_no=""),
            self._submit_payload(dav_badge_no="  "),
        ):
            with self.subTest(payload=payload.get("dav_badge_no")):
                r = json_post(self.client, url, payload)
                self.assertEqual(r.status_code, 422, r.content)
                self.assertEqual(r.json()["detail"][0]["loc"][-1], "dav_badge_no")
        self.member.refresh_from_db()
        self.assertEqual(self.member.town, "")
        self.assertEqual(self.member.dav_badge_no, "")
        self.assertEqual(self.member.emergencycontact_set.count(), 0)

    def test_submit_stores_the_dav_badge_number(self):
        r = json_post(
            self.client,
            "{}/echo/{}".format(BASE, self.member.echo_key),
            self._submit_payload(dav_badge_no=" 123/00/456789 "),
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.member.refresh_from_db()
        self.assertEqual(self.member.dav_badge_no, "123/00/456789")

    def test_submit_invalid_key(self):
        r = json_post(
            self.client,
            "{}/echo/nope".format(BASE),
            {
                "password": self.password,
                "prename": "Echo",
                "lastname": "Test",
                "gender": DIVERSE,
                "dav_badge_no": "123",
                "emergency_contacts": CONTACTS,
            },
        )
        self.assertEqual(r.status_code, 404)


class PublicRegisterApiTestCase(AuditTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.group = Group.objects.create(name="Alpenfuechse", year_from=2010, year_to=2015)
        cls.reg_password = RegistrationPassword.objects.create(group=cls.group, password="letmein")

    def register_payload(self, **overrides):
        payload = {
            "password": "letmein",
            "prename": "New",
            "lastname": "Member",
            "gender": DIVERSE,
            "email": settings.TEST_MAIL,
            "street": "Mainstreet 1",
            "plz": "71634",
            "town": "Ludwigsburg",
            "birth_date": "2010-01-01",
            "emergency_contacts": CONTACTS,
        }
        payload.update(overrides)
        return payload

    def test_verify_correct_password(self):
        r = json_post(self.client, "{}/register/verify".format(BASE), {"password": "letmein"})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["group"]["name"], "Alpenfuechse")

    def test_verify_wrong_password(self):
        r = json_post(self.client, "{}/register/verify".format(BASE), {"password": "nope"})
        self.assertEqual(r.status_code, 422)

    def test_submit_creates_member(self):
        with self.recorded() as entries:
            r = json_post(self.client, "{}/register".format(BASE), self.register_payload())
        self.assertEqual(r.status_code, 200, r.content)
        member = Member.all_objects.get(prename="New", lastname="Member")
        entry = self.assertEvent(entries, "member.registration_submitted", member)
        self.assertEqual(entry.data, {"group": self.group.pk, "from_waiter": False})
        self.assertFalse(member.confirmed)
        self.assertIn(self.group, member.group.all())
        self.assertEqual(member.emergencycontact_set.count(), 1)
        self.assertEqual(
            r.json()["upload_registration_form_key"], member.upload_registration_form_key
        )

    def test_submit_wrong_password(self):
        r = json_post(
            self.client, "{}/register".format(BASE), self.register_payload(password="nope")
        )
        self.assertEqual(r.status_code, 422)
        self.assertFalse(Member.all_objects.filter(prename="New").exists())


class PublicInvitedRegistrationApiTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.group = Group.objects.create(name="Alpenfuechse", year_from=2010, year_to=2015)
        cls.waiter = MemberWaitingList.objects.create(
            prename="Invited",
            lastname="Waiter",
            email=settings.TEST_MAIL,
            gender=DIVERSE,
            birth_date=datetime.date(2010, 5, 5),
        )
        cls.invitation = InvitationToGroup.objects.create(
            waiter=cls.waiter, group=cls.group, key="invkey123"
        )

    def test_prefill_valid_key(self):
        r = self.client.get("{}/invited-registration/{}".format(BASE, self.invitation.key))
        self.assertEqual(r.status_code, 200, r.content)
        body = r.json()
        self.assertEqual(body["group"]["name"], "Alpenfuechse")
        self.assertEqual(body["member"]["prename"], "Invited")

    def test_prefill_invalid_key(self):
        r = self.client.get("{}/invited-registration/nope".format(BASE))
        self.assertEqual(r.status_code, 404)

    def test_prefill_expired_invitation(self):
        self.invitation.date = (timezone.now() - datetime.timedelta(days=40)).date()
        self.invitation.save()
        r = self.client.get("{}/invited-registration/{}".format(BASE, self.invitation.key))
        self.assertEqual(r.status_code, 422)

    def test_submit_registers_into_group(self):
        payload = {
            "prename": "Invited",
            "lastname": "Waiter",
            "gender": DIVERSE,
            "email": settings.TEST_MAIL,
            "street": "Mainstreet 1",
            "plz": "71634",
            "town": "Ludwigsburg",
            "birth_date": "2010-05-05",
            "emergency_contacts": CONTACTS,
        }
        r = json_post(
            self.client,
            "{}/invited-registration/{}".format(BASE, self.invitation.key),
            payload,
        )
        self.assertEqual(r.status_code, 200, r.content)
        member = Member.all_objects.get(prename="Invited", lastname="Waiter")
        self.assertIn(self.group, member.group.all())
        # The waiter is consumed by the registration.
        self.assertFalse(MemberWaitingList.objects.filter(pk=self.waiter.pk).exists())

    def test_submit_stores_an_alternative_email(self):
        # Parents often register with a second address; it is optional, so the
        # field is only written when it was actually supplied.
        r = json_post(
            self.client,
            "{}/invited-registration/{}".format(BASE, self.invitation.key),
            {
                "prename": "Invited",
                "lastname": "Waiter",
                "gender": DIVERSE,
                "email": settings.TEST_MAIL,
                "alternative_email": settings.TEST_MAIL,
                "street": "Mainstreet 1",
                "plz": "71634",
                "town": "Ludwigsburg",
                "birth_date": "2010-05-05",
                "emergency_contacts": CONTACTS,
            },
        )
        self.assertEqual(r.status_code, 200, r.content)
        member = Member.all_objects.get(prename="Invited", lastname="Waiter")
        self.assertEqual(member.alternative_email, settings.TEST_MAIL)

    def test_submit_with_an_unknown_key(self):
        # A complete payload on purpose: the schema is validated before the
        # handler runs, so an incomplete one would 422 and never reach the key.
        r = json_post(
            self.client,
            "{}/invited-registration/nope".format(BASE),
            {
                "prename": "Invited",
                "lastname": "Waiter",
                "gender": DIVERSE,
                "email": settings.TEST_MAIL,
                "street": "Mainstreet 1",
                "plz": "71634",
                "town": "Ludwigsburg",
                "birth_date": "2010-05-05",
                "emergency_contacts": CONTACTS,
            },
        )
        self.assertEqual(r.status_code, 404)


class PublicUploadRegistrationFormApiTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.member = Member.all_objects.create(
            prename="Upload",
            lastname="Test",
            email=settings.TEST_MAIL,
            gender=DIVERSE,
            confirmed=False,
            upload_registration_form_key="uploadkey123",
        )

    def test_verify_valid_key(self):
        r = self.client.get("{}/upload-registration-form/{}".format(BASE, "uploadkey123"))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["name"], "Upload")
        self.assertFalse(r.json()["has_registration_form"])

    @skipUnless(HAS_PDFLATEX, "pdflatex not available")
    def test_download_the_form_to_sign(self):
        # Without this there is nothing for the member to sign and upload, so
        # the download shares the upload's key rather than needing its own.
        r = self.client.get("{}/registration-form/{}".format(BASE, "uploadkey123"))
        self.assertEqual(r.status_code, 200, body(r))
        self.assertEqual(r["Content-Type"], "application/pdf")

    @skipUnless(HAS_PDFLATEX, "pdflatex not available")
    @with_section_registration_form
    def test_download_the_form_with_a_section_template_using_tikz_and_pbox(self):
        r = self.client.get("{}/registration-form/{}".format(BASE, "uploadkey123"))
        self.assertEqual(r.status_code, 200, body(r))
        self.assertEqual(r["Content-Type"], "application/pdf")
        self.assertIn("Upload Test", pdf_text(r.getvalue()))

    def test_download_the_form_with_an_unknown_key(self):
        r = self.client.get("{}/registration-form/nope".format(BASE))
        self.assertEqual(r.status_code, 404)

    def test_verify_invalid_key(self):
        r = self.client.get("{}/upload-registration-form/nope".format(BASE))
        self.assertEqual(r.status_code, 404)

    def test_submit_valid_file(self):
        upload = pdf_upload("form.pdf")
        r = self.client.post(
            "{}/upload-registration-form/{}".format(BASE, "uploadkey123"),
            {"registration_form": upload},
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.member.refresh_from_db()
        self.assertTrue(self.member.registration_form)
        # validate_registration_form clears the upload key.
        self.assertEqual(self.member.upload_registration_form_key, "")

    def test_submit_oversized_file(self):
        oversized = SimpleUploadedFile(
            "anmeldung.pdf", PDF_BYTES + b"x" * (5 * 1024 * 1024), content_type="application/pdf"
        )
        r = self.client.post(
            "{}/upload-registration-form/{}".format(BASE, "uploadkey123"),
            data={"registration_form": oversized},
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn("MiB", str(r.json()["detail"]))
        self.member.refresh_from_db()
        self.assertFalse(self.member.registration_form)

    def test_submit_invalid_filetype(self):
        upload = SimpleUploadedFile("evil.exe", b"MZ", content_type="application/octet-stream")
        r = self.client.post(
            "{}/upload-registration-form/{}".format(BASE, "uploadkey123"),
            {"registration_form": upload},
        )
        self.assertEqual(r.status_code, 422)

    def test_submit_a_page_posing_as_a_pdf(self):
        # Anyone holding the link can upload here; staff open the result.
        upload = html_upload("form.html", "application/pdf")
        r = self.client.post(
            "{}/upload-registration-form/{}".format(BASE, "uploadkey123"),
            {"registration_form": upload},
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.member.refresh_from_db()
        self.assertFalse(self.member.registration_form)

    def test_submitted_file_is_stored_under_a_random_name_of_its_type(self):
        r = self.client.post(
            "{}/upload-registration-form/{}".format(BASE, "uploadkey123"),
            {"registration_form": pdf_upload("x.html", "text/html")},
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.member.refresh_from_db()
        self.assertRegex(
            self.member.registration_form.name, r"^registration_forms/[0-9a-f]{32}\.pdf$"
        )

    def test_submit_invalid_key(self):
        upload = pdf_upload("form.pdf")
        r = self.client.post(
            "{}/upload-registration-form/nope".format(BASE),
            {"registration_form": upload},
        )
        self.assertEqual(r.status_code, 404)


class PublicWaitingListApiTestCase(AuditTestMixin, TestCase):
    def test_register_creates_waiter(self):
        with self.recorded() as entries:
            r = json_post(
                self.client,
                "{}/waiting-list".format(BASE),
                {
                    "prename": "Wait",
                    "lastname": "Applicant",
                    "gender": DIVERSE,
                    "email": settings.TEST_MAIL,
                    "birth_date": "2011-02-02",
                    "application_text": "Please add me",
                },
            )
        self.assertEqual(r.status_code, 200, r.content)
        waiter = MemberWaitingList.objects.get(prename="Wait", lastname="Applicant")
        self.assertEvent(entries, "waiter.registered", waiter)


class PublicConfirmWaitingApiTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.waiter = MemberWaitingList.objects.create(
            prename="Confirm",
            lastname="Waiter",
            email=settings.TEST_MAIL,
            gender=DIVERSE,
            wait_confirmation_key="waitkey123",
            wait_confirmation_key_expire=timezone.now() + datetime.timedelta(days=5),
            sent_reminders=1,
        )

    def test_confirm_success(self):
        r = self.client.post("{}/confirm-waiting/{}".format(BASE, "waitkey123"))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(r.json()["already_confirmed"])
        self.waiter.refresh_from_db()
        self.assertEqual(self.waiter.sent_reminders, 0)

    def test_confirm_invalid_key(self):
        r = self.client.post("{}/confirm-waiting/nope".format(BASE))
        self.assertEqual(r.status_code, 404)

    def test_confirm_an_already_confirmed_waiter(self):
        # Both the applicant and a parent may click the same link; the second
        # click has to read as "already done", not as an error. Reaching that
        # arm needs the key spent *and* no reminder outstanding — which is
        # exactly the state the first click leaves behind.
        self.waiter.sent_reminders = 0
        self.waiter.wait_confirmation_key_expire = timezone.now() - datetime.timedelta(days=1)
        self.waiter.save()
        r = self.client.post("{}/confirm-waiting/{}".format(BASE, "waitkey123"))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["already_confirmed"])

    def test_confirm_an_expired_link(self):
        self.waiter.wait_confirmation_key_expire = timezone.now() - datetime.timedelta(days=1)
        self.waiter.save()
        r = self.client.post("{}/confirm-waiting/{}".format(BASE, "waitkey123"))
        self.assertEqual(r.status_code, 422, r.content)


def leader_of(group, prename, email):
    leader = Member.objects.create(
        prename=prename,
        lastname="Leiterin",
        birth_date=datetime.date(1990, 1, 1),
        email=email,
        gender=DIVERSE,
    )
    group.leiters.add(leader)
    return leader


def notified(waiter):
    """The addresses notified that ``waiter`` left, once per mail."""
    return sorted(m.to[0] for m in mail.outbox if m.subject.startswith(str(waiter)))


class PublicLeaveWaitinglistApiTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.waiter = MemberWaitingList.objects.create(
            prename="Leave",
            lastname="Waiter",
            email=settings.TEST_MAIL,
            gender=DIVERSE,
            leave_key="leavekey123",
        )

    def test_verify_valid_key(self):
        r = self.client.get("{}/leave-waitinglist/{}".format(BASE, "leavekey123"))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["name"], self.waiter.name)

    def test_verify_invalid_key(self):
        r = self.client.get("{}/leave-waitinglist/nope".format(BASE))
        self.assertEqual(r.status_code, 404)

    def test_submit_removes_waiter(self):
        r = self.client.post("{}/leave-waitinglist/{}".format(BASE, "leavekey123"))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(MemberWaitingList.objects.filter(pk=self.waiter.pk).exists())

    def test_submit_notifies_the_leaders_of_each_open_invitation(self):
        """Leaving deletes the invitations; the leaders of the groups still waiting for an
        answer learn of it, those of a declined or expired invitation do not."""
        groups = {}
        for name, email in [
            ("Gemsen", "gemsen@example.com"),
            ("Murmeltiere", "murmel@example.com"),
            ("Steinboecke", "stein@example.com"),
            ("Adler", "adler@example.com"),
        ]:
            groups[name] = Group.objects.create(name=name)
            leader_of(groups[name], name, email)
        InvitationToGroup.objects.create(waiter=self.waiter, group=groups["Gemsen"])
        InvitationToGroup.objects.create(waiter=self.waiter, group=groups["Murmeltiere"]).confirm()
        InvitationToGroup.objects.create(
            waiter=self.waiter, group=groups["Steinboecke"], rejected=True
        )
        InvitationToGroup.objects.create(
            waiter=self.waiter,
            group=groups["Adler"],
            date=timezone.now().date() - datetime.timedelta(days=60),
        )
        mail.outbox = []
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post("{}/leave-waitinglist/{}".format(BASE, "leavekey123"))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(notified(self.waiter), ["gemsen@example.com", "murmel@example.com"])

    def test_submit_invalid_key(self):
        r = self.client.post("{}/leave-waitinglist/nope".format(BASE))
        self.assertEqual(r.status_code, 404)


class PublicRejectInvitationApiTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.group = Group.objects.create(name="Alpenfuechse", year_from=2010, year_to=2015)
        cls.waiter = MemberWaitingList.objects.create(
            prename="Reject", lastname="Waiter", email=settings.TEST_MAIL, gender=DIVERSE
        )
        cls.invitation = InvitationToGroup.objects.create(
            waiter=cls.waiter, group=cls.group, key="rejkey123"
        )

    def test_verify_valid_key(self):
        r = self.client.get("{}/reject-invitation/{}".format(BASE, "rejkey123"))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["groupname"], "Alpenfuechse")

    def test_verify_invalid_key(self):
        r = self.client.get("{}/reject-invitation/nope".format(BASE))
        self.assertEqual(r.status_code, 404)

    def test_verify_rejected_is_invalid(self):
        self.invitation.rejected = True
        self.invitation.save()
        r = self.client.get("{}/reject-invitation/{}".format(BASE, "rejkey123"))
        self.assertEqual(r.status_code, 422)

    def test_a_confirmed_invitation_can_still_be_rejected(self):
        self.invitation.confirm()
        InvitationToGroup.objects.filter(pk=self.invitation.pk).update(
            date=timezone.now().date() - datetime.timedelta(days=60)
        )
        r = self.client.get("{}/reject-invitation/{}".format(BASE, "rejkey123"))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["confirmed"])
        r = json_post(
            self.client,
            "{}/reject-invitation/{}".format(BASE, "rejkey123"),
            {"action": "reject"},
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.invitation.refresh_from_db()
        self.assertEqual(self.invitation.status_code(), InvitationToGroup.REJECTED)
        self.assertIsNone(self.invitation.confirmed_at)

    def test_submit_reject(self):
        r = json_post(
            self.client,
            "{}/reject-invitation/{}".format(BASE, "rejkey123"),
            {"action": "reject"},
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(r.json()["left_waitinglist"])
        self.invitation.refresh_from_db()
        self.assertTrue(self.invitation.rejected)

    def test_submit_leave_waitinglist(self):
        r = json_post(
            self.client,
            "{}/reject-invitation/{}".format(BASE, "rejkey123"),
            {"action": "leave"},
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["left_waitinglist"])
        self.assertFalse(MemberWaitingList.objects.filter(pk=self.waiter.pk).exists())

    def test_submit_leave_waitinglist_notifies_the_leaders(self):
        """The leaders learn of it although the invitation is gone after the request (taxis #697),
        and so do those of the waiter's other open invitations, each once."""
        leader_of(self.group, "Lea", "lea@example.com")
        other = Group.objects.create(name="Gemsen")
        leader_of(other, "Gina", "gina@example.com")
        InvitationToGroup.objects.create(waiter=self.waiter, group=other)
        with self.captureOnCommitCallbacks(execute=True):
            r = json_post(
                self.client,
                "{}/reject-invitation/{}".format(BASE, "rejkey123"),
                {"action": "leave"},
            )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(notified(self.waiter), ["gina@example.com", "lea@example.com"])

    def test_submit_invalid_key(self):
        r = json_post(self.client, "{}/reject-invitation/nope".format(BASE), {"action": "reject"})
        self.assertEqual(r.status_code, 404)

    def test_submit_unknown_action(self):
        r = json_post(
            self.client,
            "{}/reject-invitation/{}".format(BASE, "rejkey123"),
            {"action": "vielleicht"},
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.invitation.refresh_from_db()
        self.assertFalse(self.invitation.rejected)
        self.assertTrue(MemberWaitingList.objects.filter(pk=self.waiter.pk).exists())


class PublicConfirmInvitationApiTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.group = Group.objects.create(name="Alpenfuechse", year_from=2010, year_to=2015)
        cls.waiter = MemberWaitingList.objects.create(
            prename="Confirm", lastname="Waiter", email=settings.TEST_MAIL, gender=DIVERSE
        )
        cls.invitation = InvitationToGroup.objects.create(
            waiter=cls.waiter, group=cls.group, key="confkey123"
        )

    def test_verify_valid_key(self):
        r = self.client.get("{}/confirm-invitation/{}".format(BASE, "confkey123"))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["groupname"], "Alpenfuechse")

    def test_verify_invalid_key(self):
        r = self.client.get("{}/confirm-invitation/nope".format(BASE))
        self.assertEqual(r.status_code, 404)

    def test_verify_a_rejected_invitation_is_no_longer_valid(self):
        self.invitation.rejected = True
        self.invitation.save()
        r = self.client.get("{}/confirm-invitation/{}".format(BASE, "confkey123"))
        self.assertEqual(r.status_code, 422, r.content)

    def test_verify_an_expired_invitation_is_no_longer_valid(self):
        self.invitation.date = timezone.now().date() - datetime.timedelta(days=31)
        self.invitation.save()
        r = self.client.get("{}/confirm-invitation/{}".format(BASE, "confkey123"))
        self.assertEqual(r.status_code, 422, r.content)

    def test_verify_reports_a_confirmed_invitation(self):
        self.assertFalse(
            self.client.get("{}/confirm-invitation/{}".format(BASE, "confkey123")).json()[
                "confirmed"
            ]
        )
        self.invitation.confirm()
        # Confirmed invitations do not expire, so the link keeps working.
        InvitationToGroup.objects.filter(pk=self.invitation.pk).update(
            date=timezone.now().date() - datetime.timedelta(days=60)
        )
        r = self.client.get("{}/confirm-invitation/{}".format(BASE, "confkey123"))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["confirmed"])

    def test_submit_confirms(self):
        r = self.client.post("{}/confirm-invitation/{}".format(BASE, "confkey123"))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json(), {"groupname": "Alpenfuechse", "already_confirmed": False})
        self.invitation.refresh_from_db()
        self.assertIsNotNone(self.invitation.confirmed_at)
        self.assertEqual(self.invitation.status_code(), InvitationToGroup.CONFIRMED)
        # The confirmation mail to the applicant.
        self.assertEqual(len(mail.outbox), 1)

    def test_submit_twice_sends_the_mails_once(self):
        self.client.post("{}/confirm-invitation/{}".format(BASE, "confkey123"))
        sent = len(mail.outbox)
        r = self.client.post("{}/confirm-invitation/{}".format(BASE, "confkey123"))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["already_confirmed"])
        self.assertEqual(len(mail.outbox), sent)

    def test_submit_a_rejected_invitation_is_refused(self):
        self.invitation.rejected = True
        self.invitation.save()
        r = self.client.post("{}/confirm-invitation/{}".format(BASE, "confkey123"))
        self.assertEqual(r.status_code, 422, r.content)
        self.invitation.refresh_from_db()
        self.assertTrue(self.invitation.rejected)
        self.assertIsNone(self.invitation.confirmed_at)
        self.assertEqual(mail.outbox, [])

    def test_submit_an_expired_invitation_is_refused(self):
        self.invitation.date = timezone.now().date() - datetime.timedelta(days=31)
        self.invitation.save()
        r = self.client.post("{}/confirm-invitation/{}".format(BASE, "confkey123"))
        self.assertEqual(r.status_code, 422, r.content)
        self.invitation.refresh_from_db()
        self.assertIsNone(self.invitation.confirmed_at)
        self.assertEqual(mail.outbox, [])

    def test_submit_rejected_meanwhile_is_refused(self):
        def reject_first(invitation):
            InvitationToGroup.objects.filter(pk=invitation.pk).update(rejected=True)
            invitation.refresh_from_db()
            return False

        with mock.patch.object(InvitationToGroup, "confirm", reject_first):
            r = self.client.post("{}/confirm-invitation/{}".format(BASE, "confkey123"))
        self.assertEqual(r.status_code, 422, r.content)

    def test_submit_invalid_key(self):
        r = self.client.post("{}/confirm-invitation/nope".format(BASE))
        self.assertEqual(r.status_code, 404)


class PublicConfirmMailApiTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.member = Member.all_objects.create(
            prename="Mailer",
            lastname="Test",
            email=settings.TEST_MAIL,
            gender=DIVERSE,
            confirmed=False,
            confirmed_mail=False,
            confirm_mail_key="mailkey123",
        )

    def test_confirm_success(self):
        r = self.client.post("{}/confirm-mail/{}".format(BASE, "mailkey123"))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["email"], settings.TEST_MAIL)
        self.member.refresh_from_db()
        self.assertTrue(self.member.confirmed_mail)

    def test_confirm_invalid_key(self):
        r = self.client.post("{}/confirm-mail/nope".format(BASE))
        self.assertEqual(r.status_code, 404)


class PublicEnumsApiTestCase(TestCase):
    ENUMS = BASE + "/enums"

    def test_enums_served_without_auth(self):
        # The waiting-list / registration / echo forms are public, so the
        # gender select's choices have to be reachable without a bearer token.
        r = self.client.get(self.ENUMS)
        self.assertEqual(r.status_code, 200, r.content)
        body = r.json()
        self.assertEqual(set(body.keys()), {"gender"})
        self.assertIn({"value": 0, "label": "Männlich", "default": False}, body["gender"])

    def test_enums_match_the_authenticated_endpoint(self):
        application = Application.objects.create(
            name="test-client-public-enums",
            client_type=Application.CLIENT_CONFIDENTIAL,
            authorization_grant_type=Application.GRANT_PASSWORD,
            client_secret="test-secret",
        )
        user = User.objects.create_user(
            username="member-enum-viewer", password="secret", is_staff=True
        )
        token = AccessToken.objects.create(
            user=user,
            application=application,
            token="tok-enums-{}".format(uuid.uuid4().hex[:8]),
            expires=timezone.now() + datetime.timedelta(days=1),
            scope="read write kompass-api",
        )
        authenticated = self.client.get(
            "/api/members/enums", HTTP_AUTHORIZATION="Bearer {}".format(token.token)
        )
        self.assertEqual(authenticated.status_code, 200, authenticated.content)
        self.assertEqual(
            self.client.get(self.ENUMS).json()["gender"], authenticated.json()["gender"]
        )


class PublicFieldValidationApiTestCase(TestCase):
    """The public forms check the fields as the Django forms they replace did.

    Those were model forms, so every field got the model's own checks: the
    length of its column, its choices and the format of an address. The API
    runs the same checks and reports each error under the field's name.
    """

    @classmethod
    def setUpTestData(cls):
        cls.group = Group.objects.create(name="Alpenfuechse", year_from=2010, year_to=2015)
        RegistrationPassword.objects.create(group=cls.group, password="letmein")
        cls.member = Member.objects.create(
            prename="Echo",
            lastname="Test",
            email=settings.TEST_MAIL,
            gender=DIVERSE,
            birth_date=datetime.date(2005, 4, 3),
            echo_key="echokey123",
            echo_expire=timezone.now() + datetime.timedelta(days=5),
            confirmed=True,
        )

    def register(self, **overrides):
        payload = {
            "password": "letmein",
            "prename": "New",
            "lastname": "Member",
            "gender": DIVERSE,
            "email": settings.TEST_MAIL,
            "street": "Mainstreet 1",
            "plz": "71634",
            "town": "Ludwigsburg",
            "birth_date": "2010-01-01",
            "emergency_contacts": CONTACTS,
        }
        payload.update(overrides)
        return json_post(self.client, "{}/register".format(BASE), payload)

    def assertFieldError(self, response, field):
        self.assertEqual(response.status_code, 422, response.content)
        self.assertIn(field, response.json()["errors"])

    def test_register_refuses_a_malformed_email(self):
        self.assertFieldError(self.register(email="not-an-address"), "email")
        self.assertFieldError(self.register(alternative_email="nope"), "alternative_email")
        self.assertFalse(Member.all_objects.filter(prename="New").exists())

    def test_register_refuses_an_unknown_gender(self):
        self.assertFieldError(self.register(gender=7), "gender")

    def test_register_refuses_values_longer_than_their_column(self):
        self.assertFieldError(self.register(prename="x" * 21), "prename")
        self.assertFieldError(self.register(plz="1" * 11), "plz")
        self.assertFalse(Member.all_objects.filter(lastname="Member").exists())

    def test_register_refuses_a_malformed_emergency_contact(self):
        contacts = CONTACTS + [dict(CONTACTS[0], email="nope")]
        self.assertFieldError(
            self.register(emergency_contacts=contacts), "emergency_contacts.1.email"
        )
        self.assertFalse(Member.all_objects.filter(prename="New").exists())

    def test_echo_refuses_invalid_fields_and_keeps_the_member(self):
        payload = {
            "password": self.member.echo_password,
            "prename": "Echo",
            "lastname": "Test",
            "gender": DIVERSE,
            "street": "x" * 31,
            "dav_badge_no": "123/00/456789",
            "emergency_contacts": CONTACTS,
        }
        url = "{}/echo/{}".format(BASE, self.member.echo_key)
        self.assertFieldError(json_post(self.client, url, payload), "street")
        self.member.refresh_from_db()
        self.assertEqual(self.member.street, "")
        self.assertEqual(self.member.emergencycontact_set.count(), 0)

    def test_echo_requires_the_dav_badge_number(self):
        # `MemberForm` listed it in `Meta.required`.
        payload = {
            "password": self.member.echo_password,
            "prename": "Echo",
            "lastname": "Test",
            "gender": DIVERSE,
            "dav_badge_no": "  ",
            "emergency_contacts": CONTACTS,
        }
        r = json_post(self.client, "{}/echo/{}".format(BASE, self.member.echo_key), payload)
        self.assertEqual(r.status_code, 422)
        self.assertEqual(self.member.emergencycontact_set.count(), 0)

    def test_waiting_list_refuses_a_malformed_email(self):
        r = json_post(
            self.client,
            "{}/waiting-list".format(BASE),
            {
                "prename": "Wait",
                "lastname": "Applicant",
                "gender": DIVERSE,
                "email": "not-an-address",
                "birth_date": "2011-02-02",
            },
        )
        self.assertFieldError(r, "email")
        self.assertFalse(MemberWaitingList.objects.filter(prename="Wait").exists())
        self.assertEqual(len(mail.outbox), 0)


class WaitingListMailConfirmationApiTestCase(TestCase):
    """A waiter confirms the address through the API and is told the sign-up worked."""

    def test_confirming_the_address_completes_the_sign_up(self):
        waiter = MemberWaitingList.objects.create(
            prename="Wait",
            lastname="Applicant",
            gender=DIVERSE,
            email=settings.TEST_MAIL,
            birth_date=datetime.date(2011, 2, 2),
        )
        waiter.request_mail_confirmation()
        waiter.refresh_from_db()
        mail.outbox = []
        r = self.client.post("{}/confirm-mail/{}".format(BASE, waiter.confirm_mail_key))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [settings.TEST_MAIL])
