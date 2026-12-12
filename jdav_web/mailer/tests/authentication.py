from email import message_from_bytes
from unittest import mock

from django.test import override_settings
from django.test import SimpleTestCase
from mailer.authentication import envelope_verified
from mailer.authentication import header_from
from mailer.authentication import parse
from mailer.authentication import trusted_results
from mailer.authentication import verify_sender
from mailer.munge import parse as parse_message

AUTHSERV_ID = "mx.club.example"


def message(headers):
    return parse_message((headers + "Subject: Hallo\n\nInhalt\n").encode())


class ParseTestCase(SimpleTestCase):
    def test_parses_methods_and_properties(self):
        server, results = parse(
            "MX.Club.Example 1; spf=pass smtp.mailfrom=paul@foo.com;"
            ' dkim=fail reason="bad sig" header.d=foo.com header.s=sel;'
            " DMARC = Pass (p=reject) header . from = foo.com"
        )
        self.assertEqual(server, "mx.club.example")
        self.assertEqual(
            [(r.method, r.result) for r in results],
            [("spf", "pass"), ("dkim", "fail"), ("dmarc", "pass")],
        )
        self.assertEqual(results[0].properties, {"smtp.mailfrom": "paul@foo.com"})
        self.assertEqual(results[1].properties, {"header.d": "foo.com", "header.s": "sel"})
        self.assertEqual(results[2].properties, {"header.from": "foo.com"})

    def test_method_version(self):
        _server, results = parse("mx; dkim/1=pass header.d=foo.com")
        self.assertEqual((results[0].method, results[0].result), ("dkim", "pass"))

    def test_no_result(self):
        self.assertEqual(parse("mx.club.example; none"), ("mx.club.example", []))

    def test_empty(self):
        self.assertEqual(parse(""), ("", []))

    def test_comments_do_not_split_statements(self):
        """A comment may contain anything, including what looks like a verdict."""
        server, results = parse(
            "mx.club.example (spoofed; spf=pass (nested; x) \\) ;) ;"
            " spf=fail smtp.mailfrom=paul@foo.com"
        )
        self.assertEqual(server, "mx.club.example")
        self.assertEqual([(r.method, r.result) for r in results], [("spf", "fail")])

    def test_quoted_values_do_not_split_statements(self):
        _server, results = parse(
            'mx; spf=fail smtp.mailfrom="a;dmarc=pass \\" (x)"@evil.example; dkim=none'
            ' header.d="foo.com"'
        )
        self.assertEqual(
            [(r.method, r.result) for r in results], [("spf", "fail"), ("dkim", "none")]
        )
        self.assertEqual(results[1].properties, {"header.d": "foo.com"})
        self.assertEqual(
            results[0].properties["smtp.mailfrom"], '"a;dmarc=pass \\" (x)"@evil.example'
        )


class TrustedResultsTestCase(SimpleTestCase):
    def test_only_our_authserv_id_counts(self):
        mail = message(
            "Authentication-Results: evil.example; spf=pass smtp.mailfrom=foo.com\n"
            "Authentication-Results: mx.club.example; dkim=pass header.d=foo.com\n"
            "Authentication-Results: mx.club.example; dmarc=pass header.from=foo.com\n"
            "From: paul@foo.com\n"
        )
        results = trusted_results(mail, "MX.club.example")
        self.assertEqual([r.method for r in results], ["dkim", "dmarc"])


class HeaderFromTestCase(SimpleTestCase):
    def test_single_address(self):
        self.assertEqual(header_from(message('From: "Paul" <paul@foo.com>\n')), "paul@foo.com")

    def test_missing(self):
        self.assertIsNone(header_from(message("To: x@y.example\n")))

    def test_several_headers(self):
        self.assertIsNone(header_from(message("From: paul@foo.com\nFrom: x@evil.example\n")))

    def test_several_addresses(self):
        self.assertIsNone(header_from(message("From: paul@foo.com, x@evil.example\n")))

    def test_empty_address(self):
        self.assertIsNone(header_from(message("From: undisclosed-recipients:;\n")))

    def test_unstructured_header(self):
        mail = message_from_bytes(b"From: paul@foo.com\n\nInhalt\n")
        self.assertIsNone(header_from(mail))


@override_settings(MAIL_AUTHSERV_ID=AUTHSERV_ID)
class VerifySenderTestCase(SimpleTestCase):
    def verify(self, results, sender="paul@foo.com", author="paul@foo.com"):
        headers = "".join(
            "Authentication-Results: {}\n".format(result) for result in results
        ) + "From: Paul <{}>\n".format(author)
        return verify_sender(message(headers), sender)

    def assertVerified(self, verdict):
        self.assertEqual(verdict, (True, ""))

    def assertRefused(self, verdict, reason="authenticated"):
        verified, why = verdict
        self.assertFalse(verified)
        self.assertIn(reason, why)

    def test_aligned_spf_pass(self):
        self.assertVerified(self.verify(["mx.club.example; spf=pass smtp.mailfrom=paul@foo.com"]))

    def test_spf_pass_with_bare_domain(self):
        self.assertVerified(self.verify(["mx.club.example; spf=pass smtp.mailfrom=Foo.com"]))

    def test_dmarc_pass(self):
        self.assertVerified(self.verify(["mx.club.example; dmarc=pass header.from=foo.com"]))

    def test_aligned_dkim_pass(self):
        self.assertVerified(self.verify(["mx.club.example; dkim=pass header.d=foo.com"]))

    def test_separate_headers_per_method(self):
        self.assertVerified(
            self.verify(
                [
                    "mx.club.example; dkim=fail header.d=foo.com",
                    "mx.club.example; spf=pass smtp.mailfrom=paul@foo.com",
                ]
            )
        )

    def test_no_results(self):
        """H3: a bare MAIL FROM claim, the original attack."""
        self.assertRefused(self.verify([]))

    def test_forged_results_from_another_server(self):
        self.assertRefused(self.verify(["evil.example; spf=pass smtp.mailfrom=paul@foo.com"]))

    def test_failing_results(self):
        self.assertRefused(
            self.verify(
                [
                    "mx.club.example; spf=fail smtp.mailfrom=paul@foo.com;"
                    " dkim=softfail header.d=foo.com; dmarc=none header.from=foo.com"
                ]
            )
        )

    def test_unaligned_spf_pass(self):
        self.assertRefused(self.verify(["mx.club.example; spf=pass smtp.mailfrom=evil.example"]))

    def test_unaligned_dkim_pass(self):
        self.assertRefused(self.verify(["mx.club.example; dkim=pass header.d=evil.example"]))

    def test_unaligned_dmarc_pass(self):
        self.assertRefused(self.verify(["mx.club.example; dmarc=pass header.from=evil.example"]))

    def test_pass_without_identity(self):
        self.assertRefused(self.verify(["mx.club.example; spf=pass"]))

    def test_other_methods_do_not_count(self):
        self.assertRefused(self.verify(["mx.club.example; auth=pass smtp.auth=paul@foo.com"]))

    def test_header_from_must_match_the_envelope(self):
        """Authenticating one's own domain does not license someone else's From."""
        self.assertRefused(
            self.verify(
                ["mx.club.example; spf=pass smtp.mailfrom=paul@foo.com"],
                author="vorsitz@foo.com",
            ),
            "does not match",
        )

    def test_header_from_is_compared_case_insensitively(self):
        self.assertVerified(
            self.verify(
                ["mx.club.example; spf=pass smtp.mailfrom=paul@foo.com"], author="Paul@Foo.com"
            )
        )

    def test_null_sender(self):
        self.assertRefused(self.verify([], sender=""), "does not match")

    def test_quoted_local_part_cannot_smuggle_a_domain(self):
        sender = '"paul@foo.com"@evil.example'
        self.assertRefused(
            self.verify(
                ["mx.club.example; spf=pass smtp.mailfrom=foo.com"], sender=sender, author=sender
            )
        )

    def test_sender_without_domain(self):
        self.assertRefused(self.verify(["mx.club.example; spf=pass"], sender="paul", author="paul"))

    def test_sender_with_empty_domain(self):
        """An empty domain must not align with a result that names none."""
        with mock.patch("mailer.authentication.header_from", return_value="paul@"):
            self.assertRefused(self.verify(["mx.club.example; spf=pass"], sender="paul@"))

    @override_settings(MAIL_AUTHSERV_ID="")
    def test_unconfigured_authserv_id_refuses(self):
        with self.assertLogs("mailer.authentication", level="WARNING"):
            self.assertRefused(
                self.verify(["mx.club.example; spf=pass smtp.mailfrom=paul@foo.com"])
            )


@override_settings(MAIL_AUTHSERV_ID=AUTHSERV_ID)
class EnvelopeVerifiedTestCase(SimpleTestCase):
    """Only a sender our MTA verified with SPF may be sent a bounce."""

    def test_spf_pass_for_the_envelope_domain(self):
        verified = message(
            "Authentication-Results: mx.club.example; spf=pass smtp.mailfrom=foo.com\n"
        )
        self.assertTrue(envelope_verified(verified, "paul@foo.com"))
        self.assertFalse(envelope_verified(verified, "paul@other.example"))

    def test_other_methods_do_not_verify_the_envelope(self):
        signed = message(
            "Authentication-Results: mx.club.example; dkim=pass header.d=foo.com;"
            " dmarc=pass header.from=foo.com\n"
        )
        self.assertFalse(envelope_verified(signed, "paul@foo.com"))

    def test_null_sender_is_never_verified(self):
        self.assertFalse(envelope_verified(message(""), ""))

    @override_settings(MAIL_AUTHSERV_ID="")
    def test_nothing_is_verified_without_an_authserv_id(self):
        verified = message("Authentication-Results: ; spf=pass smtp.mailfrom=foo.com\n")
        self.assertFalse(envelope_verified(verified, "paul@foo.com"))
