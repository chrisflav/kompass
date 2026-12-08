import asyncio
import threading
import uuid
from unittest import mock

from asgiref.sync import async_to_sync
from asgiref.sync import sync_to_async
from django.conf import settings
from django.contrib.auth.models import User
from django.core.cache.backends.locmem import LocMemCache
from django.test import override_settings
from django.test import SimpleTestCase
from mailer.lmtp import _check_recipient
from mailer.lmtp import _deliver
from mailer.lmtp import _in_thread
from mailer.lmtp import _with_connection
from mailer.lmtp import RouterHandler
from mailer.models import DeliveryAttempt
from mailer.models import EmailAddress
from mailer.models import MailDeliveryState
from members.models import Group

from .utils import BasicMailerTestCase

RAW = b"""From: "Max Mustermann" <max@outside.example>
To: foobar@club.example
Subject: Hallo
Message-ID: <msg-1@outside.example>
Content-Type: text/plain; charset="utf-8"

Inhalt
"""


def _on_test_thread(work):
    """Run handler work where the test's transaction is.

    The server runs each piece of work in a thread of its own, whose database
    connection would not see the test data.
    """
    return sync_to_async(_with_connection)(work)


def _give_fritz_a_login(testcase):
    """``fritz.wulter@`` becomes a personal address with a single target."""
    testcase.fritz.user = User.objects.create(username="fritz.wulter")
    testcase.fritz.save()


@override_settings(DOMAIN="club.example")
class CheckRecipientTestCase(BasicMailerTestCase):
    def test_known_list_address_is_accepted(self):
        self.assertTrue(
            _check_recipient("foobar@club.example", "max@outside.example").startswith("250")
        )

    def test_unknown_address_is_rejected_permanently(self):
        reply = _check_recipient("nobody@club.example", "max@outside.example")
        self.assertTrue(reply.startswith("550"))

    def test_personal_address_is_accepted(self):
        user = User.objects.create(username="fritz.wulter")
        self.fritz.user = user
        self.fritz.save()
        self.assertTrue(
            _check_recipient("fritz.wulter@club.example", "x@y.example").startswith("250")
        )

    def test_bounce_address_is_accepted(self):
        reply = _check_recipient("{}+tok@club.example".format(settings.MAIL_BOUNCE_LOCAL_PART), "")
        self.assertTrue(reply.startswith("250"))

    def test_bounce_address_without_token_is_rejected(self):
        reply = _check_recipient("{}@club.example".format(settings.MAIL_BOUNCE_LOCAL_PART), "")
        self.assertTrue(reply.startswith("550"))

    @override_settings(ALLOWED_EMAIL_DOMAINS_FOR_INVITE_AS_USER=["inside.org"])
    def test_restricted_address_leaves_the_sender_to_data(self):
        """Refused here, a forged sender would get the bounce (L11)."""
        self.em.internal_only = True
        self.em.save()
        reply = _check_recipient("foobar@club.example", "stranger@elsewhere.com")
        self.assertTrue(reply.startswith("250"), reply)

    def test_reserved_personal_address_is_rejected(self):
        """A login named like an operator address does not receive its mail (L10)."""
        self.fritz.user = User.objects.create(username="postmaster")
        self.fritz.save()
        reply = _check_recipient("postmaster@club.example", "x@y.example")
        self.assertTrue(reply.startswith("550"), reply)

    def test_plus_detail_resolves_to_the_base_address(self):
        """recipient_delimiter used to be handled by the MTA; it is ours now."""
        reply = _check_recipient("foobar+github@club.example", "max@outside.example")
        self.assertTrue(reply.startswith("250"), reply)

    def test_plus_detail_on_a_personal_address(self):
        user = User.objects.create(username="fritz.wulter")
        self.fritz.user = user
        self.fritz.save()
        reply = _check_recipient("fritz.wulter+news@club.example", "x@y.example")
        self.assertTrue(reply.startswith("250"), reply)

    def test_foreign_domain_is_refused(self):
        """This endpoint forwards under a From we sign, so it is not an open relay."""
        reply = _check_recipient("foobar@somewhere-else.example", "max@outside.example")
        self.assertTrue(reply.startswith("550"), reply)

    def test_bare_local_part_is_still_accepted(self):
        self.assertTrue(_check_recipient("foobar", "max@outside.example").startswith("250"))

    def test_mixed_case_bounce_token_is_preserved(self):
        """secrets.token_urlsafe is mixed case and the lookup is exact."""
        attempt = DeliveryAttempt.objects.create(
            token="AbCdEf123",
            message_id="<m@x.example>",
            address="foobar@club.example",
            recipient="paul@foo.com",
        )
        report = b"""From: MAILER-DAEMON@club.example
Subject: failed
Content-Type: multipart/report; report-type=delivery-status; boundary="B"

--B
Content-Type: message/delivery-status

Action: failed
Status: 5.1.1

--B--
"""
        with mock.patch("mailer.lmtp.close_old_connections"):
            reply = _deliver("bounce+AbCdEf123@club.example", "", report)
        self.assertTrue(reply.startswith("250"), reply)
        attempt.refresh_from_db()
        self.assertIsNotNone(attempt.bounced_at)

    def test_database_failure_defers_instead_of_losing_mail(self):
        """The old sieve silently kept the mail in an unread mailbox instead."""
        with mock.patch("mailer.lmtp._classify", side_effect=RuntimeError("db down")):
            reply = _check_recipient("foobar@club.example", "max@outside.example")
        self.assertTrue(reply.startswith("451"))


@override_settings(DOMAIN="club.example")
class DeliverTestCase(BasicMailerTestCase):
    def deliver(self, raw=RAW, address="foobar@club.example", sender="max@outside.example"):
        with mock.patch("mailer.delivery.Relay.send") as send_raw:
            reply = _deliver(address, sender, raw)
        return reply, send_raw

    def test_successful_forward(self):
        reply, send_raw = self.deliver()
        self.assertTrue(reply.startswith("250"))
        self.assertEqual(send_raw.call_count, 2)

    def test_send_failure_defers_for_retry(self):
        with mock.patch("mailer.delivery.Relay.send", side_effect=OSError("down")):
            reply = _deliver("foobar@club.example", "max@outside.example", RAW)
        self.assertTrue(reply.startswith("451"))

    def test_loop_is_dropped(self):
        """Accepted rather than refused: a bounce would only feed the loop."""
        raw = RAW.replace(
            b"Subject:", "X-Loop: foobar@{}\nSubject:".format(settings.DOMAIN).encode()
        )
        reply, send_raw = self.deliver(raw)
        self.assertTrue(reply.startswith("250"), reply)
        self.assertIn("dropped", reply)
        self.assertEqual(send_raw.call_count, 0)

    def test_line_break_in_the_author_name_is_forwarded_not_deferred(self):
        """L9: reading the From used to raise, and the MTA retried until it gave up."""
        raw = RAW.replace(b'"Max Mustermann"', b"=?utf-8?q?Max=0D=0AMustermann?=")
        reply, send_raw = self.deliver(raw)
        self.assertTrue(reply.startswith("250"), reply)
        self.assertEqual(send_raw.call_count, 2)
        self.assertIn(b"Max Mustermann via Kompass", send_raw.call_args.args[2])

    def single_target_address(self, name):
        """A role address like ``info@`` that forwards to one person."""
        address = EmailAddress.objects.create(name=name)
        address.to_members.add(self.paul)
        return "{}@club.example".format(name)

    def our_copy(self, message_id="<msg-0@club.example>"):
        """Record that copies of ``message_id`` went out to the list."""
        DeliveryAttempt.objects.create(
            token=uuid.uuid4().hex,
            message_id=message_id,
            address="foobar@club.example",
            recipient="fritz@foo.com",
        )
        return message_id

    def assertDropped(self, reply, send_raw):
        self.assertTrue(reply.startswith("250"), reply)
        self.assertIn("dropped", reply)
        self.assertEqual(send_raw.call_count, 0)

    def test_auto_reply_to_a_list_is_dropped(self):
        reply, send_raw = self.deliver(
            RAW.replace(b"Subject:", b"Auto-Submitted: Auto-Replied\nSubject:")
        )
        self.assertDropped(reply, send_raw)
        self.assertFalse(DeliveryAttempt.objects.exists())

    def test_vacation_reply_to_our_copy_is_dropped(self):
        """Vacation responders that set no Auto-Submitted answer with their own markers."""
        copy = self.our_copy().encode()
        for number, headers in enumerate(
            (
                b"Precedence: bulk\nIn-Reply-To: " + copy,
                b"Precedence: junk\nReferences: <other@x.example> " + copy,
                b"X-Autoreply: yes\nIn-Reply-To: " + copy,
                b"X-Autorespond: Abwesend\nReferences: " + copy + b" <later@x.example>",
            )
        ):
            with self.subTest(headers=headers):
                raw = RAW.replace(b"Subject:", headers + b"\nSubject:").replace(
                    b"msg-1", "msg-v{}".format(number).encode()
                )
                self.assertDropped(*self.deliver(raw))

    def test_human_reply_to_our_copy_is_forwarded(self):
        copy = self.our_copy().encode()
        reply, send_raw = self.deliver(
            RAW.replace(b"Subject:", b"In-Reply-To: " + copy + b"\nSubject:")
        )
        self.assertTrue(reply.startswith("250 2.0.0 Forwarded"), reply)
        self.assertEqual(send_raw.call_count, 2)

    def test_bulk_mail_not_answering_our_copy_is_forwarded(self):
        """Precedence: bulk alone is a newsletter, not an answer."""
        self.our_copy()
        raw = RAW.replace(
            b"Subject:", b"Precedence: bulk\nIn-Reply-To: <msg-x@else.example>\nSubject:"
        )
        reply, send_raw = self.deliver(raw)
        self.assertTrue(reply.startswith("250 2.0.0 Forwarded"), reply)

    def test_newsletter_to_a_role_address_is_forwarded(self):
        """A DAV/JDAV newsletter to info@ is mail the section wants."""
        address = self.single_target_address("info")
        raw = RAW.replace(
            b"Subject:",
            b"Precedence: bulk\nList-Id: <newsletter.jdav.example>\n"
            b"List-Unsubscribe: <mailto:leave@jdav.example>\nSubject:",
        )
        reply, send_raw = self.deliver(raw, address=address, sender="news@jdav.example")
        self.assertTrue(reply.startswith("250 2.0.0 Forwarded"), reply)
        self.assertEqual(send_raw.call_count, 1)

    def test_password_reset_to_a_role_address_is_forwarded(self):
        address = self.single_target_address("vorstand")
        raw = RAW.replace(b"Subject:", b"Auto-Submitted: auto-generated\nSubject:")
        reply, send_raw = self.deliver(raw, address=address, sender="noreply@bank.example")
        self.assertTrue(reply.startswith("250 2.0.0 Forwarded"), reply)
        self.assertEqual(send_raw.call_count, 1)

    def test_auto_reply_to_a_single_target_address_is_forwarded(self):
        """Nobody else gets it, so it cannot set off a storm of replies."""
        address = self.single_target_address("dmarc")
        raw = RAW.replace(b"Subject:", b"Auto-Submitted: auto-replied\nSubject:")
        reply, send_raw = self.deliver(raw, address=address)
        self.assertTrue(reply.startswith("250 2.0.0 Forwarded"), reply)
        self.assertEqual(send_raw.call_count, 1)

    def test_notification_to_a_list_is_forwarded(self):
        raw = RAW.replace(b"Subject:", b"Auto-Submitted: auto-generated\nSubject:")
        reply, send_raw = self.deliver(raw)
        self.assertTrue(reply.startswith("250 2.0.0 Forwarded"), reply)
        self.assertEqual(send_raw.call_count, 2)

    def test_external_list_post_to_a_section_address_is_forwarded(self):
        """A section address subscribed to another mailing list receives its posts."""
        copy = self.our_copy().encode()
        raw = RAW.replace(
            b"Subject:",
            b"Precedence: bulk\nList-Id: <touren.alpenverein.example>\n"
            b"In-Reply-To: " + copy + b"\nSubject:",
        )
        reply, send_raw = self.deliver(raw, sender="touren-bounces@alpenverein.example")
        self.assertTrue(reply.startswith("250 2.0.0 Forwarded"), reply)
        self.assertEqual(send_raw.call_count, 2)
        payload = send_raw.call_args.args[2].decode()
        self.assertIn("List-Id: <foobar.club.example>", payload)
        self.assertNotIn("touren.alpenverein", payload)

    def test_copy_of_another_of_our_lists_is_forwarded(self):
        """A list may have another of our lists among its targets."""
        raw = RAW.replace(
            b"Subject:", b"List-Id: <vorstand.club.example>\nPrecedence: list\nSubject:"
        )
        reply, send_raw = self.deliver(raw)
        self.assertTrue(reply.startswith("250"), reply)
        self.assertEqual(send_raw.call_count, 2)
        payload = send_raw.call_args.args[2].decode()
        self.assertIn("List-Id: <foobar.club.example>", payload)

    def test_auto_submitted_no_is_forwarded(self):
        reply, send_raw = self.deliver(RAW.replace(b"Subject:", b"Auto-Submitted: no\nSubject:"))
        self.assertTrue(reply.startswith("250"), reply)
        self.assertEqual(send_raw.call_count, 2)

    def test_auto_reply_to_a_personal_address_is_forwarded(self):
        """One person's out of office reply to another is mail like any other."""
        _give_fritz_a_login(self)
        raw = RAW.replace(b"Subject:", b"Auto-Submitted: auto-replied\nSubject:")
        reply, send_raw = self.deliver(raw, address="fritz.wulter@club.example")
        self.assertTrue(reply.startswith("250"), reply)
        self.assertEqual(send_raw.call_count, 1)

    def test_list_copies_carry_list_headers(self):
        _reply, send_raw = self.deliver()
        payload = send_raw.call_args.args[2].decode()
        self.assertIn("List-Id: <foobar.club.example>", payload)
        self.assertIn("List-Post: <mailto:foobar@club.example>", payload)
        self.assertIn("Precedence: list", payload)

    def test_restricted_list_copies_say_list_post_no(self):
        """RFC 2369: only some senders may post, so no posting address is offered."""
        self.em.internal_only = True
        self.em.save()
        with mock.patch("mailer.lmtp.routing.sender_allowed", return_value=(True, "")):
            _reply, send_raw = self.deliver()
        payload = send_raw.call_args.args[2].decode()
        self.assertIn("List-Post: NO", payload)
        self.assertIn("List-Id: <foobar.club.example>", payload)

    def test_personal_copies_carry_no_list_headers(self):
        _give_fritz_a_login(self)
        _reply, send_raw = self.deliver(address="fritz.wulter@club.example")
        payload = send_raw.call_args.args[2].decode()
        self.assertNotIn("List-Id", payload)
        self.assertNotIn("Precedence", payload)

    def test_auto_reply_to_a_bounce_address_is_not_a_bounce(self):
        """An out of office reply to the envelope sender must not hide the real report."""
        attempt = DeliveryAttempt.objects.create(
            token="tok",
            message_id="<m@outside.example>",
            address="foobar@club.example",
            recipient="paul@foo.com",
        )
        raw = b"From: paul@foo.com\nAuto-Submitted: auto-replied\nSubject: Urlaub\n\nBin weg.\n"
        reply, send_raw = self.deliver(
            raw, address="{}+tok@club.example".format(settings.MAIL_BOUNCE_LOCAL_PART), sender=""
        )
        self.assertTrue(reply.startswith("250"), reply)
        self.assertEqual(send_raw.call_count, 0)
        attempt.refresh_from_db()
        self.assertIsNone(attempt.bounced_at)
        self.assertFalse(MailDeliveryState.objects.exists())

    def test_message_without_message_id_is_still_idempotent(self):
        raw = RAW.replace(b"Message-ID: <msg-1@outside.example>\n", b"")
        reply, _send_raw = self.deliver(raw)
        self.assertTrue(reply.startswith("250"))
        self.assertEqual(DeliveryAttempt.objects.count(), 2)

    def test_redelivery_without_message_id_does_not_duplicate(self):
        """The key is derived from the content, so the same bytes replay safely."""
        raw = RAW.replace(b"Message-ID: <msg-1@outside.example>\n", b"")
        self.deliver(raw)
        _reply, send_raw = self.deliver(raw)
        self.assertEqual(send_raw.call_count, 0)
        self.assertEqual(DeliveryAttempt.objects.count(), 2)

    def test_different_content_without_message_id_is_a_new_message(self):
        raw = RAW.replace(b"Message-ID: <msg-1@outside.example>\n", b"")
        self.deliver(raw)
        self.deliver(raw.replace(b"Inhalt", b"Anderer Inhalt"))
        self.assertEqual(DeliveryAttempt.objects.count(), 4)

    def test_overlong_message_id_is_truncated_to_fit(self):
        raw = RAW.replace(b"<msg-1@outside.example>", b"<" + b"x" * 400 + b"@outside.example>")
        reply, _send_raw = self.deliver(raw)
        self.assertTrue(reply.startswith("250"), reply)
        self.assertTrue(all(len(a.message_id) <= 255 for a in DeliveryAttempt.objects.all()))

    def test_unknown_recipient_at_data_time(self):
        reply, _send_raw = self.deliver(address="nobody@club.example")
        self.assertTrue(reply.startswith("550"))

    def test_bounce_is_recorded_not_forwarded(self):
        attempt = DeliveryAttempt.objects.create(
            token="tok",
            message_id="<m@outside.example>",
            address="foobar@club.example",
            recipient="paul@foo.com",
        )
        report = b"""From: MAILER-DAEMON@club.example
To: bounce+tok@club.example
Subject: failed
Content-Type: multipart/report; report-type=delivery-status; boundary="B"

--B
Content-Type: message/delivery-status

Final-Recipient: rfc822; paul@foo.com
Action: failed
Status: 5.1.1

--B--
"""
        reply, send_raw = self.deliver(
            report, address="{}+tok@club.example".format(settings.MAIL_BOUNCE_LOCAL_PART), sender=""
        )
        self.assertTrue(reply.startswith("250"))
        self.assertEqual(send_raw.call_count, 0)
        attempt.refresh_from_db()
        self.assertIsNotNone(attempt.bounced_at)
        self.assertEqual(MailDeliveryState.objects.get(email="paul@foo.com").hard_bounces, 1)

    def test_personal_route_is_forwarded_the_same_way(self):
        user = User.objects.create(username="fritz.wulter")
        self.fritz.user = user
        self.fritz.save()

        reply, send_raw = self.deliver(address="fritz.wulter@club.example")
        self.assertTrue(reply.startswith("250"))
        self.assertEqual(send_raw.call_count, 1)
        self.assertEqual(send_raw.call_args.args[1], "fritz@foo.com")
        payload = send_raw.call_args.args[2].decode()
        self.assertIn("fritz.wulter@{}".format(settings.DOMAIN), payload)


SPOOFED = b"""From: "Vorsitz" <vorsitz@foo.com>
To: foobar@club.example
Subject: Dringend
Message-ID: <spoof-1@evil.example>

Bitte sofort ueberweisen.
"""

AUTHENTICATED = (
    b"Authentication-Results: mx.club.example; spf=pass smtp.mailfrom=vorsitz@foo.com\n" + SPOOFED
)


@override_settings(DOMAIN="club.example", MAIL_AUTHSERV_ID="mx.club.example")
class RestrictedListTestCase(BasicMailerTestCase):
    """H3: a restricted list must not trust the claimed envelope sender."""

    def setUp(self):
        super().setUp()
        self.board = Group.objects.create(name="Board")
        self.em.allowed_senders.add(self.board)
        self.paul.alternative_email = "vorsitz@foo.com"
        self.paul.save()
        self.paul.group.add(self.board)

    def deliver(self, raw, sender="vorsitz@foo.com"):
        with mock.patch("mailer.delivery.Relay.send") as send_raw:
            reply = _deliver("foobar@club.example", sender, raw)
        return reply, send_raw

    def test_spoofed_envelope_passes_rcpt_but_is_dropped_at_data(self):
        """Not refused: the bounce would go to the forged sender (L11)."""
        self.assertTrue(
            _check_recipient("foobar@club.example", "vorsitz@foo.com").startswith("250")
        )
        reply, send_raw = self.deliver(SPOOFED)
        self.assertTrue(reply.startswith("250"), reply)
        self.assertIn("dropped", reply)
        self.assertEqual(send_raw.call_count, 0)
        self.assertFalse(DeliveryAttempt.objects.exists())

    def test_forged_authentication_results_are_ignored(self):
        raw = b"Authentication-Results: evil.example; spf=pass smtp.mailfrom=vorsitz@foo.com\n"
        reply, send_raw = self.deliver(raw + SPOOFED)
        self.assertIn("dropped", reply)
        self.assertEqual(send_raw.call_count, 0)

    def test_verified_sender_outside_the_groups_is_refused(self):
        """Whose own MTA was verified gets the bounce, which then reaches the right person."""
        raw = (
            b"Authentication-Results: mx.club.example; spf=pass smtp.mailfrom=other@foo.com\n"
            + SPOOFED.replace(b"<vorsitz@foo.com>", b"<other@foo.com>")
        )
        reply, send_raw = self.deliver(raw, sender="other@foo.com")
        self.assertTrue(reply.startswith("550 5.7.1"), reply)
        self.assertIn("allowed group", reply)
        self.assertEqual(send_raw.call_count, 0)

    def test_unreadable_from_does_not_authenticate(self):
        raw = AUTHENTICATED.replace(b'"Vorsitz"', b"=?utf-8?q?Vor=0Asitz?=")
        reply, send_raw = self.deliver(raw)
        self.assertTrue(reply.startswith("550 5.7.1"), reply)
        self.assertEqual(send_raw.call_count, 0)

    def test_dkim_alone_does_not_make_the_envelope_bounceable(self):
        """A replayed signed message may carry anybody's envelope sender."""
        raw = (
            b"Authentication-Results: mx.club.example; dkim=pass header.d=foo.com\n"
            + SPOOFED.replace(b"<vorsitz@foo.com>", b"<other@foo.com>")
        )
        reply, _send_raw = self.deliver(raw, sender="other@foo.com")
        self.assertIn("dropped", reply)

    def test_authenticated_member_is_forwarded(self):
        reply, send_raw = self.deliver(AUTHENTICATED)
        self.assertTrue(reply.startswith("250"), reply)
        self.assertEqual(send_raw.call_count, 2)

    def test_header_from_differing_from_a_verified_envelope_is_refused(self):
        raw = AUTHENTICATED.replace(b"<vorsitz@foo.com>", b"<praesident@foo.com>")
        reply, send_raw = self.deliver(raw)
        self.assertTrue(reply.startswith("550"), reply)
        self.assertIn("match", reply)
        self.assertEqual(send_raw.call_count, 0)

    def test_null_sender_is_refused_at_rcpt(self):
        """The model default for email is empty, which MAIL FROM:<> used to match."""
        self.fritz.email = ""
        self.fritz.save()
        self.fritz.group.add(self.board)
        reply = _check_recipient("foobar@club.example", "")
        self.assertTrue(reply.startswith("550"), reply)

    def test_null_sender_is_refused_at_data(self):
        reply, send_raw = self.deliver(SPOOFED, sender="")
        self.assertTrue(reply.startswith("550"), reply)
        self.assertEqual(send_raw.call_count, 0)

    @mock.patch("mailer.lmtp._in_thread", _on_test_thread)
    def test_handler_drops_the_spoofed_message(self):
        handler = RouterHandler()
        envelope = Envelope(mail_from="vorsitz@foo.com", content=SPOOFED)
        with mock.patch("mailer.lmtp.close_old_connections"):
            async_to_sync(handler.handle_RCPT)(None, None, envelope, "foobar@club.example", [])
            with mock.patch("mailer.delivery.Relay.send") as send_raw:
                reply = async_to_sync(handler.handle_DATA)(None, None, envelope)
        self.assertIn("dropped", reply)
        self.assertEqual(send_raw.call_count, 0)


class WithConnectionTestCase(SimpleTestCase):
    """The wrapper owns connection lifecycle so the routing code does not."""

    def test_returns_the_result(self):
        with mock.patch("mailer.lmtp.close_old_connections"):
            self.assertEqual(_with_connection(lambda: 42), 42)

    def test_refreshes_the_connection_around_the_work(self):
        with mock.patch("mailer.lmtp.close_old_connections") as close:
            _with_connection(lambda: None)
        self.assertEqual(close.call_count, 2)

    def test_refreshes_even_when_the_work_raises(self):
        with mock.patch("mailer.lmtp.close_old_connections") as close:
            with self.assertRaises(ValueError):
                _with_connection(mock.Mock(side_effect=ValueError("boom")))
        self.assertEqual(close.call_count, 2)


class Envelope:
    def __init__(self, mail_from="max@outside.example", content=RAW):
        self.mail_from = mail_from
        self.rcpt_tos = []
        self.content = content
        self.original_content = content


@override_settings(DOMAIN="club.example")
@mock.patch("mailer.lmtp._in_thread", _on_test_thread)
class HandlerTestCase(BasicMailerTestCase):
    """The aiosmtpd entry points, exercised the way the server calls them."""

    def setUp(self):
        super().setUp()
        self.handler = RouterHandler()

    def rcpt(self, address, envelope=None):
        envelope = envelope or Envelope()
        with mock.patch("mailer.lmtp.close_old_connections"):
            reply = async_to_sync(self.handler.handle_RCPT)(None, None, envelope, address, [])
        return reply, envelope

    def data(self, envelope):
        with mock.patch("mailer.lmtp.close_old_connections"):
            with mock.patch("mailer.delivery.Relay.send") as send_raw:
                reply = async_to_sync(self.handler.handle_DATA)(None, None, envelope)
        return reply, send_raw

    def test_accepted_recipient_is_recorded_on_the_envelope(self):
        reply, envelope = self.rcpt("foobar@club.example")
        self.assertTrue(reply.startswith("250"))
        self.assertEqual(envelope.rcpt_tos, ["foobar@club.example"])

    def test_second_recipient_in_one_transaction_is_deferred(self):
        """aiosmtpd sends one DATA reply, so one recipient per transaction."""
        _reply, envelope = self.rcpt("foobar@club.example")
        with mock.patch("mailer.lmtp.close_old_connections"):
            reply = async_to_sync(self.handler.handle_RCPT)(
                None, None, envelope, "christian@club.example", []
            )
        self.assertTrue(reply.startswith("452"), reply)
        self.assertEqual(envelope.rcpt_tos, ["foobar@club.example"])

    def test_rejected_recipient_is_not_recorded(self):
        reply, envelope = self.rcpt("nobody@club.example")
        self.assertTrue(reply.startswith("550"))
        self.assertEqual(envelope.rcpt_tos, [])

    def test_data_forwards_accepted_recipients(self):
        _reply, envelope = self.rcpt("foobar@club.example")
        reply, send_raw = self.data(envelope)
        self.assertTrue(reply.startswith("250"))
        self.assertEqual(send_raw.call_count, 2)

    def test_data_without_recipients(self):
        reply, _send_raw = self.data(Envelope())
        self.assertTrue(reply.startswith("250"))

    def test_data_reports_the_failing_recipient(self):
        _reply, envelope = self.rcpt("foobar@club.example")
        with mock.patch("mailer.lmtp.close_old_connections"):
            with mock.patch("mailer.delivery.Relay.send", side_effect=OSError("down")):
                reply = async_to_sync(self.handler.handle_DATA)(None, None, envelope)
        self.assertTrue(reply.startswith("451"))

    def test_unexpected_error_defers_rather_than_losing_the_mail(self):
        _reply, envelope = self.rcpt("foobar@club.example")
        with mock.patch("mailer.lmtp.close_old_connections"):
            with mock.patch("mailer.lmtp._deliver", side_effect=RuntimeError("boom")):
                reply = async_to_sync(self.handler.handle_DATA)(None, None, envelope)
        self.assertTrue(reply.startswith("451"))

    def test_falls_back_to_decoded_content(self):
        envelope = Envelope()
        envelope.original_content = None
        _reply, envelope = self.rcpt("foobar@club.example", envelope)
        reply, send_raw = self.data(envelope)
        self.assertTrue(reply.startswith("250"))
        self.assertEqual(send_raw.call_count, 2)


class InThreadTestCase(SimpleTestCase):
    """One slow transaction must not hold up every other LMTP session."""

    def test_work_of_two_sessions_runs_at_the_same_time(self):
        # Both pieces of work wait for each other, which only finishes if they
        # run in parallel; serialised, the barrier times out and breaks.
        barrier = threading.Barrier(2, timeout=5)

        async def both():
            return await asyncio.gather(_in_thread(barrier.wait), _in_thread(barrier.wait))

        with mock.patch("mailer.lmtp.close_old_connections"):
            self.assertEqual(sorted(async_to_sync(both)()), [0, 1])


@override_settings(DOMAIN="club.example", MAIL_MAX_LIST_MESSAGE_SIZE=len(RAW) - 1)
class ListSizeLimitTestCase(BasicMailerTestCase):
    """Every byte sent to a list goes out once per target."""

    def deliver(self, address="foobar@club.example", raw=RAW):
        with mock.patch("mailer.delivery.Relay.send") as send:
            reply = _deliver(address, "max@outside.example", raw)
        return reply, send

    def test_oversized_message_to_a_list_is_refused(self):
        reply, send = self.deliver()
        self.assertTrue(reply.startswith("552"), reply)
        self.assertEqual(send.call_count, 0)
        self.assertFalse(DeliveryAttempt.objects.exists())

    def test_message_within_the_limit_is_forwarded(self):
        with override_settings(MAIL_MAX_LIST_MESSAGE_SIZE=len(RAW)):
            reply, send = self.deliver()
        self.assertTrue(reply.startswith("250"), reply)
        self.assertEqual(send.call_count, 2)

    def test_personal_address_keeps_the_general_limit(self):
        _give_fritz_a_login(self)
        reply, send = self.deliver(address="fritz.wulter@club.example")
        self.assertTrue(reply.startswith("250"), reply)
        self.assertEqual(send.call_count, 1)

    def test_bounce_reports_are_not_affected(self):
        reply, _send = self.deliver(address="bounce+unknown@club.example")
        self.assertTrue(reply.startswith("250"), reply)


@override_settings(DOMAIN="club.example")
class RateLimitTestCase(BasicMailerTestCase):
    """Bursts are deferred, so the MTA delivers them later instead of us at once."""

    def setUp(self):
        super().setUp()
        # A cache of its own: the shared one counts across tests and processes.
        patcher = mock.patch("mailer.ratelimit.cache", LocMemCache(str(uuid.uuid4()), {}))
        patcher.start()
        self.addCleanup(patcher.stop)

    def deliver(self, sender="max@outside.example", address="foobar@club.example", number=0):
        raw = RAW.replace(b"<msg-1@", "<msg-{}@".format(number).encode())
        with mock.patch("mailer.delivery.Relay.send") as send:
            reply = _deliver(address, sender, raw)
        return reply, send

    @override_settings(MAIL_SENDER_COPIES_PER_HOUR=4, MAIL_ADDRESS_COPIES_PER_HOUR=0)
    def test_sender_is_deferred_once_over_its_limit(self):
        for number in range(2):
            reply, _send = self.deliver(number=number)
            self.assertTrue(reply.startswith("250"), reply)
        self.assertTrue(
            _check_recipient("foobar@club.example", "max@outside.example").startswith("450")
        )
        reply, send = self.deliver(number=2)
        self.assertTrue(reply.startswith("450"), reply)
        self.assertEqual(send.call_count, 0)
        # Others still get through.
        self.assertTrue(
            _check_recipient("foobar@club.example", "other@outside.example").startswith("250")
        )
        reply, _send = self.deliver(sender="other@outside.example", number=3)
        self.assertTrue(reply.startswith("250"), reply)

    @override_settings(MAIL_SENDER_COPIES_PER_HOUR=0, MAIL_ADDRESS_COPIES_PER_HOUR=4)
    def test_changing_the_sender_does_not_escape_the_address_limit(self):
        for number in range(2):
            reply, _send = self.deliver(sender="a{}@outside.example".format(number), number=number)
            self.assertTrue(reply.startswith("250"), reply)
        reply, _send = self.deliver(sender="new@outside.example", number=2)
        self.assertTrue(reply.startswith("450"), reply)
        # Another address has its own count.
        _give_fritz_a_login(self)
        reply, _send = self.deliver(address="fritz.wulter@club.example", number=3)
        self.assertTrue(reply.startswith("250"), reply)

    @override_settings(MAIL_SENDER_COPIES_PER_HOUR=1, MAIL_ADDRESS_COPIES_PER_HOUR=1)
    def test_first_message_passes_even_when_the_list_is_larger_than_the_limit(self):
        reply, send = self.deliver()
        self.assertTrue(reply.startswith("250"), reply)
        self.assertEqual(send.call_count, 2)
        reply, _send = self.deliver(number=1)
        self.assertTrue(reply.startswith("450"), reply)

    @override_settings(MAIL_SENDER_COPIES_PER_HOUR=4, MAIL_ADDRESS_COPIES_PER_HOUR=0)
    def test_null_senders_share_one_count(self):
        for number in range(2):
            reply, _send = self.deliver(sender="", number=number)
            self.assertTrue(reply.startswith("250"), reply)
        reply, _send = self.deliver(sender="", number=2)
        self.assertTrue(reply.startswith("450"), reply)

    @override_settings(MAIL_SENDER_COPIES_PER_HOUR=4, MAIL_ADDRESS_COPIES_PER_HOUR=0)
    def test_count_lost_from_the_cache_starts_again(self):
        with mock.patch("mailer.ratelimit.cache.incr", side_effect=ValueError):
            reply, _send = self.deliver()
        self.assertTrue(reply.startswith("250"), reply)
        reply, _send = self.deliver(number=1)
        self.assertTrue(reply.startswith("250"), reply)
        reply, _send = self.deliver(number=2)
        self.assertTrue(reply.startswith("450"), reply)

    @override_settings(MAIL_SENDER_COPIES_PER_HOUR=4, MAIL_ADDRESS_COPIES_PER_HOUR=0)
    def test_only_copies_actually_sent_are_counted(self):
        """#662: a retry whose copies all went out before sends, and counts, nothing."""
        for _retry in range(3):
            reply, _send = self.deliver()
            self.assertTrue(reply.startswith("250"), reply)
        with mock.patch("mailer.delivery.Relay.send", side_effect=OSError("down")):
            reply = _deliver(
                "foobar@club.example", "max@outside.example", RAW.replace(b"<msg-1@", b"<msg-9@")
            )
        self.assertTrue(reply.startswith("451"), reply)
        reply, _send = self.deliver(number=1)
        self.assertTrue(reply.startswith("250"), reply)
        reply, _send = self.deliver(number=2)
        self.assertTrue(reply.startswith("450"), reply)

    @override_settings(MAIL_SENDER_COPIES_PER_HOUR=4, MAIL_ADDRESS_COPIES_PER_HOUR=0)
    def test_count_expiring_during_the_forward_is_left_alone(self):
        with mock.patch("mailer.ratelimit.cache.decr", side_effect=ValueError) as decr:
            with mock.patch("mailer.delivery.Relay.send", side_effect=OSError("down")):
                reply = _deliver("foobar@club.example", "max@outside.example", RAW)
        self.assertTrue(reply.startswith("451"), reply)
        self.assertEqual(decr.call_count, 2)

    def test_default_limits_let_ordinary_traffic_through(self):
        for number in range(10):
            reply, _send = self.deliver(number=number)
            self.assertTrue(reply.startswith("250"), reply)
