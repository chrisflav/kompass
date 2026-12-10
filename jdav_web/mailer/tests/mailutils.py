from unittest.mock import Mock
from unittest.mock import patch

from django.core import mail
from django.core.mail.backends.locmem import EmailBackend
from django.test import override_settings
from django.test import TestCase
from mailer.checks import check_frontend_base_url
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


@override_settings(FRONTEND_BASE_URL="https://neu.example.org/")
class FrontendLinkTest(TestCase):
    """Every link in outgoing mail goes to the frontend."""

    def test_a_flow_link_carries_its_key(self):
        self.assertEqual(flow_link("/echo", "KEY123"), "https://neu.example.org/echo?key=KEY123")

    def test_an_administration_link(self):
        # A trailing slash on the setting is not doubled.
        self.assertEqual(
            kompass_link("/excursions/7"), "https://neu.example.org/kompass/excursions/7"
        )

    def test_every_mail_names_the_unsubscribe_page(self):
        send("Hi", "Body", "from@example.org", "to@example.org")
        self.assertEqual(
            mail.outbox[0].extra_headers["List-Unsubscribe"], "<https://neu.example.org/abmelden>"
        )


class FrontendBaseUrlCheckTest(TestCase):
    """The frontend's address is mandatory: mails link nowhere without it."""

    def test_an_empty_address_is_an_error(self):
        for value in ("", "  "):
            with self.subTest(value=value), override_settings(FRONTEND_BASE_URL=value):
                self.assertEqual([e.id for e in check_frontend_base_url(None)], ["mailer.E001"])

    def test_an_address_is_enough(self):
        with override_settings(FRONTEND_BASE_URL="https://jdav-town.de"):
            self.assertEqual(check_frontend_base_url(None), [])
