"""Whether security keys can work where the login is served, and what the page says when they fail."""

from django.core import checks
from django.test import override_settings
from django.test import TestCase
from logindata import two_factor
from logindata.checks import check_webauthn_origins

from .two_factor import local_login

SITE = override_settings(
    WEBAUTHN_RP_ID="jdav-town.de",
    WEBAUTHN_ORIGINS=["https://jdav-town.de", "https://neu.jdav-town.de"],
)


@SITE
class RelyingPartyTestCase(TestCase):
    def setUp(self):
        # Module state, not database data: reset it for every test.
        two_factor._warned_origins.clear()

    def test_the_rp_id_covers_its_domain_and_subdomains(self):
        self.assertFalse(two_factor.outside_rp_id("https://jdav-town.de"))
        self.assertFalse(two_factor.outside_rp_id("https://neu.jdav-town.de"))
        self.assertFalse(two_factor.outside_rp_id("https://JDAV-Town.de:8443"))
        self.assertTrue(two_factor.outside_rp_id("https://kompass.example"))
        self.assertTrue(two_factor.outside_rp_id("https://notjdav-town.de"))
        self.assertTrue(two_factor.outside_rp_id("https://"))

    def test_a_listed_origin_under_the_rp_id_has_no_problems(self):
        self.assertEqual(two_factor.relying_party_problems("https://neu.jdav-town.de"), [])

    def test_another_domain_breaks_both_checks(self):
        problems = two_factor.relying_party_problems("https://kompass.example")
        self.assertEqual(len(problems), 2)
        self.assertIn("'jdav-town.de'", problems[0])
        self.assertIn("SecurityError", problems[0])
        self.assertIn("WEBAUTHN_ORIGINS", problems[1])

    def test_an_unlisted_subdomain_only_misses_the_origins(self):
        problems = two_factor.relying_party_problems("https://alt.jdav-town.de")
        self.assertEqual(len(problems), 1)
        self.assertIn("WEBAUTHN_ORIGINS", problems[0])

    @local_login
    def test_the_options_warn_once_about_a_page_on_another_domain(self):
        with self.assertLogs("logindata.two_factor", "WARNING") as logs:
            r = self.client.post(
                "/accounts/login/passkey/options/", headers={"origin": "https://kompass.example"}
            )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["publicKey"]["rpId"], "jdav-town.de")
        self.assertEqual(len(logs.records), 1)
        self.assertIn("https://kompass.example", logs.output[0])
        self.assertIn("SecurityError", logs.output[0])
        with self.assertNoLogs("logindata.two_factor", "WARNING"):
            self.client.post(
                "/accounts/login/passkey/options/", headers={"origin": "https://kompass.example"}
            )

    @local_login
    def test_the_options_say_nothing_about_a_page_that_fits(self):
        with self.assertNoLogs("logindata.two_factor", "WARNING"):
            self.client.post(
                "/accounts/login/passkey/options/", headers={"origin": "https://neu.jdav-town.de"}
            )

    @local_login
    def test_without_an_origin_header_the_request_host_counts(self):
        with self.assertLogs("logindata.two_factor", "WARNING") as logs:
            self.client.post("/accounts/login/passkey/options/")
        self.assertIn("http://testserver", logs.output[0])

    @local_login
    def test_the_system_check_names_origins_outside_the_rp_id(self):
        with override_settings(
            WEBAUTHN_ORIGINS=["https://jdav-town.de", "https://kompass.example"]
        ):
            warnings = check_webauthn_origins(None)
        self.assertEqual([w.id for w in warnings], ["logindata.W001"])
        self.assertIsInstance(warnings[0], checks.Warning)
        self.assertIn("https://kompass.example", warnings[0].msg)
        self.assertEqual(check_webauthn_origins(None), [])

    @override_settings(OIDC_ENABLED=True, WEBAUTHN_ORIGINS=["https://kompass.example"])
    def test_the_system_check_is_quiet_where_the_provider_signs_in(self):
        self.assertEqual(check_webauthn_origins(None), [])


@local_login
class WebAuthnErrorTextsTestCase(TestCase):
    def test_the_login_page_carries_a_text_for_each_failure(self):
        page = self.client.get("/accounts/login/", headers={"accept-language": "de"})
        self.assertContains(page, "data-webauthn-error")
        for attribute, text in [
            ("data-msg-options", "(HTTP {status})"),
            ("data-msg-not-allowed", "abgebrochen oder ist abgelaufen"),
            (
                "data-msg-security",
                "Diese Adresse ({host}) darf keine Sicherheitsschlüssel für {rp_id}",
            ),
            ("data-msg-invalid-state", "bereits registriert"),
            ("data-msg-not-supported", "unterstützt nicht"),
            ("data-msg-unsupported", "unterstützt keine Sicherheitsschlüssel"),
            ("data-msg-fallback", "konnte nicht verwendet werden ({name})"),
        ]:
            self.assertContains(page, attribute)
            self.assertContains(page, text)
        self.assertContains(page, "Der Sicherheitsschlüssel hat nicht geantwortet.")
