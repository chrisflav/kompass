"""The limit on wrong passwords at the sign-in form.

Each test signs in from addresses of its own (see ``contrib.tests_ratelimit``),
so the counts in the cache are not shared with other tests.
"""

from unittest.mock import patch

from contrib.tests_ratelimit import as_client
from contrib.tests_ratelimit import neighbour
from contrib.tests_ratelimit import new_address
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import override_settings
from django.test import RequestFactory
from django.test import TestCase
from django.utils.translation import gettext as _
from logindata.login_limit import _keys as login_limit_keys
from logindata.login_views import LOCKED

from .two_factor import add_totp
from .two_factor import local_login
from .two_factor import PASSWORD

limits = override_settings(
    NUM_PROXIES=1,
    LOGIN_FAILURE_LIMIT=3,
    LOGIN_FAILURE_IP_LIMIT=5,
    LOGIN_LOCKOUT_SECONDS=600,
)


@local_login
@limits
class LoginLimitTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user("anmelder", password=PASSWORD)

    def login(self, address, username="anmelder", password="falsch", **kwargs):
        return self.client.post(
            "/accounts/login/",
            {"username": username, "password": password},
            **as_client(address, **kwargs),
        )

    def assertLocked(self, response):
        self.assertContains(response, _(LOCKED), status_code=429)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_wrong_passwords_lock_the_username_from_that_address(self):
        attacker = new_address()
        for _attempt in range(3):
            r = self.login(attacker)
            self.assertEqual(r.status_code, 200)
            self.assertNotContains(r, _(LOCKED))
        # Not even the right password is checked now, and a made-up
        # X-Forwarded-For entry is no way around it.
        self.assertLocked(self.login(attacker, password=PASSWORD))
        self.assertLocked(self.login(attacker, username="ANMELDER", password=PASSWORD))

    def test_a_new_address_in_the_same_64_is_still_locked(self):
        attacker = new_address()
        for _attempt in range(3):
            self.login(attacker)
        self.assertLocked(self.login(neighbour(attacker), password=PASSWORD, spoof=False))

    def test_every_failure_extends_the_lockout(self):
        attacker = new_address()
        request = RequestFactory().post("/", **as_client(attacker))
        keys = [key for key, _limit in login_limit_keys(request, "anmelder")]
        for _attempt in range(3):
            with patch.object(cache, "touch", wraps=cache.touch) as touch:
                self.login(attacker)
            self.assertEqual([c.args for c in touch.call_args_list], [(key, 600) for key in keys])

    def test_the_owner_elsewhere_still_signs_in(self):
        attacker = new_address()
        for _attempt in range(4):
            self.login(attacker)
        r = self.login(new_address(), password=PASSWORD, spoof=False)
        self.assertEqual(r.status_code, 302)
        self.assertIn("_auth_user_id", self.client.session)

    def test_many_usernames_from_one_address_lock_it(self):
        attacker = new_address()
        for number in range(5):
            self.assertEqual(self.login(attacker, username=f"user{number}").status_code, 200)
        self.assertLocked(self.login(attacker, password=PASSWORD))

    def test_the_lockout_passes(self):
        attacker = new_address()
        for _attempt in range(3):
            self.login(attacker)
        # What the expiry does, LOGIN_LOCKOUT_SECONDS after the last failure.
        request = RequestFactory().post("/", **as_client(attacker))
        cache.delete_many([key for key, _limit in login_limit_keys(request, "anmelder")])
        self.assertEqual(self.login(attacker, password=PASSWORD).status_code, 302)

    def test_a_correct_password_clears_the_usernames_count(self):
        address = new_address()
        for _attempt in range(2):
            self.login(address)
        self.assertEqual(self.login(address, password=PASSWORD).status_code, 302)
        self.client.logout()
        for _attempt in range(2):
            self.assertEqual(self.login(address).status_code, 200)
        self.assertEqual(self.login(address, password=PASSWORD).status_code, 302)

    def test_a_missing_password_is_not_counted(self):
        address = new_address()
        for _attempt in range(4):
            r = self.login(address, password="")
            self.assertEqual(r.status_code, 200)
        self.assertEqual(self.login(address, password=PASSWORD).status_code, 302)

    def test_an_unavailable_cache_counts_nothing_and_locks_no_one_out(self):
        address = new_address()
        with (
            patch.object(cache, "add", return_value=False),
            patch.object(cache, "incr", side_effect=ValueError),
            patch.object(cache, "set"),
            patch.object(cache, "touch"),
            patch.object(cache, "get_many", return_value={}),
        ):
            for _attempt in range(4):
                self.assertEqual(self.login(address).status_code, 200)
            self.assertEqual(self.login(address, password=PASSWORD).status_code, 302)

    def test_the_second_factor_still_follows_the_password(self):
        add_totp(self.user)
        address = new_address()
        self.login(address)
        r = self.login(address, password=PASSWORD)
        self.assertRedirects(r, "/accounts/login/two-factor/", fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", self.client.session)
