from http import HTTPStatus

from django.core import mail
from django.test import Client
from django.test import override_settings
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from mailer.models import EmailAddress

from ..models import DIVERSE
from ..models import Group
from ..models import InvitationToGroup
from ..models import MemberWaitingList


class ConfirmInvitationViewTestCase(TestCase):
    def setUp(self):
        self.client = Client()

        # Create an email address for the group
        self.email_address = EmailAddress.objects.create(name="testmail")

        # Create a test group
        self.group = Group.objects.create(name="Test Group")
        self.group.contact_email = self.email_address
        self.group.save()

        # Create a waiting list entry
        self.waiter = MemberWaitingList.objects.create(
            prename="Waiter",
            lastname="User",
            birth_date=timezone.now().date(),
            email="waiter@example.com",
            gender=DIVERSE,
            wait_confirmation_key="test_wait_key",
            wait_confirmation_key_expire=timezone.now() + timezone.timedelta(days=1),
        )

        # Create an invitation
        self.invitation = InvitationToGroup.objects.create(
            waiter=self.waiter,
            group=self.group,
            key="test_invitation_key",
            date=timezone.now().date(),
        )

    def test_confirm_invitation_get_valid_key(self):
        """Test GET request with valid key shows invitation confirmation page."""
        url = reverse("members:confirm_invitation")
        response = self.client.get(url, {"key": "test_invitation_key"})
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertContains(response, _("Confirm trial group meeting invitation"))
        self.assertContains(response, self.group.name)

    def test_confirm_invitation_get_invalid_key(self):
        """Test GET request with invalid key shows invalid confirmation page."""
        url = reverse("members:confirm_invitation")

        # no key
        response = self.client.get(url)
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertContains(response, _("This invitation is invalid or expired."))

        # invalid key
        response = self.client.get(url, {"key": "invalid_key"})
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertContains(response, _("This invitation is invalid or expired."))

    def test_confirm_invitation_get_rejected_invitation(self):
        """Test GET request with rejected invitation shows invalid confirmation page."""
        self.invitation.rejected = True
        self.invitation.save()

        url = reverse("members:confirm_invitation")
        response = self.client.get(url, {"key": self.invitation.key})
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertContains(response, _("This invitation is invalid or expired."))

    def test_confirm_invitation_get_expired_invitation(self):
        """Test GET request with expired invitation shows invalid confirmation page."""
        # Set invitation date to more than 30 days ago to make it expired
        self.invitation.date = timezone.now().date() - timezone.timedelta(days=31)
        self.invitation.save()

        url = reverse("members:confirm_invitation")
        response = self.client.get(url, {"key": self.invitation.key})
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertContains(response, _("This invitation is invalid or expired."))

    def test_confirm_invitation_post_invalid_key(self):
        """Test POST request with invalid key shows invalid confirmation page."""
        url = reverse("members:confirm_invitation")

        # no key
        response = self.client.post(url)
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertContains(response, _("This invitation is invalid or expired."))

        # invalid key
        response = self.client.post(url, {"key": "invalid_key"})
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertContains(response, _("This invitation is invalid or expired."))

    def test_confirm_invitation_post_valid_key(self):
        """Test POST request with valid key confirms invitation and shows success page."""
        url = reverse("members:confirm_invitation")
        response = self.client.post(url, {"key": self.invitation.key})
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertContains(response, _("Invitation confirmed"))
        self.assertContains(response, self.group.name)

        self.invitation.refresh_from_db()
        self.assertFalse(self.invitation.rejected)
        self.assertTrue(self.invitation.is_confirmed())

    def test_confirm_invitation_post_twice_sends_mails_once(self):
        url = reverse("members:confirm_invitation")
        self.client.post(url, {"key": self.invitation.key})
        sent = len(mail.outbox)
        self.assertGreater(sent, 0)
        response = self.client.post(url, {"key": self.invitation.key})
        self.assertContains(response, _("Invitation confirmed"))
        self.assertEqual(len(mail.outbox), sent)

    def test_confirm_invitation_get_confirmed_invitation(self):
        """Opening the link again shows the confirmation instead of asking again."""
        self.invitation.confirm()
        url = reverse("members:confirm_invitation")
        response = self.client.get(url, {"key": self.invitation.key})
        self.assertContains(response, _("Invitation confirmed"))

    def test_confirm_invitation_post_rejected_or_expired_invitation(self):
        url = reverse("members:confirm_invitation")
        self.invitation.rejected = True
        self.invitation.save()
        response = self.client.post(url, {"key": self.invitation.key})
        self.assertContains(response, _("This invitation is invalid or expired."))

        self.invitation.rejected = False
        self.invitation.date = timezone.now().date() - timezone.timedelta(days=31)
        self.invitation.save()
        response = self.client.post(url, {"key": self.invitation.key})
        self.assertContains(response, _("This invitation is invalid or expired."))

        self.invitation.refresh_from_db()
        self.assertIsNone(self.invitation.confirmed_at)
        self.assertEqual(mail.outbox, [])


class InvitationMailLinksTestCase(TestCase):
    """The links in the invitation mail lead to the flows that answer it."""

    @classmethod
    def setUpTestData(cls):
        cls.group = Group.objects.create(name="Test Group")
        cls.group.contact_email = EmailAddress.objects.create(name="testmail")
        cls.group.save()
        cls.waiter = MemberWaitingList.objects.create(
            prename="Waiter",
            lastname="User",
            birth_date=timezone.now().date(),
            email="waiter@example.com",
            gender=DIVERSE,
        )

    def invite(self):
        self.waiter.invite_to_group(self.group)
        invitation = InvitationToGroup.objects.get(waiter=self.waiter)
        return invitation, mail.outbox[-1].body

    @override_settings(FRONTEND_BASE_URL="https://kompass.example.org")
    def test_links_point_at_the_spa_flows(self):
        invitation, body = self.invite()
        for path in ("einladung/annehmen", "einladung/ablehnen", "anmeldung"):
            self.assertIn(
                "https://kompass.example.org/{}?key={}".format(path, invitation.key), body
            )

    @override_settings(FRONTEND_BASE_URL="")
    def test_legacy_confirm_link_confirms(self):
        invitation, body = self.invite()
        path = reverse("members:confirm_invitation").removeprefix("/de")
        self.assertIn("{}?key={}".format(path, invitation.key), body)
        # The mailed path has no language prefix; the locale redirect keeps the key.
        response = self.client.get(path, {"key": invitation.key}, follow=True)
        self.assertContains(response, _("Confirm trial group meeting invitation"))
        response = self.client.post(response.redirect_chain[-1][0], {"key": invitation.key})
        self.assertContains(response, _("Invitation confirmed"))
        invitation.refresh_from_db()
        self.assertTrue(invitation.is_confirmed())
