"""Rate limits keyed by the client address: who the client is, and that it cannot pick that itself.

Every request here arrives the way the shipped nginx hands it on: from the
client's address, behind one trusted proxy (``NUM_PROXIES = 1``), with whatever
``X-Forwarded-For`` entries the client chose in front of it. Each test uses
addresses of its own, so the counts, which live in the cache, are not shared
with any other test, even across parallel processes on one memcached.
"""

import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from django.core.cache import cache
from django.test import override_settings
from django.test import RequestFactory
from django.test import SimpleTestCase
from django.test import TestCase
from django.urls import reverse
from django.utils.translation import gettext
from members.models import Group
from members.models import RegistrationPassword

from .api.throttling import ScopedThrottle
from .ratelimit import client_ip
from .ratelimit import rate_key


def new_address():
    """An address no other test uses."""
    h = uuid.uuid4().hex
    return f"2001:db8:{h[0:4]}:{h[4:8]}:{h[8:12]}::1"


def neighbour(address):
    """Another address in the /64 of ``address``, as its host may use any of them."""
    return address.replace("::1", "::ab:cd")


def spoofed():
    """A fresh ``X-Forwarded-For`` entry, as an attacker would send with every request."""
    return new_address()


def as_client(address, *, spoof=True):
    """Request headers as the shipped nginx passes them on for ``address``.

    With ``spoof`` the client's own made-up entry is in front, as a proxy
    appending to the header would leave it.
    """
    forwarded = f"{spoofed()}, {address}" if spoof else address
    return {"REMOTE_ADDR": "10.26.42.1", "HTTP_X_FORWARDED_FOR": forwarded}


class ClientIpTestCase(SimpleTestCase):
    def request(self, forwarded=None):
        meta = {"REMOTE_ADDR": "10.26.42.1"}
        if forwarded is not None:
            meta["HTTP_X_FORWARDED_FOR"] = forwarded
        return RequestFactory().get("/", **meta)

    @override_settings(NUM_PROXIES=1)
    def test_one_proxy_reads_the_entry_it_appended(self):
        self.assertEqual(client_ip(self.request("6.6.6.6, 203.0.113.9")), "203.0.113.9")
        self.assertEqual(client_ip(self.request(" 203.0.113.9 ")), "203.0.113.9")

    @override_settings(NUM_PROXIES=2)
    def test_two_proxies_skip_the_inner_one(self):
        request = self.request("6.6.6.6, 203.0.113.9, 10.0.0.2")
        self.assertEqual(client_ip(request), "203.0.113.9")

    @override_settings(NUM_PROXIES=3)
    def test_fewer_entries_than_proxies_take_the_first(self):
        self.assertEqual(client_ip(self.request("203.0.113.9, 10.0.0.2")), "203.0.113.9")

    @override_settings(NUM_PROXIES=0)
    def test_no_proxy_ignores_the_header(self):
        self.assertEqual(client_ip(self.request("6.6.6.6")), "10.26.42.1")

    @override_settings(NUM_PROXIES=1)
    def test_without_the_header_the_connecting_address(self):
        self.assertEqual(client_ip(self.request()), "10.26.42.1")
        self.assertEqual(client_ip(self.request("")), "10.26.42.1")


class RateKeyTestCase(SimpleTestCase):
    def key(self, address):
        return rate_key(RequestFactory().get("/", REMOTE_ADDR=address))

    @override_settings(NUM_PROXIES=0)
    def test_ipv4_is_counted_by_address(self):
        self.assertEqual(self.key("203.0.113.9"), "203.0.113.9")
        self.assertNotEqual(self.key("203.0.113.9"), self.key("203.0.113.10"))

    @override_settings(NUM_PROXIES=0)
    def test_ipv6_is_counted_by_its_64(self):
        self.assertEqual(self.key("2001:db8:1:2:3:4:5:6"), "2001:db8:1:2::/64")
        self.assertEqual(self.key("2001:db8:1:2:ffff::1"), "2001:db8:1:2::/64")
        self.assertNotEqual(self.key("2001:db8:1:3::1"), "2001:db8:1:2::/64")

    @override_settings(NUM_PROXIES=0)
    def test_ipv4_mapped_ipv6_is_the_ipv4_address(self):
        self.assertEqual(self.key("::ffff:203.0.113.9"), "203.0.113.9")

    @override_settings(NUM_PROXIES=0)
    def test_anything_else_is_counted_as_it_is(self):
        self.assertEqual(self.key("unix-socket"), "unix-socket")
        self.assertEqual(self.key(""), "")


@override_settings(NUM_PROXIES=0)
class FixedWindowTestCase(SimpleTestCase):
    def request(self, address):
        return RequestFactory().get("/", REMOTE_ADDR=address)

    @override_settings(API_PASSWORD_THROTTLE_RATE="5/h")
    def test_concurrent_requests_each_count(self):
        throttle = ScopedThrottle("concurrency", "API_PASSWORD_THROTTLE_RATE")
        address = new_address()
        with ThreadPoolExecutor(max_workers=8) as pool:
            allowed = list(
                pool.map(lambda _: throttle.allow_request(self.request(address)), range(20))
            )
        self.assertEqual(allowed.count(True), 5)

    @override_settings(API_PASSWORD_THROTTLE_RATE="2/m")
    def test_the_next_window_starts_afresh(self):
        throttle = ScopedThrottle("window", "API_PASSWORD_THROTTLE_RATE")
        address = new_address()
        with patch.object(throttle, "timer", return_value=600.0):
            self.assertEqual(
                [throttle.allow_request(self.request(address)) for _ in range(3)],
                [True, True, False],
            )
        with patch.object(throttle, "timer", return_value=660.0):
            self.assertTrue(throttle.allow_request(self.request(address)))

    @override_settings(API_PASSWORD_THROTTLE_RATE="1/h")
    def test_an_unavailable_cache_counts_nothing(self):
        throttle = ScopedThrottle("unavailable", "API_PASSWORD_THROTTLE_RATE")
        address = new_address()
        with (
            patch.object(cache, "add", return_value=False),
            patch.object(cache, "incr", side_effect=ValueError),
            patch.object(cache, "set"),
            patch.object(cache, "get", return_value=None),
        ):
            for _ in range(3):
                self.assertTrue(throttle.allow_request(self.request(address)))
            self.assertFalse(throttle.exceeded(self.request(address)))


def json_post(client, url, payload, **headers):
    return client.post(url, json.dumps(payload), content_type="application/json", **headers)


@override_settings(NUM_PROXIES=1)
class ApiThrottleTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        group = Group.objects.create(name="Alpenfuechse", year_from=2010, year_to=2015)
        RegistrationPassword.objects.create(group=group, password="letmein")

    def verify(self, address, password="nope", **kwargs):
        return json_post(
            self.client,
            "/api/members/public/register/verify",
            {"password": password},
            **as_client(address, **kwargs),
        )

    @override_settings(API_PASSWORD_THROTTLE_RATE="3/h")
    def test_spoofed_forwarded_for_does_not_reset_the_password_limit(self):
        attacker = new_address()
        for _ in range(3):
            self.assertEqual(self.verify(attacker).status_code, 422)
        # A new made-up entry with every request used to be a new count.
        self.assertEqual(self.verify(attacker).status_code, 429)
        self.assertEqual(self.verify(attacker, password="letmein").status_code, 429)

    @override_settings(API_PASSWORD_THROTTLE_RATE="3/h")
    def test_a_new_address_in_the_same_64_does_not_reset_the_limit(self):
        attacker = new_address()
        for _ in range(3):
            self.assertEqual(self.verify(attacker).status_code, 422)
        r = self.verify(neighbour(attacker), password="letmein", spoof=False)
        self.assertEqual(r.status_code, 429)

    @override_settings(API_PASSWORD_THROTTLE_RATE="3/h")
    def test_other_clients_keep_their_own_limit(self):
        attacker = new_address()
        for _ in range(4):
            self.verify(attacker)
        r = self.verify(new_address(), password="letmein", spoof=False)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["group"]["name"], "Alpenfuechse")

    @override_settings(API_PASSWORD_THROTTLE_RATE="3/h")
    def test_the_echo_password_is_limited(self):
        attacker = new_address()
        url = f"/api/members/public/echo/{uuid.uuid4().hex}/prefill"
        for _ in range(3):
            r = json_post(self.client, url, {"password": "01.01.2010"}, **as_client(attacker))
            self.assertEqual(r.status_code, 404)
        r = json_post(self.client, url, {"password": "01.01.2010"}, **as_client(attacker))
        self.assertEqual(r.status_code, 429)

    @override_settings(API_SECRET_KEY_THROTTLE_RATE="2/h")
    def test_secret_key_routes_are_limited(self):
        attacker = new_address()
        url = "/api/mailer/public/unsubscribe"
        for _ in range(2):
            r = self.client.get(url, {"key": "guess"}, **as_client(attacker))
            self.assertEqual(r.status_code, 404)
        r = self.client.get(url, {"key": "guess"}, **as_client(attacker))
        self.assertEqual(r.status_code, 429)

    @override_settings(API_PUBLIC_FORM_THROTTLE_RATE="1/h")
    def test_the_waiting_list_is_limited(self):
        attacker = new_address()
        url = "/api/members/public/waiting-list"
        self.assertEqual(json_post(self.client, url, {}, **as_client(attacker)).status_code, 422)
        self.assertEqual(json_post(self.client, url, {}, **as_client(attacker)).status_code, 429)

    @override_settings(API_PUBLIC_FORM_THROTTLE_RATE="1/h")
    def test_asking_for_an_unsubscribe_link_is_limited(self):
        attacker = new_address()
        url = "/api/mailer/public/unsubscribe/request"
        payload = {"email": "nobody@example.org"}
        self.assertEqual(
            json_post(self.client, url, payload, **as_client(attacker)).status_code, 200
        )
        self.assertEqual(
            json_post(self.client, url, payload, **as_client(attacker)).status_code, 429
        )

    @override_settings(API_PASSWORD_THROTTLE_RATE="1/h")
    def test_the_login_key_password_check_is_limited(self):
        attacker = new_address()
        url = "/api/logindata/register/verify"
        payload = {"key": "guess", "registration_password": "x"}
        self.assertEqual(
            json_post(self.client, url, payload, **as_client(attacker)).status_code, 404
        )
        self.assertEqual(
            json_post(self.client, url, payload, **as_client(attacker)).status_code, 429
        )

    @override_settings(API_ANON_THROTTLE_RATE="2/m")
    def test_the_anonymous_rate_applies_everywhere(self):
        attacker = new_address()
        for _ in range(2):
            self.assertEqual(self.client.get("/api/ping", **as_client(attacker)).status_code, 200)
        self.assertEqual(self.client.get("/api/ping", **as_client(attacker)).status_code, 429)
        r = self.client.get("/api/ping", **as_client(new_address()))
        self.assertEqual(r.status_code, 200)


@override_settings(NUM_PROXIES=1)
class PasswordPageThrottleTestCase(TestCase):
    """The Django pages checking the same passwords share the API's count."""

    @classmethod
    def setUpTestData(cls):
        group = Group.objects.create(name="Alpenfuechse", year_from=2010, year_to=2015)
        RegistrationPassword.objects.create(group=group, password="letmein")

    @override_settings(API_PASSWORD_THROTTLE_RATE="3/h")
    def test_the_register_page_counts_with_the_api(self):
        attacker = new_address()
        json_post(
            self.client,
            "/api/members/public/register/verify",
            {"password": "nope"},
            **as_client(attacker),
        )
        url = reverse("members:register")
        for _ in range(2):
            r = self.client.post(url, {"password": "nope"}, **as_client(attacker))
            self.assertEqual(r.status_code, 200)
        r = self.client.post(url, {"password": "letmein"}, **as_client(attacker))
        self.assertContains(
            r, gettext("Too many attempts. Please wait a while and try again."), status_code=429
        )
        self.assertTemplateUsed(r, "general/too_many_requests.html")
        # Only a POST tries a password; the page itself still shows.
        self.assertEqual(self.client.get(url, **as_client(attacker)).status_code, 200)
        # And someone else still gets through.
        r = self.client.post(url, {"password": "letmein"}, **as_client(new_address()))
        self.assertEqual(r.status_code, 200)

    @override_settings(API_PASSWORD_THROTTLE_RATE="1/h")
    def test_the_echo_and_login_key_pages_are_limited(self):
        for name in ("members:echo", "logindata:register"):
            attacker = new_address()
            url = reverse(name)
            self.client.post(url, {"key": "guess", "password": "x"}, **as_client(attacker))
            r = self.client.post(url, {"key": "guess", "password": "x"}, **as_client(attacker))
            self.assertEqual(r.status_code, 429, name)

    @override_settings(API_PASSWORD_THROTTLE_RATE="2/h")
    def test_only_wrong_passwords_count_on_the_register_page(self):
        address = new_address()
        url = reverse("members:register")
        # Every step of a registration, and every form sent again after a
        # mistake in it, carries the right password: none of them count.
        for _ in range(5):
            r = self.client.post(url, {"password": "letmein"}, **as_client(address))
            self.assertEqual(r.status_code, 200)
            r = self.client.post(url, {"password": "letmein", "save": ""}, **as_client(address))
            self.assertEqual(r.status_code, 200)
        for _ in range(2):
            self.client.post(url, {"password": "nope"}, **as_client(address))
        r = self.client.post(url, {"password": "letmein"}, **as_client(address))
        self.assertEqual(r.status_code, 429)

    @override_settings(API_PASSWORD_THROTTLE_RATE="1/h")
    def test_an_unknown_invitation_counts_on_the_register_page(self):
        attacker = new_address()
        url = reverse("members:register")
        self.client.post(url, {"waiter_key": "guess"}, **as_client(attacker))
        r = self.client.post(url, {"waiter_key": "guess"}, **as_client(attacker))
        self.assertEqual(r.status_code, 429)


@override_settings(NUM_PROXIES=1, API_PUBLIC_FORM_THROTTLE_RATE="1/h")
class PublicFormPageThrottleTestCase(TestCase):
    """The Django twins of the public forms share the API's count."""

    def test_the_public_form_pages_are_limited(self):
        pages = {
            "members:register_waiting_list": {"save": ""},
            "ludwigsburgalpin:index": {},
            "mailer:unsubscribe": {"post": "1", "email": "nobody@example.org"},
        }
        for name, data in pages.items():
            attacker = new_address()
            url = reverse(name)
            r = self.client.post(url, data, **as_client(attacker))
            self.assertEqual(r.status_code, 200, name)
            r = self.client.post(url, data, **as_client(attacker))
            self.assertEqual(r.status_code, 429, name)
            # Only a POST counts; the page itself still shows.
            self.assertEqual(self.client.get(url, **as_client(attacker)).status_code, 200, name)

    def test_the_api_and_the_page_share_the_count(self):
        attacker = new_address()
        json_post(self.client, "/api/members/public/waiting-list", {}, **as_client(attacker))
        r = self.client.post(
            reverse("members:register_waiting_list"), {"save": ""}, **as_client(attacker)
        )
        self.assertEqual(r.status_code, 429)
