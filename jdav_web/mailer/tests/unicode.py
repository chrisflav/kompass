"""Text outside ASCII in messages, as sent, and the database check that it can be stored."""

from email import message_from_bytes
from email import policy
from unittest import mock

from django.core import mail
from django.db import DatabaseError
from mailer.checks import check_utf8mb4
from mailer.mailutils import SENT
from mailer.models import MailTemplate
from mailer.models import Message

from .utils import BasicMailerTestCase

# U+2192 RIGHTWARDS ARROW and U+1F44D THUMBS UP SIGN, from the report (taxis #680).
SUBJECT = "Tour → Gipfel 👍 [Info] (Grüße)"
CONTENT = "Treffpunkt → Bahnhof 👍\nBis Samstag!"


class NonAsciiMessageTestCase(BasicMailerTestCase):
    def test_subject_and_body_are_sent_encoded(self):
        message = Message.objects.create(subject=SUBJECT, content=CONTENT)
        message.to_members.add(self.fritz)
        self.assertEqual(message.submit(), SENT)
        self.assertEqual(len(mail.outbox), 1)
        raw = mail.outbox[0].message().as_bytes()
        # The header is an RFC 2047 encoded word, the body UTF-8.
        self.assertIn(b"Subject: =?utf-8?", raw)
        self.assertIn(b'charset="utf-8"', raw)
        parsed = message_from_bytes(raw, policy=policy.default)
        self.assertEqual(parsed["subject"], SUBJECT)
        self.assertIn(CONTENT, parsed.get_content())

    def test_personalised_subject_and_body_are_sent_encoded(self):
        template = MailTemplate.objects.create(name="Gruß", subject=SUBJECT, body=CONTENT)
        message = Message.objects.create(
            subject="{prename} → " + SUBJECT, content="Hallo {prename} 👍", template=template
        )
        self.assertTrue(message.personalised)
        message.to_members.add(self.fritz)
        self.assertEqual(message.submit(), SENT)
        parsed = message_from_bytes(mail.outbox[0].message().as_bytes(), policy=policy.default)
        self.assertEqual(parsed["subject"], "Fritz → " + SUBJECT)
        self.assertIn("Hallo Fritz 👍", parsed.get_content())


def mysql_with_tables(*tables, error=None):
    """A stand-in for a MySQL connection whose tables with non-utf8mb4 columns are ``tables``.

    The cursor answers the query on ``information_schema.columns`` with one row per table.
    """
    connection = mock.MagicMock(vendor="mysql")
    cursor = connection.cursor.return_value.__enter__.return_value
    cursor.fetchall.return_value = [(table,) for table in tables]
    if error is not None:
        cursor.execute.side_effect = error
    return {"default": connection}


class Utf8mb4CheckTestCase(BasicMailerTestCase):
    def test_not_run_without_a_database(self):
        with mock.patch("mailer.checks.connections", mysql_with_tables("mailer_message")):
            self.assertEqual(check_utf8mb4(None), [])

    def test_other_databases_are_left_alone(self):
        # SQLite and PostgreSQL store any text.
        connection = mock.MagicMock(vendor="postgresql")
        with mock.patch("mailer.checks.connections", {"default": connection}):
            self.assertEqual(check_utf8mb4(None, databases=["default"]), [])
        connection.cursor.assert_not_called()

    def test_the_query_runs_on_the_test_database(self):
        # On MariaDB (CI) the query really runs; an error in it must not pass as "no tables".
        never_raised = type("NeverRaised", (Exception,), {})
        with mock.patch("mailer.checks.DatabaseError", never_raised):
            warnings = check_utf8mb4(None, databases=["default"])
        self.assertIsInstance(warnings, list)

    def test_utf8mb4_tables_pass(self):
        with mock.patch("mailer.checks.connections", mysql_with_tables()):
            self.assertEqual(check_utf8mb4(None, databases=["default"]), [])

    def test_other_tables_are_listed(self):
        connections = mysql_with_tables("feedback_feedback", "mailer_message")
        with mock.patch("mailer.checks.connections", connections):
            warnings = check_utf8mb4(None, databases=["default"])
        self.assertEqual(len(warnings), 1)
        self.assertEqual(warnings[0].id, "mailer.W002")
        self.assertIn("feedback_feedback, mailer_message", warnings[0].msg)
        self.assertIn("CONVERT TO CHARACTER SET utf8mb4", warnings[0].hint)
        self.assertNotIn("utf8mb4_unicode_ci", warnings[0].hint)

    def test_columns_are_checked_not_only_the_table_default(self):
        # A table whose default was changed without CONVERT TO keeps its latin1 columns.
        connections = mysql_with_tables("mailer_message")
        with mock.patch("mailer.checks.connections", connections):
            check_utf8mb4(None, databases=["default"])
        cursor = connections["default"].cursor.return_value.__enter__.return_value
        sql, params = cursor.execute.call_args.args
        self.assertIn("information_schema.columns", sql)
        self.assertIn("character_set_name", sql)
        self.assertIn("utf8mb4", params)

    def test_no_warning_when_the_server_cannot_say(self):
        connections = mysql_with_tables("mailer_message", error=DatabaseError)
        with mock.patch("mailer.checks.connections", connections):
            self.assertEqual(check_utf8mb4(None, databases=["default"]), [])
