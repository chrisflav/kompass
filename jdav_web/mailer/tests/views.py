import uuid
from http import HTTPStatus

from django.core import mail
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _

from .utils import BasicMailerTestCase


class IndexTestCase(BasicMailerTestCase):
    def test_index(self):
        url = reverse("mailer:index")
        response = self.client.get(url)
        self.assertEqual(response.status_code, HTTPStatus.FOUND)


class UnsubscribeTestCase(BasicMailerTestCase):
    def test_unsubscribe(self):
        url = reverse("mailer:unsubscribe")
        response = self.client.get(url)
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertContains(response, _("Here you can unsubscribe from the newsletter"))

    def test_unsubscribe_key_invalid(self):
        url = reverse("mailer:unsubscribe")

        # invalid key
        response = self.client.get(url, data={"key": "invalid"})
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertContains(response, _("Can't verify this link. Try again!"))

        # expired key
        self.fritz.unsubscribe_expire = timezone.now()
        self.fritz.save()
        response = self.client.get(url, data={"key": self.fritz.unsubscribe_key})
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertContains(response, _("Can't verify this link. Try again!"))

    def test_unsubscribe_key(self):
        url = reverse("mailer:unsubscribe")
        response = self.client.get(url, data={"key": self.fritz.unsubscribe_key})
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertContains(response, _("Successfully unsubscribed from the newsletter for "))

    def test_unsubscribe_post_incomplete(self):
        url = reverse("mailer:unsubscribe")
        response = self.client.post(url, data={"post": True})
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertContains(response, _("Please fill in every field"))

        response = self.client.post(url, data={"post": True, "email": "  "})
        self.assertContains(response, _("Please fill in every field"))

    def test_unsubscribe_post(self):
        url = reverse("mailer:unsubscribe")
        response = self.client.post(url, data={"post": True, "email": self.paul.email})
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertContains(
            response, _("Follow the link in your mail to confirm your unsubscription.")
        )
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [self.paul.email])

    def test_unsubscribe_post_unknown_address(self):
        """The answer does not tell whether the address belongs to a member."""
        url = reverse("mailer:unsubscribe")
        known = self.client.post(url, data={"post": True, "email": self.paul.email})
        unknown = self.client.post(url, data={"post": True, "email": "nobody@notexisting.com"})
        self.assertEqual(unknown.status_code, HTTPStatus.OK)
        self.assertEqual(
            unknown.content.decode().replace("nobody@notexisting.com", "X"),
            known.content.decode().replace(self.paul.email, "X"),
        )
        self.assertEqual(len(mail.outbox), 1)

    def test_unsubscribe_post_mails_at_most_hourly(self):
        url = reverse("mailer:unsubscribe")
        for _attempt in range(3):
            response = self.client.post(url, data={"post": True, "email": self.paul.email})
            self.assertContains(
                response, _("Follow the link in your mail to confirm your unsubscription.")
            )
        self.assertEqual(len(mail.outbox), 1)
        # An hour later the member may ask again.
        self.paul.refresh_from_db()
        self.paul.unsubscribe_expire -= timezone.timedelta(hours=1)
        self.paul.save()
        self.client.post(url, data={"post": True, "email": self.paul.email})
        self.assertEqual(len(mail.outbox), 2)

    def test_unsubscribe_blank_key(self):
        url = reverse("mailer:unsubscribe")
        # Paul has no key, so an empty one used to find him (or anybody else without one).
        for key in ["", " "]:
            response = self.client.get(url, data={"key": key})
            self.assertEqual(response.status_code, HTTPStatus.OK)
            self.assertContains(response, _("Can't verify this link. Try again!"))

    def test_unsubscribe_key_is_used_up(self):
        url = reverse("mailer:unsubscribe")
        key = self.fritz.unsubscribe_key
        response = self.client.get(url, data={"key": key})
        self.assertContains(response, _("Successfully unsubscribed from the newsletter for "))
        response = self.client.get(url, data={"key": key})
        self.assertContains(response, _("Can't verify this link. Try again!"))

    @override_settings(API_SECRET_KEY_THROTTLE_RATE="2/m", NUM_PROXIES=0)
    def test_unsubscribe_key_is_throttled(self):
        url = reverse("mailer:unsubscribe")
        address = "2001:db8:{}::1".format(uuid.uuid4().hex[:4])
        for _attempt in range(2):
            response = self.client.get(url, data={"key": "invalid"}, REMOTE_ADDR=address)
            self.assertEqual(response.status_code, HTTPStatus.OK)
        response = self.client.get(
            url, data={"key": self.fritz.unsubscribe_key}, REMOTE_ADDR=address
        )
        self.assertEqual(response.status_code, HTTPStatus.TOO_MANY_REQUESTS)
        self.fritz.refresh_from_db()
        self.assertTrue(self.fritz.unsubscribe_key)
