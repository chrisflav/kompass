import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from unittest.mock import Mock
from unittest.mock import patch
from urllib.parse import quote

import django
from audit.models import AuditEntry
from contrib.testing import html_upload
from contrib.testing import png_upload
from contrib.testing import svg_upload
from django.conf import settings
from django.contrib import admin
from django.contrib.auth.models import AnonymousUser
from django.contrib.auth.models import Permission
from django.contrib.auth.models import User
from django.contrib.sessions.middleware import SessionMiddleware
from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.http import Http404
from django.http import HttpResponse
from django.template import Context
from django.template import Template
from django.test import override_settings
from django.test import RequestFactory
from django.test import SimpleTestCase
from django.test import TestCase
from django.urls import get_resolver
from django.urls import LocalePrefixPattern
from django.urls import resolve
from django.urls import reverse
from django.utils import timezone
from finance.models import Bill
from finance.models import Statement
from mailer.models import Attachment
from mailer.models import Message
from members.models import DIVERSE
from members.models import Group
from members.models import Member
from members.models import MemberDocument
from members.models import MemberTraining
from members.models import PermissionMember
from members.models import TrainingCategory
from ninja import NinjaAPI
from ninja.openapi.urls import get_openapi_urls
from oauth2_provider.models import get_application_model
from oauth2_provider.models import get_grant_model
from startpage.models import Link
from startpage.models import MemberOnPost
from startpage.models import Post
from startpage.models import Section

from jdav_web.api import docs_urls
from jdav_web.middleware import NoIndexOutsideFrontendMiddleware
from jdav_web.settings import _load_secrets
from jdav_web.settings import _load_toml
from jdav_web.settings import _merge
from jdav_web.settings import _project_version
from jdav_web.settings import as_bool
from jdav_web.settings import as_int
from jdav_web.settings import check_deployment
from jdav_web.settings import PLACEHOLDER_SECRET_KEYS
from jdav_web.settings import with_password
from jdav_web.views import custom_admin_view
from jdav_web.views import custom_app_index
from jdav_web.views import media_access
from jdav_web.views import MEDIA_CONTENT_SECURITY_POLICY
from jdav_web.views import media_protected
from jdav_web.views import media_unprotected

Application = get_application_model()
Grant = get_grant_model()


class LoadTomlTestCase(TestCase):
    def test_returns_empty_dict_for_missing_file(self):
        self.assertEqual(_load_toml("/nonexistent/path/settings.toml"), {})


class MergeTestCase(TestCase):
    def test_tables_are_merged_key_by_key(self):
        base = {"django": {"secret_key": "x", "host": "a"}, "section": {"name": "Town"}}
        override = {"django": {"secret_key": "y"}, "database": {"password": "p"}}
        self.assertEqual(
            _merge(base, override),
            {
                "django": {"secret_key": "y", "host": "a"},
                "section": {"name": "Town"},
                "database": {"password": "p"},
            },
        )

    def test_base_is_not_modified(self):
        base = {"django": {"secret_key": "x"}}
        _merge(base, {"django": {"secret_key": "y"}})
        self.assertEqual(base, {"django": {"secret_key": "x"}})

    def test_non_table_replaces_table(self):
        self.assertEqual(_merge({"a": {"b": 1}}, {"a": 2}), {"a": 2})


class LoadSecretsTestCase(TestCase):
    def test_unset_loads_nothing(self):
        self.assertEqual(_load_secrets(""), {})

    def test_missing_file_is_an_error(self):
        with self.assertRaises(FileNotFoundError):
            _load_secrets("/nonexistent/path/secrets.toml")

    def test_reads_the_file(self):
        with tempfile.NamedTemporaryFile("w", suffix=".toml") as f:
            f.write("[database]\npassword = 'p'\n")
            f.flush()
            self.assertEqual(_load_secrets(f.name), {"database": {"password": "p"}})


class ProjectVersionTestCase(TestCase):
    def test_reads_the_version(self):
        with tempfile.NamedTemporaryFile("w", suffix=".toml") as f:
            f.write('[project]\nname = "kompass"\nversion = "2.0.1"\n')
            f.flush()
            self.assertEqual(_project_version(f.name), "2.0.1")

    def test_missing_file_has_no_version(self):
        self.assertEqual(_project_version("/nonexistent/path/pyproject.toml"), "")

    def test_the_checkout_has_a_version(self):
        """Without a stamped image, the version comes from this repository's pyproject.toml."""
        self.assertTrue(settings.KOMPASS_VERSION)


class DjangoVersionTestCase(TestCase):
    def test_django_receives_security_fixes(self):
        """Django 5.1 is end of life since December 2025; 5.2 LTS gets security fixes until April
        2028. This fails if the lock file falls back to a release that no longer gets them."""
        self.assertGreaterEqual(django.VERSION[:2], (5, 2))


class AsBoolTestCase(TestCase):
    def test_booleans_are_kept(self):
        self.assertIs(as_bool(True), True)
        self.assertIs(as_bool(False), False)

    def test_strings_are_parsed(self):
        for value in ("true", "True", " yes ", "on", "1"):
            self.assertIs(as_bool(value), True, value)
        for value in ("false", "False", "no", "off", "0", ""):
            self.assertIs(as_bool(value), False, value)


class AsIntTestCase(TestCase):
    def test_numbers_are_read(self):
        self.assertEqual(as_int(3600, "n"), 3600)
        self.assertEqual(as_int(0, "n"), 0)
        self.assertEqual(as_int(" 3600 ", "n"), 3600)

    def test_other_values_are_refused(self):
        for value in (True, -1, 1.5, "1y", "", "-5", None, [1]):
            with self.subTest(value=value):
                with self.assertRaisesMessage(ImproperlyConfigured, "`n` must be a whole number"):
                    as_int(value, "`n`")


class WithPasswordTestCase(TestCase):
    def test_no_password_leaves_the_url_alone(self):
        self.assertEqual(with_password("redis://redis:6379/0", ""), "redis://redis:6379/0")

    def test_the_password_is_put_into_the_url(self):
        self.assertEqual(
            with_password("redis://redis:6379/0", "geheim"), "redis://:geheim@redis:6379/0"
        )

    def test_a_user_is_kept_and_a_password_replaced(self):
        self.assertEqual(
            with_password("redis://kompass:alt@redis:6379/0", "neu"),
            "redis://kompass:neu@redis:6379/0",
        )

    def test_any_character_is_quoted(self):
        self.assertEqual(
            with_password("redis://redis:6379/0", "a@b/c:d"),
            "redis://:a%40b%2Fc%3Ad@redis:6379/0",
        )


class CheckDeploymentTestCase(TestCase):
    KEY = "a-random-key-of-the-deployment-itself-long-enough-for-django"

    def test_a_proper_deployment_starts(self):
        check_deployment(True, False, self.KEY)

    def test_a_proper_instance_without_deployed_starts(self):
        check_deployment(False, False, self.KEY)

    def test_debug_mode_is_refused(self):
        with self.assertRaisesMessage(ImproperlyConfigured, "`debug` must be false"):
            check_deployment(True, True, self.KEY)

    def test_placeholder_keys_are_refused(self):
        for deployed in (True, False):
            for key in [
                *PLACEHOLDER_SECRET_KEYS,
                "django-insecure-abc",
                "django-insecure-" + "x" * 50,
            ]:
                with self.subTest(deployed=deployed, key=key):
                    with self.assertRaisesMessage(
                        ImproperlyConfigured, "`secret_key` must be set to a random value"
                    ):
                        check_deployment(deployed, False, key)

    def test_the_docs_example_is_refused(self):
        with self.assertRaisesMessage(ImproperlyConfigured, "`secret_key` must be set"):
            check_deployment(False, False, "...")

    def test_without_deployed_the_message_names_debug(self):
        with self.assertRaisesMessage(
            ImproperlyConfigured, "[django] debug = false, but `secret_key` must be set"
        ):
            check_deployment(False, False, "secret")

    def test_short_keys_are_refused(self):
        for deployed in (True, False):
            with self.subTest(deployed=deployed):
                with self.assertRaisesMessage(
                    ImproperlyConfigured, "`secret_key` must be at least 50 characters long"
                ):
                    check_deployment(deployed, False, self.KEY[:49])

    def test_a_key_of_50_characters_is_enough(self):
        check_deployment(False, False, self.KEY[:50])

    def test_keys_of_few_characters_are_refused(self):
        with self.assertRaisesMessage(ImproperlyConfigured, "at least 5 different ones"):
            check_deployment(False, False, "abcd" * 20)
        check_deployment(False, False, "abcde" * 20)

    def test_keys_that_are_not_strings_are_refused(self):
        for key in (12345, None, ["a" * 50], 1.5):
            with self.subTest(key=key):
                with self.assertRaisesMessage(
                    ImproperlyConfigured,
                    f"`secret_key` must be a string, not {type(key).__name__}",
                ):
                    check_deployment(False, False, key)

    def test_the_message_says_how_to_generate_a_key(self):
        with self.assertRaisesMessage(ImproperlyConfigured, "secrets.token_urlsafe(50)"):
            check_deployment(False, False, "secret")

    def test_both_problems_are_reported(self):
        with self.assertRaisesMessage(
            ImproperlyConfigured,
            "`debug` must be false and `secret_key` must be set",
        ):
            check_deployment(True, True, "secret")

    def test_development_is_not_checked(self):
        check_deployment(False, True, "secret")

    def test_translation_commands_are_not_checked(self):
        for command in ("compilemessages", "makemessages"):
            with self.subTest(command=command):
                check_deployment(False, False, "secret", command=command)

    def test_other_commands_are_checked(self):
        for command in ("runserver", "migrate", "shell", "run_lmtp", "-A", None):
            with self.subTest(command=command):
                with self.assertRaises(ImproperlyConfigured):
                    check_deployment(False, False, "secret", command=command)

    def test_a_deployment_in_debug_mode_is_refused_for_every_command(self):
        with self.assertRaisesMessage(ImproperlyConfigured, "`debug` must be false"):
            check_deployment(True, True, self.KEY, command="compilemessages")


class DeployedSettingsTestCase(TestCase):
    """The settings a configuration results in, loaded in a process of their own."""

    NAMES = [
        "DEBUG",
        "ALLOWED_HOSTS",
        "SESSION_COOKIE_SECURE",
        "CSRF_COOKIE_SECURE",
        "SECURE_HSTS_SECONDS",
        "SECURE_HSTS_INCLUDE_SUBDOMAINS",
        "USE_X_FORWARDED_HOST",
        "API_DOCS",
        "FRONTEND_BASE_URL",
    ]

    KEY = CheckDeploymentTestCase.KEY

    def load(self, toml, *args):
        """Load the settings from `toml`, with `args` as the command line arguments."""
        with tempfile.TemporaryDirectory() as config_dir:
            Path(config_dir, "settings.toml").write_text(toml.replace("{KEY}", self.KEY))
            env = {
                **os.environ,
                "KOMPASS_CONFIG_DIR_PATH": config_dir,
                "KOMPASS_SETTINGS_FILE": "settings.toml",
                "KOMPASS_SECRETS_FILE": "",
            }
            script = (
                "import json, jdav_web.settings as s; "
                f"print(json.dumps({{n: getattr(s, n) for n in {self.NAMES!r}}}))"
            )
            return subprocess.run(
                [sys.executable, "-c", script, *args],
                cwd=settings.BASE_DIR,
                env=env,
                capture_output=True,
                text=True,
            )

    def loaded(self, toml, *args):
        result = self.load(toml, *args)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_defaults_are_not_debug_and_trust_no_host(self):
        loaded = self.loaded("[django]\nsecret_key = '{KEY}'\n")
        self.assertIs(loaded["DEBUG"], False)
        self.assertEqual(loaded["ALLOWED_HOSTS"], [])
        self.assertIs(loaded["USE_X_FORWARDED_HOST"], False)
        self.assertIs(loaded["SESSION_COOKIE_SECURE"], False)
        self.assertEqual(loaded["SECURE_HSTS_SECONDS"], 0)
        self.assertIs(loaded["API_DOCS"], True)

    def test_the_frontend_is_on_the_main_domain(self):
        loaded = self.loaded(
            "[django]\nsecret_key = '{KEY}'\nprotocol = 'https'\nbase_url = 'jdav-town.de'\n"
        )
        self.assertEqual(loaded["FRONTEND_BASE_URL"], "https://jdav-town.de")

    def test_in_debug_mode_the_frontend_is_its_dev_server(self):
        loaded = self.loaded("[django]\ndebug = true\nbase_url = 'localhost:8000'\n")
        self.assertEqual(loaded["FRONTEND_BASE_URL"], "http://localhost:5173")

    def test_a_deployment_is_hardened(self):
        loaded = self.loaded(
            "[django]\ndeployed = true\nsecret_key = '{KEY}'\nallowed_hosts = ['jdav-town.de']\n"
        )
        self.assertIs(loaded["DEBUG"], False)
        self.assertIs(loaded["SESSION_COOKIE_SECURE"], True)
        self.assertIs(loaded["CSRF_COOKIE_SECURE"], True)
        self.assertEqual(loaded["SECURE_HSTS_SECONDS"], 31536000)
        self.assertIs(loaded["SECURE_HSTS_INCLUDE_SUBDOMAINS"], False)
        self.assertIs(loaded["USE_X_FORWARDED_HOST"], False)
        self.assertIs(loaded["API_DOCS"], False)

    def test_the_hardening_can_be_configured(self):
        loaded = self.loaded(
            "[django]\ndeployed = true\nsecret_key = '{KEY}'\n"
            "secure_cookies = false\nhsts_seconds = 3600\nhsts_include_subdomains = true\n"
            "use_x_forwarded_host = true\n[api]\ndocs = true\n"
        )
        self.assertIs(loaded["API_DOCS"], True)
        self.assertIs(loaded["SESSION_COOKIE_SECURE"], False)
        self.assertIs(loaded["CSRF_COOKIE_SECURE"], False)
        self.assertEqual(loaded["SECURE_HSTS_SECONDS"], 3600)
        self.assertIs(loaded["SECURE_HSTS_INCLUDE_SUBDOMAINS"], True)
        self.assertIs(loaded["USE_X_FORWARDED_HOST"], True)

    def test_the_shipped_deployment_example_does_not_start(self):
        """`deploy/config/settings.toml` has no secret key until the operator sets one."""
        example = Path(settings.BASE_DIR, os.pardir, "deploy", "config", "settings.toml")
        result = self.load(example.read_text())
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("`secret_key` must be set", result.stderr)

    def test_no_configuration_does_not_start(self):
        """Without a configuration, debug is off and the secret key is `secret`."""
        result = self.load("")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("[django] debug = false, but `secret_key` must be set", result.stderr)

    def test_debug_off_without_deployed_needs_a_key_of_its_own(self):
        for toml in (
            "[django]\ndebug = false\n",
            "[django]\ndeployed = false\nsecret_key = 'secret'\n",
            "[django]\nsecret_key = '...'\n",
            "[django]\nsecret_key = 'short-but-not-a-placeholder'\n",
            "[django]\nsecret_key = 12345\n",
        ):
            with self.subTest(toml=toml):
                result = self.load(toml)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("ImproperlyConfigured", result.stderr)
                self.assertIn("[django] debug = false, but `secret_key` must be", result.stderr)

    def test_a_secret_key_of_its_own_starts_without_deployed(self):
        loaded = self.loaded("[django]\ndeployed = false\nsecret_key = '{KEY}'\n")
        self.assertIs(loaded["DEBUG"], False)

    def test_translation_commands_run_without_configuration(self):
        """The docker image compiles its catalogues before it has a configuration."""
        for command in ("compilemessages", "makemessages"):
            with self.subTest(command=command):
                self.loaded("", command)
        result = self.load("", "runserver")
        self.assertNotEqual(result.returncode, 0)

    def test_hsts_seconds_is_read_as_a_number(self):
        loaded = self.loaded("[django]\nsecret_key = '{KEY}'\nhsts_seconds = '3600'\n")
        self.assertEqual(loaded["SECURE_HSTS_SECONDS"], 3600)

    def test_hsts_seconds_that_is_not_a_number_does_not_start(self):
        result = self.load("[django]\nsecret_key = '{KEY}'\nhsts_seconds = '1y'\n")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("[django] hsts_seconds must be a whole number", result.stderr)

    def test_a_deployment_in_debug_mode_does_not_start(self):
        result = self.load("[django]\ndeployed = true\ndebug = true\nsecret_key = 'k'\n")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("ImproperlyConfigured", result.stderr)
        self.assertIn("`debug` must be false", result.stderr)


class TransportTestCase(TestCase):
    def test_x_forwarded_host_is_ignored(self):
        request = RequestFactory().get(
            "/", HTTP_HOST="testserver", HTTP_X_FORWARDED_HOST="evil.example"
        )
        self.assertEqual(request.get_host(), "testserver")

    @override_settings(USE_X_FORWARDED_HOST=True)
    def test_x_forwarded_host_is_used_when_configured(self):
        request = RequestFactory().get(
            "/", HTTP_HOST="127.0.0.1:3000", HTTP_X_FORWARDED_HOST="testserver"
        )
        self.assertEqual(request.get_host(), "testserver")

    @override_settings(SESSION_COOKIE_SECURE=True)
    def test_secure_session_cookie(self):
        def view(request):
            request.session["seen"] = True
            return HttpResponse()

        response = SessionMiddleware(view)(RequestFactory().get("/"))
        self.assertTrue(response.cookies[settings.SESSION_COOKIE_NAME]["secure"])

    @override_settings(SECURE_HSTS_SECONDS=31536000)
    def test_hsts_on_a_trusted_https_host(self):
        response = self.client.get("/", HTTP_X_FORWARDED_PROTO="https")
        self.assertEqual(response["Strict-Transport-Security"], "max-age=31536000")
        response = self.client.get("/")
        self.assertNotIn("Strict-Transport-Security", response)


@override_settings(
    FRONTEND_BASE_URL="https://jdav-town.de",
    ALLOWED_HOSTS=["jdav-town.de", "admin.jdav-town.de"],
)
class NoIndexOutsideFrontendTestCase(TestCase):
    """The old site on the administration's hostname is not indexed beside the frontend's."""

    def robots(self, host):
        middleware = NoIndexOutsideFrontendMiddleware(lambda request: HttpResponse())
        return middleware(RequestFactory().get("/", HTTP_HOST=host)).get("X-Robots-Tag")

    def test_the_administration_host_is_not_indexed(self):
        self.assertEqual(self.robots("admin.jdav-town.de"), "noindex")

    def test_the_frontend_host_is_left_alone(self):
        self.assertIsNone(self.robots("jdav-town.de"))
        self.assertIsNone(self.robots("jdav-town.de:443"))

    def test_a_refused_host_is_not_indexed(self):
        self.assertEqual(self.robots("evil.example"), "noindex")

    @override_settings(FRONTEND_BASE_URL="")
    def test_nothing_changes_while_the_old_site_serves_the_main_domain(self):
        self.assertIsNone(self.robots("admin.jdav-town.de"))

    def test_it_is_installed(self):
        self.assertIn("jdav_web.middleware.NoIndexOutsideFrontendMiddleware", settings.MIDDLEWARE)


class ViewsTestCase(TestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.user = User.objects.create_user("testuser", "test@example.com", "password")
        Link.objects.create(title="Test Link", url="https://example.com")

    @override_settings(DEBUG=True)
    def test_media_unprotected_debug_true(self):
        request = self.factory.get("/media/test.jpg")
        with patch("jdav_web.views.serve") as mock_serve:
            mock_serve.return_value = HttpResponse()
            response = media_unprotected(request, "test.jpg")
            mock_serve.assert_called_once()
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        self.assertIn("sandbox", response["Content-Security-Policy"])

    @override_settings(DEBUG=False)
    def test_media_unprotected_debug_false(self):
        request = self.factory.get("/media/test.jpg")
        response = media_unprotected(request, "test.jpg")
        self.assertEqual(response["X-Accel-Redirect"], "/protected/test.jpg")
        self.assertNotIn("Content-Type", response)

    @override_settings(DEBUG=False)
    def test_media_unprotected_with_umlauts(self):
        request = self.factory.get("/media/testäöü.jpg")
        response = media_unprotected(request, "testäöü.jpg")
        self.assertEqual(response["X-Accel-Redirect"], "/protected/test%C3%A4%C3%B6%C3%BC.jpg")
        self.assertNotIn("Content-Type", response)

    @override_settings(DEBUG=False)
    def test_media_unprotected_with_path_and_umlauts(self):
        request = self.factory.get("/media/folder/testäöü.jpg")
        response = media_unprotected(request, "folder/testäöü.jpg")
        self.assertEqual(
            response["X-Accel-Redirect"], "/protected/folder/test%C3%A4%C3%B6%C3%BC.jpg"
        )
        self.assertNotIn("Content-Type", response)

    def test_custom_app_index_with_documentation_url(self):
        request = self.factory.get("/admin/members/")
        request.user = self.user
        with patch("jdav_web.views._original_app_index") as mock_app_index:
            mock_app_index.return_value = Mock()
            custom_app_index(request, "members")
            args = mock_app_index.call_args[0]
            self.assertIn("documentation_url", args[3])

    def test_custom_app_index_without_documentation_url(self):
        request = self.factory.get("/admin/auth/")
        request.user = self.user
        with patch("jdav_web.views._original_app_index") as mock_app_index:
            mock_app_index.return_value = Mock()
            custom_app_index(request, "auth")
            args = mock_app_index.call_args[0]
            self.assertNotIn("documentation_url", args[3])

    def test_custom_admin_view(self):
        request = self.factory.get("/admin/")
        request.user = self.user
        with patch.object(admin.site, "get_app_list") as mock_get_app_list:
            mock_get_app_list.return_value = []
            response = custom_admin_view(request)
            self.assertEqual(response.status_code, 200)
            mock_get_app_list.assert_called_once_with(request)


class MediaHeadersTestCase(TestCase):
    """Uploaded files never run as active content on this origin."""

    def setUp(self):
        self.factory = RequestFactory()

    def _headers(self, path):
        with override_settings(DEBUG=False):
            return media_unprotected(self.factory.get("/media/" + path), path)

    def test_pages_are_downloaded_in_a_sandbox(self):
        for path in ("people/x.html", "images/x.svg", "attachments/x.HTM", "people/x"):
            with self.subTest(path=path):
                response = self._headers(path)
                self.assertEqual(response["Content-Disposition"], "attachment")
                self.assertEqual(response["X-Content-Type-Options"], "nosniff")
                self.assertEqual(response["Content-Security-Policy"], MEDIA_CONTENT_SECURITY_POLICY)

    def test_images_are_shown_in_a_sandbox(self):
        for path in ("people/a.jpg", "images/b.JPEG", "c.png", "d.gif", "e.webp"):
            with self.subTest(path=path):
                response = self._headers(path)
                self.assertNotIn("Content-Disposition", response)
                self.assertIn("sandbox", response["Content-Security-Policy"])

    def test_pdfs_are_shown_by_the_pdf_viewer(self):
        response = self._headers("bill_images/a.pdf")
        self.assertNotIn("Content-Disposition", response)
        self.assertNotIn("Content-Security-Policy", response)
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")

    def test_nginx_sends_the_same_policy(self):
        # nginx drops these headers across X-Accel-Redirect and sends its own.
        root = Path(settings.BASE_DIR).parent / "docker" / "production"
        for conf in ("nginx/kompass.nginx.conf", "spa/spa.nginx.conf"):
            with self.subTest(conf=conf):
                text = (root / conf).read_text()
                self.assertIn('default "{}";'.format(MEDIA_CONTENT_SECURITY_POLICY), text)
                self.assertIn("add_header X-Content-Type-Options nosniff always;", text)


class SpaProxyTestCase(TestCase):
    """The frontend's nginx hands Django what only Django can answer.

    On the frontend's domain only the paths in one nginx regex reach Django;
    everything else gets the SPA's `index.html`. A Django page missing from it
    is a dead link there, so every top-level path of the URLconf is accounted
    for here.
    """

    # Top-level path segments Django serves on the frontend's domain.
    PROXIED = {"api", "o", "accounts", "oidc", "media"}
    # Those the SPA answers instead: its router forwards the addresses of the
    # pages Django used to render (members, newsletter, login, LBAlpin, the
    # old website) and of the old admin, and the editor endpoints only serve
    # the old admin's forms on the other domain.
    SPA = {
        "kompass",
        "jet",
        "admin",
        "members",
        "newsletter",
        "login",
        "LBAlpin",
        "_nested_admin",
        "markdownx",
        "",
    }

    def setUp(self):
        conf = Path(settings.BASE_DIR).parent / "docker" / "production" / "spa" / "spa.nginx.conf"
        locations = re.findall(r'^\s*location ~ "(.*)" \{$', conf.read_text(), re.MULTILINE)
        self.assertEqual(len(locations), 1, locations)
        self.location = re.compile(locations[0])

    def proxied(self, path):
        return self.location.search(path) is not None

    def _segments(self, patterns):
        for p in patterns:
            if isinstance(p.pattern, LocalePrefixPattern):
                yield from self._segments(p.url_patterns)
            else:
                yield str(p.pattern).lstrip("^").split("/")[0]

    def test_every_top_level_path_is_accounted_for(self):
        for segment in set(self._segments(get_resolver().url_patterns)):
            with self.subTest(segment=segment):
                self.assertIn(segment, self.PROXIED | self.SPA)
                self.assertEqual(self.proxied("/{}/".format(segment)), segment in self.PROXIED)

    def test_proxied_paths_reach_django(self):
        for path in (
            "/api/members/",
            "/de/media/people/a.jpg",
            "/accounts/login/",
        ):
            with self.subTest(path=path):
                self.assertTrue(self.proxied(path))

    def test_spa_paths_stay_with_the_spa(self):
        for path in (
            "/",
            "/abmelden",
            "/kompass/members",
            "/de/kompass/members/freizeit/1/change/",
            "/members/mail/confirm",
            "/aktuelles",
            "/newsletters",
            "/newsletter/unsubscribe",
            "/de/newsletter/",
            "/LBAlpin/Programm",
            "/de/LBAlpin/Programm2025",
            "/LBAlpinx",
            "/assets/index.js",
        ):
            with self.subTest(path=path):
                self.assertFalse(self.proxied(path))


@override_settings(FRONTEND_BASE_URL="https://jdav-town.de/")
class LegacyAddressTestCase(TestCase):
    """The addresses of the pages Django used to render go to the frontend.

    Mails sent over the years link them with a key; the frontend's router maps
    each to its new page, so Django forwards the address as it is, without its
    language prefix.
    """

    def assertForwarded(self, path, target):
        response = self.client.get(path)
        self.assertRedirects(response, target, fetch_redirect_response=False)

    def test_the_self_service_links_keep_their_key(self):
        for path in (
            "/de/members/echo",
            "/de/members/waitinglist/invitation/confirm",
            "/de/members/register/download",
            "/de/newsletter/unsubscribe",
            "/de/login/register",
        ):
            with self.subTest(path=path):
                self.assertForwarded(
                    path + "?key=GEHEIM", "https://jdav-town.de" + path[3:] + "?key=GEHEIM"
                )

    def test_the_old_website(self):
        for path in ("/de/", "/de/aktuelles", "/de/gruppen/Alpenfuechse/", "/de/berichte/tour"):
            with self.subTest(path=path):
                self.assertForwarded(path, "https://jdav-town.de" + path[3:])

    def test_the_event_form(self):
        self.assertForwarded(
            "/de/LBAlpin/Programm2026", "https://jdav-town.de/LBAlpin/Programm2026"
        )

    def test_an_address_without_language_is_given_one_first(self):
        response = self.client.get("/members/echo?key=GEHEIM")
        self.assertRedirects(response, "/de/members/echo?key=GEHEIM", target_status_code=302)

    def test_django_keeps_its_own_addresses(self):
        # The website had no page below these either.
        self.assertEqual(self.client.get("/de/accounts/login/").status_code, 404)
        self.assertEqual(self.client.get("/de/static/x").status_code, 404)

    @override_settings(FRONTEND_BASE_URL="http://testserver")
    def test_not_where_the_frontend_is_this_host(self):
        # It would only come straight back.
        self.assertEqual(self.client.get("/de/members/echo?key=GEHEIM").status_code, 404)

    def test_the_admin_and_the_api_stay(self):
        self.assertEqual(self.client.get("/de/kompass/").status_code, 302)
        self.assertNotIn("jdav-town.de", self.client.get("/de/kompass/").url)
        self.assertEqual(self.client.get("/api/ping").status_code, 200)


class MarkdownxTestCase(TestCase):
    """markdownx's upload and preview were open to anyone, and took SVGs."""

    XHR = {"HTTP_X_REQUESTED_WITH": "XMLHttpRequest"}

    @classmethod
    def setUpTestData(cls):
        cls.staff = User.objects.create_user("staff", "staff@example.com", "pw", is_staff=True)

    def _upload(self, upload):
        return self.client.post("/markdownx/upload/", {"image": upload}, **self.XHR)

    def test_anonymous_cannot_upload_or_preview(self):
        response = self._upload(png_upload())
        self.assertEqual(response.status_code, 302)
        self.assertIn(settings.LOGIN_URL, response["Location"])
        response = self.client.post("/markdownx/markdownify/", {"content": "# hi"})
        self.assertEqual(response.status_code, 302)

    def test_non_staff_cannot_upload(self):
        User.objects.create_user("member", "member@example.com", "pw")
        self.client.login(username="member", password="pw")
        self.assertEqual(self._upload(png_upload()).status_code, 302)

    def test_staff_uploads_an_image_under_a_name_of_its_type(self):
        self.client.force_login(self.staff)
        response = self._upload(png_upload("x.html"))
        self.assertEqual(response.status_code, 200, response.content)
        self.assertRegex(
            response.json()["image_code"], r"^!\[\]\(/media/markdownx/[0-9a-f-]+\.png\)$"
        )

    def test_staff_cannot_upload_a_page_or_an_svg(self):
        self.client.force_login(self.staff)
        for upload in (html_upload("x.png"), svg_upload("x.svg", "image/svg+xml")):
            with self.subTest(name=upload.name):
                self.assertEqual(self._upload(upload).status_code, 400)

    def test_staff_previews(self):
        self.client.force_login(self.staff)
        response = self.client.post("/markdownx/markdownify/", {"content": "# hi"})
        self.assertEqual(response.status_code, 200)


class MediaProtectedTestCase(TestCase):
    """The staff gate on protected media.

    It used to be ``@staff_member_required``; that decorator redirects at
    ``admin:login``, which stopped reversing when the admin was unmounted, so
    the check is now spelled out against ``LOGIN_URL``.
    """

    def setUp(self):
        self.factory = RequestFactory()

    def _request(self, user):
        request = self.factory.get("/media/bills/proof.pdf")
        request.user = user
        return request

    def test_anonymous_is_redirected_to_login(self):
        response = media_protected(self._request(AnonymousUser()), "bills/proof.pdf")
        self.assertEqual(response.status_code, 302)
        # Whichever login page is configured — the OIDC provider's, or Django's
        # own form where OIDC is off. Naming one of them here pinned the test to
        # a deployment choice it does not care about.
        self.assertIn(settings.LOGIN_URL, response["Location"])

    def test_non_staff_is_redirected_to_login(self):
        user = User.objects.create_user("member", "member@example.com", "pw")
        response = media_protected(self._request(user), "bills/proof.pdf")
        self.assertEqual(response.status_code, 302)

    def test_inactive_staff_is_redirected_to_login(self):
        user = User.objects.create_user("gone", "gone@example.com", "pw")
        user.is_staff = True
        user.is_active = False
        user.save()
        response = media_protected(self._request(user), "bills/proof.pdf")
        self.assertEqual(response.status_code, 302)

    @override_settings(DEBUG=False)
    def test_staff_is_served_the_file(self):
        user = User.objects.create_user("staff", "staff@example.com", "pw")
        user.is_staff = True
        user.save()
        response = media_protected(self._request(user), "bills/proof.pdf")
        self.assertEqual(response["X-Accel-Redirect"], "/protected/bills/proof.pdf")


class BuiltinLoginPageTestCase(TestCase):
    """Whether a password form is served depends on the deployment.

    The OAuth2 authorization endpoint sends an anonymous visitor to
    ``settings.LOGIN_URL``. Where an identity provider is configured that is the
    provider's own page and this form must not exist; where one is not, Django's
    form stands in, because the admin's own login lives under ``/kompass`` —
    which the new frontend's router owns on its domain — and anything inside
    ``i18n_patterns`` is answered with a locale redirect into that router.
    """

    @override_settings(OIDC_ENABLED=True)
    def test_an_identity_provider_leaves_no_password_form_reachable(self):
        # ModelBackend is always in AUTHENTICATION_BACKENDS, so a form served
        # here would be a way around the provider's MFA and deprovisioning for
        # anyone still holding a local password.
        # The view's 404 makes LocaleMiddleware retry the prefixed path, which
        # is not mounted either; what matters is that following the whole chain
        # never arrives at something taking a password.
        page = self.client.get("/accounts/login/", follow=True)
        self.assertEqual(page.status_code, 404)
        self.assertNotContains(page, 'name="password"', status_code=404)

    @override_settings(OIDC_ENABLED=False)
    def test_without_one_the_builtin_form_renders(self):
        page = self.client.get("/accounts/login/")
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'name="username"')
        self.assertContains(page, 'name="password"')
        self.assertContains(page, "csrfmiddlewaretoken")

    @override_settings(OIDC_ENABLED=False)
    def test_the_form_signs_a_user_in(self):
        User.objects.create_user("anmelder", "anmelder@example.com", "ein-langes-pw-42")
        r = self.client.post(
            "/accounts/login/", {"username": "anmelder", "password": "ein-langes-pw-42"}
        )
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r["Location"], settings.LOGIN_REDIRECT_URL)

    @override_settings(OIDC_ENABLED=False)
    def test_the_form_is_not_behind_a_locale_prefix(self):
        # A redirect to /de/accounts/login/ would land on the frontend's router
        # when this is reached through the frontend's own domain.
        self.assertEqual(self.client.get("/de/accounts/login/").status_code, 404)


class BackChannelOAuthUrlsTestCase(TestCase):
    """The POST-only OAuth2 endpoints answer without a language prefix.

    ``/o/`` is mounted inside ``i18n_patterns``, so an unprefixed request is
    answered with a redirect to ``/de/o/...``. The Fetch standard turns a POST
    into a GET across a 302 and drops the body, so the SPA's code-for-token
    exchange arrived as a bodiless GET — an unredeemable authorization code and
    a login that could never finish.
    """

    def test_no_back_channel_endpoint_redirects_a_post(self):
        for path in ("/o/token/", "/o/revoke_token/", "/o/introspect/"):
            with self.subTest(path=path):
                res = self.client.post(path, {"client_id": settings.FRONTEND_OAUTH_CLIENT_ID})
                self.assertNotEqual(res.status_code, 302, res.get("Location", ""))

    def test_the_spa_can_exchange_its_code_on_the_unprefixed_url(self):
        # The id the provider matches on to require PKCE (see
        # `OAUTH2_PROVIDER["PKCE_REQUIRED"]`), so this exercises the SPA's own
        # flow rather than a laxer one. The redirect URI is passed explicitly:
        # the command only falls back to its development defaults when it has
        # no application to update.
        client_id = settings.FRONTEND_OAUTH_CLIENT_ID
        redirect_uri = "http://localhost:5173/callback"
        call_command(
            "ensure_frontend_oauth_app",
            "--client-id",
            client_id,
            "--redirect-uri",
            redirect_uri,
        )

        # The grant is created directly rather than driven through
        # `/o/authorize/`: that view is unchanged here and needs a signed-in
        # session, which where OIDC is configured `SessionRefresh` bounces to
        # the identity provider. What this test is about is the POST.
        verifier = "a" * 64
        challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
            .rstrip(b"=")
            .decode()
        )
        Grant.objects.create(
            user=User.objects.create_user("spa-nutzer", password="ein-langes-pw-42"),
            code="ein-einmaliger-code",
            application=Application.objects.get(client_id=client_id),
            expires=timezone.now() + timedelta(minutes=10),
            redirect_uri=redirect_uri,
            scope="profile email",
            code_challenge=challenge,
            code_challenge_method="S256",
        )

        exchanged = self.client.post(
            "/o/token/",
            {
                "grant_type": "authorization_code",
                "code": "ein-einmaliger-code",
                "redirect_uri": redirect_uri,
                "client_id": client_id,
                "code_verifier": verifier,
            },
        )
        self.assertEqual(exchanged.status_code, 200, exchanged.content)
        self.assertIn("access_token", exchanged.json())


class OAuthApplicationManagementTestCase(TestCase):
    """Only a superuser may register or manage OAuth2 clients.

    django-oauth-toolkit's application views admit any signed-in user, who
    could then register a client with the password grant or any redirect URI.
    The provider's own endpoints and a user's view of their own tokens stay as
    they were.
    """

    # The session is opened through the model backend, so where OIDC is
    # configured `SessionRefresh` does not send these GETs to the provider.
    backend = "django.contrib.auth.backends.ModelBackend"

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user("nutzer", password="ein-langes-pw-42")
        cls.superuser = User.objects.create_superuser("chef", password="ein-langes-pw-42")
        cls.application = Application.objects.create(
            name="Fremde App",
            user=cls.user,
            client_type=Application.CLIENT_CONFIDENTIAL,
            authorization_grant_type=Application.GRANT_AUTHORIZATION_CODE,
            redirect_uris="https://example.org/callback",
            client_secret="test-secret",
        )

    def management_urls(self):
        return [
            reverse("oauth2_provider:list"),
            reverse("oauth2_provider:register"),
            reverse("oauth2_provider:detail", args=[self.application.pk]),
            reverse("oauth2_provider:update", args=[self.application.pk]),
            reverse("oauth2_provider:delete", args=[self.application.pk]),
        ]

    def test_a_signed_in_user_is_refused(self):
        self.client.force_login(self.user, backend=self.backend)
        for url in self.management_urls():
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 403)
        registered = self.client.post(
            reverse("oauth2_provider:register"),
            {
                "name": "Passwort-App",
                "client_type": Application.CLIENT_CONFIDENTIAL,
                "authorization_grant_type": Application.GRANT_PASSWORD,
                "redirect_uris": "https://evil.example/callback",
                "algorithm": "",
            },
        )
        self.assertEqual(registered.status_code, 403)
        self.assertFalse(Application.objects.filter(name="Passwort-App").exists())
        deleted = self.client.post(reverse("oauth2_provider:delete", args=[self.application.pk]))
        self.assertEqual(deleted.status_code, 403)
        self.assertTrue(Application.objects.filter(pk=self.application.pk).exists())

    def test_an_anonymous_visitor_is_sent_to_sign_in(self):
        res = self.client.get(reverse("oauth2_provider:register"))
        self.assertEqual(res.status_code, 302)
        self.assertIn(settings.LOGIN_URL, res["Location"])

    def test_a_superuser_may_manage_applications(self):
        self.client.force_login(self.superuser, backend=self.backend)
        for url in (reverse("oauth2_provider:list"), reverse("oauth2_provider:register")):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_a_user_still_sees_their_own_tokens(self):
        self.client.force_login(self.user, backend=self.backend)
        res = self.client.get(reverse("oauth2_provider:authorized-token-list"))
        self.assertEqual(res.status_code, 200)

    def test_the_authorization_endpoint_is_not_restricted(self):
        self.client.force_login(self.user, backend=self.backend)
        res = self.client.get(
            reverse("oauth2_provider:authorize"),
            {
                "client_id": self.application.client_id,
                "response_type": "code",
                "redirect_uri": "https://example.org/callback",
            },
        )
        self.assertEqual(res.status_code, 200)


class FrontendAuthorizationNeedsKompassAccessTestCase(TestCase):
    """The frontend's client is only authorized for an account with Kompass access.

    The API refuses any other account's token, so none is minted for it: the
    browser's session ends and a page says why. Other clients are unaffected.
    """

    backend = "django.contrib.auth.backends.ModelBackend"
    redirect_uri = "http://localhost:5173/callback"

    @classmethod
    def setUpTestData(cls):
        call_command(
            "ensure_frontend_oauth_app",
            "--client-id",
            settings.FRONTEND_OAUTH_CLIENT_ID,
            "--redirect-uri",
            cls.redirect_uri,
        )

    def params(self):
        verifier = "w" * 64
        challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
            .rstrip(b"=")
            .decode()
        )
        return {
            "client_id": settings.FRONTEND_OAUTH_CLIENT_ID,
            "response_type": "code",
            "redirect_uri": self.redirect_uri,
            "scope": "profile email",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": "abc",
        }

    def test_an_account_without_kompass_access_is_signed_out_with_a_page(self):
        user = User.objects.create_user("aussen", password="ein-langes-pw-42")
        self.client.force_login(user, backend=self.backend)
        for request in (self.client.get, self.client.post):
            with self.subTest(method=request.__name__):
                self.client.force_login(user, backend=self.backend)
                res = request(reverse("oauth2_provider:authorize"), self.params())
                self.assertEqual(res.status_code, 403)
                self.assertTemplateUsed(res, "registration/no_access.html")
                self.assertNotIn("_auth_user_id", self.client.session)
        self.assertFalse(get_grant_model().objects.exists())

    def test_staff_is_authorized(self):
        user = User.objects.create_user("innen", password="ein-langes-pw-42", is_staff=True)
        self.client.force_login(user, backend=self.backend)
        res = self.client.get(reverse("oauth2_provider:authorize"), self.params())
        self.assertEqual(res.status_code, 302)
        self.assertTrue(res["Location"].startswith(self.redirect_uri + "?"))
        self.assertTrue(get_grant_model().objects.filter(user=user).exists())

    def test_an_anonymous_visitor_is_sent_to_sign_in(self):
        res = self.client.get(reverse("oauth2_provider:authorize"), self.params())
        self.assertEqual(res.status_code, 302)
        self.assertIn(settings.LOGIN_URL, res["Location"])


@override_settings(DEBUG=False)
class MediaAccessTestCase(TestCase):
    """Uploaded personal data is served to whoever may view its object, not to all staff."""

    def setUp(self):
        self.factory = RequestFactory()
        self.category = TrainingCategory.objects.create(name="Kurs", permission_needed=False)
        # The owner of every file below; staff, like every youth leader.
        self.owner_user = User.objects.create_user("owner", password="pw", is_staff=True)
        self.owner = self._member("Olga", user=self.owner_user)
        # A youth leader of another group: staff, but nothing to do with the owner.
        self.other_user = User.objects.create_user("other", password="pw", is_staff=True)
        self._member("Otto", user=self.other_user)
        self.admin = User.objects.create_superuser("admin", password="pw")

    def _member(self, prename, user=None, **fields):
        return Member.objects.create(
            prename=prename,
            lastname="Muster",
            birth_date=timezone.localdate(),
            email=settings.TEST_MAIL,
            gender=DIVERSE,
            user=user,
            **fields,
        )

    def _get(self, path, user=None):
        request = self.factory.get("/media/" + path)
        request.user = user or AnonymousUser()
        return media_access(request, path)

    def assertServed(self, path, user=None):
        response = self._get(path, user)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["X-Accel-Redirect"], "/protected/" + quote(path))

    def assertRedirectedToLogin(self, path, user=None):
        response = self._get(path, user)
        self.assertEqual(response.status_code, 302)
        self.assertIn(settings.LOGIN_URL, response["Location"])

    def assertNotFound(self, path, user=None):
        with self.assertRaises(Http404):
            self._get(path, user)

    def _owned_files(self):
        """One file of the owner's in each directory of personal data."""
        self.owner.registration_form.name = "registration_forms/olga.pdf"
        self.owner.save()
        MemberDocument.objects.create(member=self.owner, f="member_documents/olga.pdf")
        MemberTraining.objects.create(
            member=self.owner,
            title="Kurs",
            category=self.category,
            certificate="training_forms/olga.pdf",
        )
        statement = Statement.objects.create(short_description="Olga", created_by=self.owner)
        Bill.objects.create(
            statement=statement, short_description="Bahn", proof="bill_images/b.pdf"
        )
        message = Message.objects.create(subject="Hi", content="Hi", created_by=self.owner)
        Attachment.objects.create(msg=message, f="attachments/olga.pdf")
        return [
            "registration_forms/olga.pdf",
            "member_documents/olga.pdf",
            "training_forms/olga.pdf",
            "bill_images/b.pdf",
            "attachments/olga.pdf",
        ]

    def test_owner_and_superuser_are_served(self):
        for path in self._owned_files():
            with self.subTest(path=path):
                self.assertServed(path, self.owner_user)
                self.assertServed(path, self.admin)
        # Every file served is in the audit trail, as the object it belongs to:
        # not its path, which can hold a name ("olga"), not even in the endpoint.
        served = list(AuditEntry.objects.filter(action="media"))
        self.assertEqual(len(served), 10)
        self.assertIn(
            ("members.member", str(self.owner.pk)), {(e.model, e.object_id) for e in served}
        )
        for entry in served:
            self.assertEqual(entry.data, {})
            self.assertNotIn("olga", entry.path)

    def test_other_staff_get_not_found(self):
        for path in self._owned_files():
            with self.subTest(path=path):
                self.assertNotFound(path, self.other_user)

    def test_anonymous_and_non_staff_are_sent_to_login(self):
        member = User.objects.create_user("member", password="pw")
        for path in self._owned_files():
            with self.subTest(path=path):
                self.assertRedirectedToLogin(path)
                self.assertRedirectedToLogin(path, member)

    def test_file_without_object_is_not_found(self):
        self.assertNotFound("bill_images/guessed.pdf", self.other_user)

    def test_member_with_view_permission_on_owner_is_served(self):
        self._owned_files()
        permissions = PermissionMember.objects.create(member=self.other_user.member)
        permissions.view_members.add(self.owner)
        self.assertServed("registration_forms/olga.pdf", self.other_user)
        self.assertServed("member_documents/olga.pdf", self.other_user)
        self.assertServed("training_forms/olga.pdf", self.other_user)
        self.assertNotFound("bill_images/b.pdf", self.other_user)

    def test_unconfirmed_registration_goes_to_who_manages_registrations(self):
        kid = self._member("Kid", confirmed=False, image="people/kid.jpg")
        kid.registration_form.name = "registration_forms/kid.pdf"
        kid.save()
        MemberDocument.objects.create(member=kid, f="member_documents/kid.pdf")
        paths = ["registration_forms/kid.pdf", "member_documents/kid.pdf", "people/kid.jpg"]
        for path in paths:
            with self.subTest(path=path):
                self.assertNotFound(path, self.other_user)
        self.other_user.user_permissions.add(
            Permission.objects.get(codename="may_manage_all_registrations")
        )
        self.other_user = User.objects.get(pk=self.other_user.pk)
        for path in paths:
            with self.subTest(path=path):
                self.assertServed(path, self.other_user)
        # Not on the website until confirmed, even as a youth leader.
        Group.objects.create(name="Gruppe", show_website=True).leiters.add(kid)
        self.assertRedirectedToLogin("people/kid.jpg")

    def test_unpublished_photo_needs_permission(self):
        self._member("Kid", image="people/kid.jpg")
        self.assertRedirectedToLogin("people/kid.jpg")
        self.assertNotFound("people/kid.jpg", self.other_user)
        self.assertServed("people/kid.jpg", self.admin)

    def test_photos_shown_on_the_website_are_public(self):
        leader = self._member("Lea", image="people/lea.jpg")
        group = Group.objects.create(name="Gruppe", show_website=True)
        group.leiters.add(leader)
        tagged = self._member("Tom", image="people/tom.jpg")
        section = Section.objects.create(title="Berichte", urlname="berichte")
        post = Post.objects.create(title="Tour", urlname="tour", section=section)
        MemberOnPost.objects.create(post=post).members.add(tagged)
        in_group = self._member("Gil", image="people/gil.jpg")
        hidden = Group.objects.create(name="Versteckt", show_website=False)
        in_group.group.add(hidden)
        post.groups.add(hidden)
        for path in ("people/lea.jpg", "people/tom.jpg", "people/gil.jpg"):
            with self.subTest(path=path):
                self.assertServed(path)

    @contextmanager
    def _case_insensitive_lookups(self):
        """Have ``Member`` lookups of a file ignore case, as MySQL's usual collations do.

        SQLite compares exactly; on MySQL the database already does this (and
        ignores accents too).
        """
        real = Member._meta.base_manager
        manager = Mock()
        manager.filter = lambda **lookups: real.filter(
            **{f"{field}__iexact": value for field, value in lookups.items()}
        )
        with patch.dict(Member._meta.__dict__, {"base_manager": manager}):
            yield

    def test_names_differing_in_case_or_accents_are_different_files(self):
        # MySQL's usual collations find both rows for either name; the file
        # system serves exactly the one asked for.
        self.owner.registration_form.name = "registration_forms/anmeldeformular.pdf"
        self.owner.save()
        names = ("Anmeldeformular.pdf", "anmeldeformulär.pdf")
        for name in names:
            self._member("Sven", registration_form="registration_forms/" + name)
        with self._case_insensitive_lookups():
            self.assertServed("registration_forms/anmeldeformular.pdf", self.owner_user)
            for name in names:
                with self.subTest(name=name):
                    self.assertNotFound("registration_forms/" + name, self.owner_user)
                    self.assertServed("registration_forms/" + name, self.admin)

    def test_photo_named_like_a_published_one_is_not_public(self):
        leader = self._member("Lea", image="people/foto.jpg")
        Group.objects.create(name="Gruppe", show_website=True).leiters.add(leader)
        names = ("Foto.jpg", "fotó.jpg")
        for name in names:
            self._member("Kid", image="people/" + name)
        with self._case_insensitive_lookups():
            self.assertServed("people/foto.jpg")
            for name in names:
                with self.subTest(name=name):
                    self.assertRedirectedToLogin("people/" + name)
                    self.assertNotFound("people/" + name, self.other_user)

    def test_people_on_a_post_without_section_are_not_public(self):
        tagged = self._member("Tom", image="people/tom.jpg")
        in_group = self._member("Gil", image="people/gil.jpg")
        group = Group.objects.create(name="Versteckt", show_website=False)
        in_group.group.add(group)
        post = Post.objects.create(title="Entwurf", urlname="entwurf", section=None)
        post.groups.add(group)
        MemberOnPost.objects.create(post=post).members.add(tagged)
        for path in ("people/tom.jpg", "people/gil.jpg"):
            with self.subTest(path=path):
                self.assertRedirectedToLogin(path)

    def test_leader_of_a_hidden_group_is_not_public(self):
        leader = self._member("Lea", image="people/lea.jpg")
        Group.objects.create(name="Versteckt", show_website=False).leiters.add(leader)
        self.assertRedirectedToLogin("people/lea.jpg")

    def test_post_images_are_public(self):
        self.assertServed("images/tour.jpg")

    def test_other_files_need_kompass_access(self):
        for path in ("equipment/manuals/m.pdf", "icons/i.png", "markdownx/m.png"):
            with self.subTest(path=path):
                self.assertRedirectedToLogin(path)
                self.assertServed(path, self.other_user)

    def test_unknown_directories_are_not_served(self):
        for path in ("backup/dump.sql", "Images/tour.jpg", "People/lea.jpg"):
            with self.subTest(path=path):
                self.assertNotFound(path, self.admin)

    def test_generated_documents_are_never_served(self):
        for path in ("memberlists/termine.xlsx", "memberlists/render-x/Liste.pdf"):
            with self.subTest(path=path):
                self.assertNotFound(path, self.admin)

    def test_paths_leaving_a_directory_are_not_found(self):
        for path in (
            "images/../bill_images/b.pdf",
            "images/./x.jpg",
            "images//x.jpg",
            "people",
            "",
        ):
            with self.subTest(path=path):
                self.assertNotFound(path, self.admin)

    def test_url_is_routed_to_the_check(self):
        match = resolve("/de/media/bill_images/b.pdf")
        self.assertIs(match.func, media_access)
        self.assertEqual(match.kwargs, {"path": "bill_images/b.pdf"})


class ApiDocsTestCase(TestCase):
    def test_the_docs_can_be_turned_off(self):
        on = NinjaAPI(urls_namespace="docs-on", **docs_urls(True))
        self.assertEqual(
            [url.name for url in get_openapi_urls(on)], ["openapi-json", "openapi-view"]
        )
        off = NinjaAPI(urls_namespace="docs-off", **docs_urls(False))
        self.assertEqual(get_openapi_urls(off), [])
        # The schema the frontend is generated from is still there.
        self.assertIn("paths", off.get_openapi_schema(path_prefix="/api/"))

    def test_the_test_configuration_serves_them(self):
        self.assertTrue(settings.API_DOCS)
        self.assertEqual(self.client.get("/api/openapi.json").status_code, 200)


@override_settings(FRONTEND_BASE_URL="https://jdav-town.de/")
class FrontendUrlTagTestCase(SimpleTestCase):
    """Templates link the frontend as the mails do."""

    def test_frontend_url(self):
        rendered = Template("{% load common %}{% frontend_url '/warteliste' %}").render(Context())
        self.assertEqual(rendered, "https://jdav-town.de/warteliste")
