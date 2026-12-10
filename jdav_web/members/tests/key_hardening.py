"""Secret keys of the self-service flows (security review L4, L5, L6, L8).

Expired or rejected invitations cannot be used to register (L4), echo keys are
locked after too many wrong passwords (L5), empty or whitespace keys are never
looked up (L6) and a used unsubscribe key is stored as used (L8).
"""

import datetime
from http import HTTPStatus

from django.conf import settings
from django.test import override_settings
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from members.models import confirm_mail_by_key
from members.models import DIVERSE
from members.models import Group
from members.models import InvitationToGroup
from members.models import is_blank_key
from members.models import Member
from members.models import MemberWaitingList

from .basic import EMERGENCY_CONTACT_DATA
from .utils import REGISTRATION_DATA

BASE = "/api/members/public"

CONTACTS = [{"prename": "Anna", "lastname": "Contact", "phone_number": "+49 1", "email": ""}]

INVITED_PAYLOAD = {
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

ECHO_LOCKED = (
    "A wrong password was entered too often, so this link is locked. Please ask for a new one."
)


def json_post(client, url, payload=None):
    return client.post(url, data=payload or {}, content_type="application/json")


class BlankKeyTestCase(TestCase):
    def test_is_blank_key(self):
        for key in [None, "", " ", "\t", " \n "]:
            self.assertTrue(is_blank_key(key), repr(key))
        self.assertFalse(is_blank_key("abc"))
        self.assertFalse(is_blank_key(" abc "))

    def test_confirm_mail_by_key_refuses_blank_keys(self):
        # Exactly one person without a confirmation key: a lookup by "" finds them.
        MemberWaitingList.objects.create(
            prename="Only",
            lastname="Waiter",
            email=settings.TEST_MAIL,
            gender=DIVERSE,
            birth_date=datetime.date(2010, 5, 5),
        )
        self.assertIsNone(confirm_mail_by_key(""))
        self.assertIsNone(confirm_mail_by_key("  "))

    def test_for_login_key_refuses_whitespace(self):
        self.assertIsNone(Member.for_login_key(" "))


class InvitationValidityTestCase(TestCase):
    """L4: the invitation is checked again when the registration is sent."""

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
            waiter=cls.waiter, group=cls.group, key="invkey-l4"
        )

    def expire(self):
        self.invitation.date = (timezone.now() - datetime.timedelta(days=40)).date()
        self.invitation.save()

    def reject(self):
        self.invitation.rejected = True
        self.invitation.save()

    def assert_not_registered(self):
        self.assertFalse(Member.all_objects.filter(prename="Invited").exists())
        self.assertTrue(MemberWaitingList.objects.filter(pk=self.waiter.pk).exists())

    def api_submit(self):
        return json_post(
            self.client,
            "{}/invited-registration/{}".format(BASE, self.invitation.key),
            INVITED_PAYLOAD,
        )

    def view_submit(self, **data):
        return self.client.post(
            reverse("members:register"),
            data=dict(
                REGISTRATION_DATA,
                **EMERGENCY_CONTACT_DATA,
                waiter_key=self.invitation.key,
                **data,
            ),
        )

    def test_api_refuses_expired_invitation(self):
        self.expire()
        r = self.api_submit()
        self.assertEqual(r.status_code, 422, r.content)
        self.assertEqual(r.json()["detail"], [_("The invitation has expired.")])
        self.assert_not_registered()

    def test_api_refuses_rejected_invitation(self):
        self.reject()
        r = self.api_submit()
        self.assertEqual(r.status_code, 422, r.content)
        self.assert_not_registered()

    def test_api_accepts_confirmed_old_invitation(self):
        # A confirmed invitation does not expire.
        self.expire()
        self.invitation.confirmed_at = timezone.now()
        self.invitation.save()
        r = self.api_submit()
        self.assertEqual(r.status_code, 200, r.content)

    def test_view_refuses_expired_invitation(self):
        self.expire()
        for data in [{"save": ""}, {}]:
            response = self.view_submit(**data)
            self.assertEqual(response.status_code, HTTPStatus.OK)
            self.assertContains(response, _("Registration failed"))
            self.assertContains(response, _("expired"))
        self.assert_not_registered()

    def test_view_refuses_rejected_invitation(self):
        self.reject()
        response = self.view_submit(save="")
        self.assertContains(response, _("Registration failed"))
        self.assert_not_registered()

    def test_view_registers_with_valid_invitation(self):
        response = self.view_submit(save="")
        self.assertEqual(response.status_code, HTTPStatus.FOUND)

    def test_view_blank_waiter_key(self):
        response = self.client.post(
            reverse("members:register"), data={"waiter_key": " ", "save": ""}
        )
        self.assertContains(response, _("Something went wrong while processing your registration."))


@override_settings(ECHO_MAX_PASSWORD_FAILURES=3)
class EchoLockTestCase(TestCase):
    """L5: an echo key is locked after too many wrong passwords."""

    @classmethod
    def setUpTestData(cls):
        cls.member = Member.objects.create(
            prename="Echo",
            lastname="Lock",
            email=settings.TEST_MAIL,
            gender=DIVERSE,
            birth_date=datetime.date(2005, 4, 3),
        )
        cls.key = cls.member.generate_echo_key()
        cls.password = cls.member.echo_password

    def prefill(self, password):
        return json_post(
            self.client, "{}/echo/{}/prefill".format(BASE, self.key), {"password": password}
        )

    def view_post(self, password):
        return self.client.post(
            reverse("members:echo"), data={"key": self.key, "password": password}
        )

    def failures(self):
        self.member.refresh_from_db()
        return self.member.echo_password_failures

    def test_api_locks_after_failures(self):
        for _attempt in range(2):
            r = self.prefill("01.01.2000")
            self.assertEqual(r.json()["detail"], [_("The entered password is wrong.")])
        r = self.prefill("01.01.2000")
        self.assertEqual(r.status_code, 422)
        self.assertEqual(r.json()["detail"], [_(ECHO_LOCKED)])
        self.assertEqual(self.failures(), 3)
        # Locked: even the right password is refused, and nothing more is counted.
        r = self.prefill(self.password)
        self.assertEqual(r.status_code, 422)
        self.assertEqual(r.json()["detail"], [_(ECHO_LOCKED)])
        r = json_post(
            self.client,
            "{}/echo/{}".format(BASE, self.key),
            {
                "password": self.password,
                "prename": "Echo",
                "lastname": "Lock",
                "gender": DIVERSE,
                "dav_badge_no": "123",
                "street": "Mainstreet 1",
                "plz": "71634",
                "town": "Ludwigsburg",
                "phone_number": "+49 700",
                "photos_may_be_taken": True,
                "emergency_contacts": CONTACTS,
            },
        )
        self.assertEqual(r.status_code, 422)
        self.assertEqual(r.json()["detail"], [_(ECHO_LOCKED)])
        self.assertEqual(self.failures(), 3)

    def test_right_password_is_not_counted(self):
        self.prefill("01.01.2000")
        r = self.prefill(self.password)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.failures(), 1)

    def test_new_echo_key_unlocks(self):
        for _attempt in range(3):
            self.prefill("01.01.2000")
        self.key = self.member.generate_echo_key()
        self.assertEqual(self.failures(), 0)
        r = self.prefill(self.password)
        self.assertEqual(r.status_code, 200, r.content)

    def test_view_locks_after_failures(self):
        for _attempt in range(2):
            response = self.view_post("01.01.2000")
            self.assertContains(response, _("The entered password is wrong."))
        response = self.view_post("01.01.2000")
        self.assertContains(response, _("Echo failed"))
        self.assertContains(response, _("locked, because a wrong password was entered too often"))
        response = self.view_post(self.password)
        self.assertContains(response, _("Echo failed"))
        self.assertContains(response, _("locked, because a wrong password was entered too often"))
        self.assertEqual(self.failures(), 3)

    def test_api_and_view_share_the_count(self):
        self.prefill("01.01.2000")
        self.view_post("01.01.2000")
        r = self.prefill("01.01.2000")
        self.assertEqual(r.json()["detail"], [_(ECHO_LOCKED)])

    def test_may_echo_refuses_blank_key(self):
        self.member.echo_key = ""
        self.member.save()
        self.assertFalse(self.member.may_echo(""))


class LegacyBlankKeyTestCase(TestCase):
    """L6: the legacy key views refuse an empty or whitespace key.

    Every object below has no key of the kind looked up, so before the fix an
    empty key found exactly this one.
    """

    @classmethod
    def setUpTestData(cls):
        cls.group = Group.objects.create(name="Alpenfuechse")
        cls.member = Member.objects.create(
            prename="Only",
            lastname="Member",
            email=settings.TEST_MAIL,
            gender=DIVERSE,
            birth_date=datetime.date(2005, 4, 3),
            echo_expire=timezone.now() + datetime.timedelta(days=5),
        )
        cls.waiter = MemberWaitingList.objects.create(
            prename="Only",
            lastname="Waiter",
            email=settings.TEST_MAIL,
            gender=DIVERSE,
            birth_date=datetime.date(2010, 5, 5),
            wait_confirmation_key_expire=timezone.now() + datetime.timedelta(days=5),
        )

    def blank_keys(self):
        return ["", "   "]

    def test_echo(self):
        for key in self.blank_keys():
            response = self.client.get(reverse("members:echo"), data={"key": key})
            self.assertContains(response, _("Echo failed"))
            response = self.client.post(
                reverse("members:echo"), data={"key": key, "password": self.member.echo_password}
            )
            self.assertContains(response, _("Echo failed"))

    def test_registration_form(self):
        for key in self.blank_keys():
            for name in ["members:download_registration_form", "members:upload_registration_form"]:
                response = self.client.get(reverse(name), data={"key": key})
                self.assertContains(
                    response, _("The supplied key for uploading a registration form is invalid.")
                )
            response = self.client.post(
                reverse("members:upload_registration_form"), data={"key": key}
            )
            self.assertContains(
                response, _("The supplied key for uploading a registration form is invalid.")
            )

    def test_invitations(self):
        for key in self.blank_keys():
            response = self.client.get(reverse("members:registration"), data={"key": key})
            self.assertContains(response, _("Registration failed"))
            for name in ["members:reject_invitation", "members:confirm_invitation"]:
                response = self.client.get(reverse(name), data={"key": key})
                self.assertContains(response, _("This invitation is invalid or expired."))
                response = self.client.post(
                    reverse(name), data={"key": key, "reject_invitation": ""}
                )
                self.assertContains(response, _("This invitation is invalid or expired."))

    def test_waiting_list(self):
        for key in self.blank_keys():
            response = self.client.get(reverse("members:confirm_waiting"), data={"key": key})
            self.assertContains(response, _("Waiting confirmation failed"))
            response = self.client.get(reverse("members:leave_waitinglist"), data={"key": key})
            self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)
            response = self.client.post(
                reverse("members:leave_waitinglist"),
                data={"key": key, "leave_waitinglist": ""},
            )
            self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)
        self.assertTrue(MemberWaitingList.objects.filter(pk=self.waiter.pk).exists())

    def test_confirm_mail(self):
        response = self.client.get(reverse("members:confirm_mail"), data={"key": ""})
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.waiter.refresh_from_db()
        self.assertFalse(self.waiter.confirmed_mail)


class ApiBlankKeyTestCase(TestCase):
    """L6: the public API answers ``404`` to a whitespace key."""

    KEY = "%20%20"

    def test_get_routes(self):
        for route in [
            "echo/{}",
            "invited-registration/{}",
            "upload-registration-form/{}",
            "registration-form/{}",
            "leave-waitinglist/{}",
            "reject-invitation/{}",
            "confirm-invitation/{}",
        ]:
            r = self.client.get("{}/{}".format(BASE, route.format(self.KEY)))
            self.assertEqual(r.status_code, 404, route)

    def test_post_routes(self):
        for route, payload in [
            ("echo/{}/prefill", {"password": "01.01.2000"}),
            ("invited-registration/{}", INVITED_PAYLOAD),
            ("confirm-waiting/{}", None),
            ("leave-waitinglist/{}", None),
            ("reject-invitation/{}", {"action": "reject"}),
            ("confirm-invitation/{}", None),
            ("confirm-mail/{}", None),
        ]:
            r = json_post(self.client, "{}/{}".format(BASE, route.format(self.KEY)), payload)
            self.assertEqual(r.status_code, 404, route)


class UnsubscribeKeyConsumedTestCase(TestCase):
    """L8: a used unsubscribe key is stored as used."""

    @classmethod
    def setUpTestData(cls):
        cls.member = Member.objects.create(
            prename="News",
            lastname="Reader",
            email=settings.TEST_MAIL,
            gender=DIVERSE,
            birth_date=datetime.date(2005, 4, 3),
            gets_newsletter=True,
        )

    def test_key_is_saved_as_used(self):
        key = self.member.generate_key()
        self.assertTrue(self.member.unsubscribe(key))
        self.member.refresh_from_db()
        self.assertEqual(self.member.unsubscribe_key, "")
        self.assertFalse(self.member.gets_newsletter)
        # The link does not work a second time.
        self.assertFalse(Member.objects.filter(unsubscribe_key=key).exists())
        self.assertFalse(self.member.unsubscribe(key))

    def test_blank_key_is_refused(self):
        self.member.unsubscribe_expire = timezone.now() + datetime.timedelta(days=1)
        self.member.save()
        self.assertFalse(self.member.unsubscribe(""))
        self.member.refresh_from_db()
        self.assertTrue(self.member.gets_newsletter)
