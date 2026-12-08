from unittest.mock import Mock
from unittest.mock import patch

from django.core import mail
from django.core.mail.backends.locmem import EmailBackend
from django.test import override_settings
from django.test import TestCase
from django.urls import NoReverseMatch
from mailer.mailutils import addr_with_name
from mailer.mailutils import flow_link
from mailer.mailutils import kompass_link
from mailer.mailutils import NOT_SENT
from mailer.mailutils import send
from mailer.mailutils import SENT


class MailUtilsTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.subject = "Test Subject"
        cls.content = "Test Content"
        cls.sender = "sender@example.com"
        cls.recipient = "recipient@example.com"

    def test_send_with_reply_to(self):
        with patch("mailer.mailutils.mail.get_connection") as mock_connection:
            mock_conn = Mock()
            mock_connection.return_value = mock_conn
            result = send(
                self.subject,
                self.content,
                self.sender,
                self.recipient,
                reply_to=["reply@example.com"],
            )
            self.assertEqual(result, SENT)

    def test_send_with_message_id(self):
        with patch("mailer.mailutils.mail.get_connection") as mock_connection:
            mock_conn = Mock()
            mock_connection.return_value = mock_conn
            result = send(
                self.subject,
                self.content,
                self.sender,
                self.recipient,
                message_id="<test@example.com>",
            )
            self.assertEqual(result, SENT)

    def test_send_exception_handling(self):
        with patch("mailer.mailutils.mail.get_connection") as mock_connection:
            mock_conn = Mock()
            mock_conn.send_messages.side_effect = Exception("Test exception")
            mock_connection.return_value = mock_conn
            with patch("builtins.print"):
                result = send(self.subject, self.content, self.sender, self.recipient)
            self.assertEqual(result, NOT_SENT)


class AddrWithNameTest(TestCase):
    """L9: a member's name must not be able to change what the header says."""

    def test_plain_name(self):
        self.assertEqual(
            addr_with_name("max@club.example", "Max Muster"), "Max Muster <max@club.example>"
        )

    def test_special_characters_are_quoted(self):
        self.assertEqual(
            addr_with_name("max@club.example", 'Muster, Max "M" <x@y>'),
            '"Muster, Max \\"M\\" <x@y>" <max@club.example>',
        )

    def test_line_breaks_are_collapsed(self):
        self.assertEqual(
            addr_with_name("max@club.example", "Max\r\nBcc: x@y"),
            '"Max Bcc: x@y" <max@club.example>',
        )

    def test_non_ascii_name_is_encoded(self):
        self.assertEqual(
            addr_with_name("j@club.example", "Jürgen"), "=?utf-8?q?J=C3=BCrgen?= <j@club.example>"
        )

    def test_sent_headers_name_one_address(self):
        sender = addr_with_name("max@club.example", "Muster, Max")
        with patch("mailer.mailutils.mail.get_connection", return_value=EmailBackend()):
            send("s", "c", sender, "to@example.com", reply_to=[sender])
        message = mail.outbox[0].message()
        self.assertEqual(message["From"], '"Muster, Max" <max@club.example>')
        self.assertEqual(message["Reply-To"], '"Muster, Max" <max@club.example>')


class FlowLinkTest(TestCase):
    """The secret-key links in outgoing mail, in both deployment shapes."""

    def test_without_a_frontend_points_at_the_django_view(self):
        with override_settings(FRONTEND_BASE_URL=""):
            link = flow_link("/members/echo", "KEY123")
        self.assertIn("/members/echo?key=KEY123", link)

    def test_with_a_frontend_points_at_its_own_route(self):
        with override_settings(FRONTEND_BASE_URL="https://neu.example.org"):
            link = flow_link("/members/echo", "KEY123")
        self.assertEqual(link, "https://neu.example.org/echo?key=KEY123")

    def test_a_trailing_slash_on_the_frontend_url_is_not_doubled(self):
        with override_settings(FRONTEND_BASE_URL="https://neu.example.org/"):
            link = flow_link("/members/echo", "KEY123")
        self.assertEqual(link, "https://neu.example.org/echo?key=KEY123")

    def test_the_language_prefix_reverse_adds_is_stripped_for_the_lookup(self):
        # `reverse()` returns `/de/members/echo` for a view inside
        # i18n_patterns; the SPA route table is keyed without that prefix, and
        # without stripping it the link would fall through to the legacy path.
        with override_settings(FRONTEND_BASE_URL="https://neu.example.org"):
            link = flow_link("/de/members/echo", "KEY123")
        self.assertEqual(link, "https://neu.example.org/echo?key=KEY123")

    def test_an_unmapped_path_is_carried_over_as_it_is(self):
        with override_settings(FRONTEND_BASE_URL="https://neu.example.org"):
            link = flow_link("/members/unbekannt", "KEY123")
        self.assertEqual(link, "https://neu.example.org/members/unbekannt?key=KEY123")


class KompassLinkTest(TestCase):
    """Links to an object's page in the administration, in both deployment
    shapes and after the admin is gone."""

    def test_without_a_frontend_points_at_the_admin(self):
        with override_settings(FRONTEND_BASE_URL=""):
            link = kompass_link("/excursions/7", "admin:members_freizeit_change", 7)
        self.assertTrue(link.endswith("/de/kompassmembers/freizeit/7/change/"))

    def test_with_a_frontend_points_at_its_route(self):
        with override_settings(FRONTEND_BASE_URL="https://neu.example.org/"):
            link = kompass_link("/excursions/7", "admin:members_freizeit_change", 7)
        self.assertEqual(link, "https://neu.example.org/kompass/excursions/7")

    def test_without_the_admin_points_at_the_route_under_this_host(self):
        with (
            override_settings(FRONTEND_BASE_URL=""),
            patch("mailer.mailutils.reverse", side_effect=NoReverseMatch),
        ):
            link = kompass_link("/excursions/7", "admin:members_freizeit_change", 7)
        self.assertTrue(link.endswith("/kompass/excursions/7"))
        self.assertNotIn("/de/", link)
