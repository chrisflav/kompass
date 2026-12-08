from datetime import timedelta
from smtplib import SMTPDataError
from smtplib import SMTPRecipientsRefused
from smtplib import SMTPSenderRefused
from smtplib import SMTPServerDisconnected
from unittest import mock

from django.conf import settings
from django.test import override_settings
from django.utils import timezone
from mailer.delivery import forward
from mailer.delivery import Relay
from mailer.models import DeliveryAttempt
from mailer.models import MailDeliveryState
from mailer.munge import parse
from mailer.routing import resolve

from .utils import BasicMailerTestCase

RAW = b"""From: "Max Mustermann" <max@outside.example>
To: foobar@club.example
Subject: Hallo
Message-ID: <msg-1@outside.example>
Content-Type: text/plain; charset="utf-8"

Inhalt
"""


class ForwardTestCase(BasicMailerTestCase):
    def forward(self, raw=RAW, message_id="<msg-1@outside.example>"):
        with mock.patch("mailer.delivery.Relay.send") as send_raw:
            deferred = forward(parse(raw), resolve("foobar"), "max@outside.example", message_id)
        return deferred, send_raw

    def test_sends_one_copy_per_target(self):
        deferred, send_raw = self.forward()
        self.assertEqual(deferred, [])
        self.assertEqual(send_raw.call_count, 2)
        self.assertEqual(
            {call.args[1] for call in send_raw.call_args_list},
            {"fritz@foo.com", "paul@foo.com"},
        )

    def test_each_copy_gets_its_own_envelope_sender(self):
        """Bounces are only attributable if the senders differ per recipient."""
        _deferred, send_raw = self.forward()
        senders = {call.args[0] for call in send_raw.call_args_list}
        self.assertEqual(len(senders), 2)
        for sender in senders:
            self.assertTrue(sender.startswith(settings.MAIL_BOUNCE_LOCAL_PART + "+"))

    def test_records_an_attempt_per_recipient(self):
        self.forward()
        self.assertEqual(DeliveryAttempt.objects.count(), 2)
        self.assertTrue(all(a.sent_at is not None for a in DeliveryAttempt.objects.all()))

    def test_retry_does_not_duplicate_delivered_copies(self):
        """Postfix replays the whole message when we defer it."""
        self.forward()
        _deferred, send_raw = self.forward()
        self.assertEqual(send_raw.call_count, 0)
        self.assertEqual(DeliveryAttempt.objects.count(), 2)

    def test_retry_resends_only_the_failed_copy(self):
        def fail_for_paul(envelope_from, recipient, payload):
            if recipient == "paul@foo.com":
                raise OSError("connection refused")

        with mock.patch("mailer.delivery.Relay.send", side_effect=fail_for_paul):
            deferred = forward(
                parse(RAW), resolve("foobar"), "max@outside.example", "<msg-1@outside.example>"
            )
        self.assertEqual(deferred, ["paul@foo.com"])

        _deferred, send_raw = self.forward()
        self.assertEqual(send_raw.call_count, 1)
        self.assertEqual(send_raw.call_args.args[1], "paul@foo.com")

    def test_suspended_addresses_are_skipped(self):
        MailDeliveryState.objects.create(email="paul@foo.com", suspended=True)
        deferred, send_raw = self.forward()
        self.assertEqual(deferred, [])
        self.assertEqual(send_raw.call_count, 1)
        self.assertEqual(send_raw.call_args.args[1], "fritz@foo.com")

    def test_delivery_failure_is_reported_for_retry(self):
        with mock.patch("mailer.delivery.Relay.send", side_effect=OSError("down")):
            deferred = forward(
                parse(RAW), resolve("foobar"), "max@outside.example", "<msg-1@outside.example>"
            )
        self.assertEqual(sorted(deferred), ["fritz@foo.com", "paul@foo.com"])

    def test_forwarded_copy_is_munged(self):
        _deferred, send_raw = self.forward()
        payload = send_raw.call_args.args[2].decode()
        self.assertIn("foobar@{}".format(settings.DOMAIN), payload)
        self.assertIn("Reply-To:", payload)

    def test_distinct_messages_get_distinct_attempts(self):
        self.forward()
        self.forward(message_id="<msg-2@outside.example>")
        self.assertEqual(DeliveryAttempt.objects.count(), 4)


class RelayTestCase(BasicMailerTestCase):
    def test_hands_the_message_to_the_smtp_backend(self):
        with mock.patch("mailer.delivery.get_connection") as get_connection:
            connection = get_connection.return_value
            relay = Relay()
            relay.send("bounce+tok@club.example", "paul@foo.com", b"raw")
            relay.close()
        connection.open.assert_called_once()
        connection.connection.sendmail.assert_called_once_with(
            "bounce+tok@club.example", ["paul@foo.com"], b"raw"
        )
        connection.close.assert_called_once()

    def test_bypasses_the_celery_backend(self):
        """Forwarded copies carry their own envelope sender, which the celery
        backend cannot express, so the SMTP backend is requested explicitly."""
        with mock.patch("mailer.delivery.get_connection") as get_connection:
            Relay().send("bounce+tok@club.example", "paul@foo.com", b"raw")
        self.assertEqual(
            get_connection.call_args.kwargs["backend"],
            "django.core.mail.backends.smtp.EmailBackend",
        )

    def test_one_connection_for_all_copies(self):
        """A list of 200 must not mean 200 connections to the relay."""
        with mock.patch("mailer.delivery.get_connection") as get_connection:
            connection = get_connection.return_value
            forward(parse(RAW), resolve("foobar"), "max@outside.example", "<msg-1@outside.example>")
        get_connection.assert_called_once()
        connection.open.assert_called_once()
        self.assertEqual(connection.connection.sendmail.call_count, 2)
        connection.close.assert_called_once()

    def test_no_connection_when_nothing_is_left_to_send(self):
        with mock.patch("mailer.delivery.get_connection") as get_connection:
            forward(parse(RAW), resolve("foobar"), "max@outside.example", "<msg-1@outside.example>")
            forward(parse(RAW), resolve("foobar"), "max@outside.example", "<msg-1@outside.example>")
        get_connection.assert_called_once()

    def test_connection_is_closed_when_sending_fails(self):
        with mock.patch("mailer.delivery.get_connection") as get_connection:
            connection = get_connection.return_value
            connection.connection.sendmail.side_effect = OSError("down")
            deferred = forward(
                parse(RAW), resolve("foobar"), "max@outside.example", "<msg-1@outside.example>"
            )
        self.assertEqual(len(deferred), 2)
        connection.close.assert_called_once()

    def test_failing_to_close_does_not_defer(self):
        with mock.patch("mailer.delivery.get_connection") as get_connection:
            get_connection.return_value.close.side_effect = SMTPServerDisconnected("gone")
            deferred = forward(
                parse(RAW), resolve("foobar"), "max@outside.example", "<msg-1@outside.example>"
            )
        self.assertEqual(deferred, [])

    def test_closing_an_unused_relay_does_nothing(self):
        with mock.patch("mailer.delivery.get_connection") as get_connection:
            Relay().close()
        get_connection.assert_not_called()


class RelayRefusalTestCase(BasicMailerTestCase):
    """Only a permanent refusal of the address itself counts against it."""

    def refuse(self, error, targets=None):
        def send(envelope_from, recipient, payload):
            if targets is None or recipient in targets:
                raise error(recipient) if callable(error) else error

        with mock.patch("mailer.delivery.Relay.send", side_effect=send) as relay_send:
            deferred = forward(
                parse(RAW), resolve("foobar"), "max@outside.example", "<msg-1@outside.example>"
            )
        return deferred, relay_send

    @staticmethod
    def refused(code, reply):
        return lambda recipient: SMTPRecipientsRefused({recipient: (code, reply)})

    def test_permanently_refused_recipient_is_not_retried(self):
        deferred, _send = self.refuse(self.refused(550, b"5.1.1 no such user"))
        self.assertEqual(deferred, [])

    def test_permanent_refusal_is_recorded_as_a_hard_bounce(self):
        self.refuse(self.refused(550, b"5.1.1 no such user"), targets={"paul@foo.com"})
        state = MailDeliveryState.objects.get()
        self.assertEqual(state.email, "paul@foo.com")
        self.assertEqual(state.hard_bounces, 1)
        self.assertEqual(state.last_bounce_status, "5.1.1")
        self.assertIn("550", state.last_bounce_detail)
        attempt = DeliveryAttempt.objects.get(recipient="paul@foo.com")
        self.assertIsNotNone(attempt.bounced_at)
        self.assertEqual(attempt.bounce_status, "5.1.1")
        self.assertIsNone(attempt.bounced_at and attempt.sent_at)

    def test_refusal_without_enhanced_status(self):
        self.refuse(self.refused(553, b"mailbox name not allowed"), targets={"paul@foo.com"})
        self.assertEqual(MailDeliveryState.objects.get().last_bounce_status, "5.0.0")

    def test_temporary_refusal_is_deferred_not_bounced(self):
        """A relay that rate limits must not suspend the whole list."""
        deferred, send = self.refuse(self.refused(450, b"4.2.1 slow down"))
        self.assertEqual(sorted(deferred), ["fritz@foo.com", "paul@foo.com"])
        self.assertEqual(send.call_count, 2)
        self.assertFalse(MailDeliveryState.objects.exists())
        self.assertFalse(DeliveryAttempt.objects.filter(bounced_at__isnull=False).exists())

    @override_settings(MAIL_HARD_BOUNCE_LIMIT=3)
    def test_repeated_rate_limiting_never_suspends(self):
        for number in range(5):
            with mock.patch(
                "mailer.delivery.Relay.send",
                side_effect=SMTPRecipientsRefused({"x": (451, b"4.7.1 rate limited")}),
            ):
                forward(
                    parse(RAW), resolve("foobar"), "max@outside.example", "<m{}@x>".format(number)
                )
        self.assertFalse(MailDeliveryState.objects.filter(suspended=True).exists())

    def test_service_closing_stops_the_remaining_copies(self):
        """421 means the relay is going away; the rest wait for the retry."""
        deferred, send = self.refuse(self.refused(421, b"4.7.0 too many messages"))
        self.assertEqual(sorted(deferred), ["fritz@foo.com", "paul@foo.com"])
        self.assertEqual(send.call_count, 1)
        self.assertFalse(MailDeliveryState.objects.exists())

    def test_sender_refusal_is_deferred_not_bounced(self):
        """The relay refusing our own envelope sender says nothing about the target."""
        deferred, send = self.refuse(SMTPSenderRefused(550, b"5.7.1 bad sender", "bounce@x"))
        self.assertEqual(sorted(deferred), ["fritz@foo.com", "paul@foo.com"])
        self.assertEqual(send.call_count, 1)
        self.assertFalse(MailDeliveryState.objects.exists())
        self.assertFalse(DeliveryAttempt.objects.filter(bounced_at__isnull=False).exists())

    def test_data_error_is_deferred_not_bounced(self):
        deferred, send = self.refuse(SMTPDataError(552, b"5.3.4 message too large"))
        self.assertEqual(sorted(deferred), ["fritz@foo.com", "paul@foo.com"])
        self.assertEqual(send.call_count, 2)
        self.assertFalse(MailDeliveryState.objects.exists())

    def test_data_error_421_stops_the_remaining_copies(self):
        deferred, send = self.refuse(SMTPDataError(421, b"4.4.2 closing"))
        self.assertEqual(len(deferred), 2)
        self.assertEqual(send.call_count, 1)

    def test_connection_failure_is_still_a_deferral(self):
        deferred, send = self.refuse(OSError("connection reset"))
        self.assertEqual(sorted(deferred), ["fritz@foo.com", "paul@foo.com"])
        self.assertEqual(send.call_count, 1)

    def test_refused_copy_is_not_retried_but_the_deferred_one_is(self):
        def send(envelope_from, recipient, payload):
            raise SMTPRecipientsRefused(
                {recipient: (550, b"gone") if recipient == "paul@foo.com" else (450, b"later")}
            )

        with mock.patch("mailer.delivery.Relay.send", side_effect=send):
            forward(parse(RAW), resolve("foobar"), "max@outside.example", "<msg-1@outside.example>")
        with mock.patch("mailer.delivery.Relay.send") as retry:
            deferred = forward(
                parse(RAW), resolve("foobar"), "max@outside.example", "<msg-1@outside.example>"
            )
        self.assertEqual(deferred, [])
        self.assertEqual([call.args[1] for call in retry.call_args_list], ["fritz@foo.com"])


class DuplicateWindowTestCase(BasicMailerTestCase):
    """Message-IDs are sender controlled, so suppression has to expire."""

    def deliver(self):
        with mock.patch("mailer.delivery.Relay.send") as send_raw:
            forward(parse(RAW), resolve("foobar"), "max@outside.example", "<msg-1@outside.example>")
        return send_raw

    def test_repeat_inside_the_window_is_suppressed(self):
        self.deliver()
        self.assertEqual(self.deliver().call_count, 0)

    @override_settings(MAIL_DUPLICATE_WINDOW_DAYS=7)
    def test_repeat_after_the_window_is_delivered_again(self):
        self.deliver()
        DeliveryAttempt.objects.update(sent_at=timezone.now() - timedelta(days=8))
        self.assertEqual(self.deliver().call_count, 2)

    @override_settings(MAIL_DUPLICATE_WINDOW_DAYS=7)
    def test_just_inside_the_window_is_still_suppressed(self):
        self.deliver()
        DeliveryAttempt.objects.update(sent_at=timezone.now() - timedelta(days=6))
        self.assertEqual(self.deliver().call_count, 0)
