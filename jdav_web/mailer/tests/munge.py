from django.test import SimpleTestCase
from mailer.munge import is_auto_reply
from mailer.munge import is_loop
from mailer.munge import munge
from mailer.munge import parse
from mailer.munge import referenced_ids
from mailer.munge import serialize

RAW = b"""From: "Max Mustermann" <max@outside.example>
To: info@club.example
Subject: Frage zum Kurs
Message-ID: <abc@outside.example>
DKIM-Signature: v=1; a=rsa-sha256; d=outside.example; b=deadbeef
Authentication-Results: mx.club.example; spf=pass
Return-Path: <max@outside.example>
Content-Type: text/plain; charset="utf-8"

Hallo, wann faengt der Kurs an?
"""


class MungeTestCase(SimpleTestCase):
    def munged(self, raw=RAW, **kwargs):
        kwargs.setdefault("list_address", "info@club.example")
        kwargs.setdefault("display_suffix", "via Kompass")
        return munge(parse(raw), **kwargs)

    def test_from_becomes_the_list_address(self):
        message = self.munged()
        self.assertIn("info@club.example", message["From"])
        self.assertIn("Max Mustermann via Kompass", message["From"])

    def test_only_one_from_header(self):
        """A second From header would make the message invalid."""
        self.assertEqual(len(self.munged().get_all("From")), 1)

    def test_author_moves_to_reply_to(self):
        self.assertIn("max@outside.example", self.munged()["Reply-To"])

    def test_existing_reply_to_is_preserved(self):
        raw = RAW.replace(b"Subject:", b"Reply-To: team@outside.example\nSubject:")
        message = self.munged(raw)
        self.assertIn("team@outside.example", message["Reply-To"])
        self.assertEqual(len(message.get_all("Reply-To")), 1)

    def test_inherited_signatures_are_stripped(self):
        """They cover the old From and would fail verification."""
        message = self.munged()
        for header in ("DKIM-Signature", "Authentication-Results", "Return-Path"):
            self.assertIsNone(message[header], header)

    def test_original_author_is_recorded(self):
        self.assertIn("max@outside.example", self.munged()["X-Original-From"])

    def test_loop_marker_is_set(self):
        self.assertEqual(self.munged()["X-Loop"], "info@club.example")

    def test_body_is_untouched(self):
        self.assertIn("wann faengt der Kurs an", serialize(self.munged()).decode())

    def test_subject_survives(self):
        self.assertEqual(self.munged()["Subject"], "Frage zum Kurs")

    def test_missing_from_does_not_crash(self):
        raw = RAW.replace(b'From: "Max Mustermann" <max@outside.example>\n', b"")
        message = self.munged(raw)
        self.assertIn("info@club.example", message["From"])

    def test_display_name_with_special_characters_stays_one_address(self):
        raw = RAW.replace(b'"Max Mustermann"', b'"Mustermann, Max <Vorstand>"')
        message = self.munged(raw)
        self.assertEqual(len(message["From"].addresses), 1)
        self.assertEqual(message["From"].addresses[0].addr_spec, "info@club.example")
        self.assertEqual(
            message["From"].addresses[0].display_name, "Mustermann, Max <Vorstand> via Kompass"
        )
        self.assertEqual(message["Reply-To"].addresses[0].addr_spec, "max@outside.example")

    def test_encoded_line_break_in_the_display_name_is_removed(self):
        """Decoded, it used to make setting the header raise, and the MTA retried forever (L9)."""
        raw = RAW.replace(b'"Max Mustermann"', b"=?utf-8?q?Max=0D=0ABcc=3A_x=40y?=")
        message = self.munged(raw)
        self.assertEqual(message["From"].addresses[0].display_name, "Max Bcc: x@y via Kompass")
        self.assertNotIn("\n", message["X-Original-From"])
        payload = serialize(message)
        self.assertNotIn(b"\r\nBcc:", payload)

    def test_undecodable_name_is_kept_as_it_came(self):
        raw = RAW.replace(b'"Max Mustermann"', b"=?utf-8?q?Max=0A?= =?x-unknown?q?Muster?=")
        message = self.munged(raw)
        self.assertIn("info@club.example", message["From"])
        self.assertEqual(message["From"].addresses[0].display_name, "Max Muster via Kompass")
        self.assertEqual(message["Reply-To"].addresses[0].addr_spec, "max@outside.example")

    def test_encoded_line_break_in_the_reply_to_is_removed(self):
        raw = RAW.replace(
            b"Subject:", b"Reply-To: =?utf-8?q?Team=0ABcc=3A_x?= <team@outside.example>\nSubject:"
        )
        message = self.munged(raw)
        self.assertEqual(message["Reply-To"].addresses[0].display_name, "Team Bcc: x")
        self.assertEqual(message["Reply-To"].addresses[0].addr_spec, "team@outside.example")
        serialize(message)

    def test_list_headers_are_only_set_for_lists(self):
        self.assertIsNone(self.munged()["List-Id"])
        message = self.munged(is_list=True)
        self.assertEqual(message["List-Id"], "<info.club.example>")
        self.assertEqual(message["List-Post"], "<mailto:info@club.example>")
        self.assertEqual(message["Precedence"], "list")

    def test_list_headers_of_another_list_are_replaced(self):
        raw = RAW.replace(
            b"Subject:",
            b"List-Id: <other.example.org>\nList-Unsubscribe: <mailto:x@example.org>\n"
            b"Precedence: bulk\nSubject:",
        )
        message = self.munged(raw, is_list=True)
        self.assertEqual(message.get_all("List-Id"), ["<info.club.example>"])
        self.assertIsNone(message["List-Unsubscribe"])
        self.assertEqual(message.get_all("Precedence"), ["list"])

    def test_restricted_list_offers_no_posting_address(self):
        message = self.munged(is_list=True, restricted=True)
        self.assertEqual(message["List-Post"], "NO")
        self.assertEqual(message["List-Id"], "<info.club.example>")

    def test_serialize_uses_crlf(self):
        self.assertIn(b"\r\n", serialize(self.munged()))


class LoopDetectionTestCase(SimpleTestCase):
    def test_own_marker_is_a_loop(self):
        message = parse(RAW.replace(b"Subject:", b"X-Loop: info@club.example\nSubject:"))
        looping, why = is_loop(message, "info@club.example")
        self.assertTrue(looping)
        self.assertEqual(why, "X-Loop")

    def test_marker_comparison_ignores_case(self):
        message = parse(RAW.replace(b"Subject:", b"X-Loop: INFO@CLUB.EXAMPLE\nSubject:"))
        self.assertTrue(is_loop(message, "info@club.example")[0])

    def test_foreign_marker_is_not_a_loop(self):
        message = parse(RAW.replace(b"Subject:", b"X-Loop: other@elsewhere.example\nSubject:"))
        self.assertFalse(is_loop(message, "info@club.example")[0])

    def test_too_many_received_headers(self):
        hops = b"".join(b"Received: from a by b\n" for _ in range(30))
        message = parse(hops + RAW)
        looping, why = is_loop(message, "info@club.example", max_received=25)
        self.assertTrue(looping)
        self.assertIn("Received", why)

    def test_clean_message_is_not_a_loop(self):
        self.assertFalse(is_loop(parse(RAW), "info@club.example")[0])


class AutoReplyTestCase(SimpleTestCase):
    OURS = "<copy@club.example>"

    def is_auto_reply(self, headers):
        message = parse(RAW.replace(b"Subject:", headers + b"\nSubject:"))
        return is_auto_reply(message, lambda ids: self.OURS in ids)

    def test_person_written_mail_is_not_an_auto_reply(self):
        self.assertEqual(is_auto_reply(parse(RAW), lambda ids: True), (False, ""))
        self.assertFalse(self.is_auto_reply(b"Auto-Submitted: No")[0])
        self.assertFalse(self.is_auto_reply(b"In-Reply-To: <copy@club.example>")[0])

    def test_auto_replied(self):
        self.assertEqual(
            self.is_auto_reply(b"Auto-Submitted: Auto-Replied"),
            (True, "Auto-Submitted: auto-replied"),
        )

    def test_mail_no_person_wrote_is_no_reply(self):
        for headers in (
            b"Auto-Submitted: auto-generated",
            b"Auto-Submitted: auto-notified; owner-email=x@y.example",
            b"Precedence: bulk",
            b"Precedence: list\nList-Id: <touren.alpenverein.example>",
            b"Precedence: bulk\nIn-Reply-To: <somebody-else@x.example>",
            b"Precedence: bulk\nList-Id: <l.x.example>\nIn-Reply-To: <copy@club.example>",
            b"Auto-Submitted: auto-generated\nIn-Reply-To: <copy@club.example>",
        ):
            with self.subTest(headers=headers):
                self.assertFalse(self.is_auto_reply(headers)[0])

    def test_vacation_reply_to_our_copy(self):
        for headers in (
            b"Precedence: Bulk\nIn-Reply-To: <copy@club.example>",
            b"Precedence: auto_reply\nReferences: <a@x.example>\n <copy@club.example>",
            b"X-Autoreply: yes\nIn-Reply-To: <copy@club.example>",
        ):
            with self.subTest(headers=headers):
                automatic, why = self.is_auto_reply(headers)
                self.assertTrue(automatic)
                self.assertIn("forwarded copy", why)

    def test_referenced_ids_most_recent_first(self):
        message = parse(
            RAW.replace(
                b"Subject:",
                b"In-Reply-To: <c@x>\nReferences: <a@x> <b@x>\n <c@x>\nSubject:",
            )
        )
        self.assertEqual(referenced_ids(message), ["<c@x>", "<b@x>", "<a@x>"])
