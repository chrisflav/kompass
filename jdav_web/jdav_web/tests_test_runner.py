"""The test run itself: its settings, and that every test module is run."""

import importlib
import os
import pkgutil
import tempfile
import unittest

from django.conf import settings
from django.test import SimpleTestCase

from jdav_web.test_runner import KompassParallelTestSuite

# Test packages whose modules are not named ``test*.py``: discovery finds their
# tests only through the star imports in the package's ``__init__``.
STAR_IMPORTED_PACKAGES = ["finance.tests", "logindata.tests", "mailer.tests", "members.tests"]


class TestSettingsTestCase(SimpleTestCase):
    def test_passwords_are_hashed_fast(self):
        self.assertEqual(
            settings.PASSWORD_HASHERS, ["django.contrib.auth.hashers.MD5PasswordHasher"]
        )

    def test_pages_are_not_cached_from_one_test_to_the_next(self):
        self.assertEqual(settings.CACHE_MIDDLEWARE_SECONDS, 0)

    def test_media_goes_to_a_directory_of_the_run(self):
        self.assertTrue(settings.MEDIA_ROOT.startswith(tempfile.gettempdir()))
        self.assertIn("kompass-test-media-", os.path.basename(settings.MEDIA_ROOT))

    def test_a_spawned_worker_gets_the_settings_too(self):
        self.addCleanup(delattr, settings, "KOMPASS_TEST_RUNNER_PROBE")
        KompassParallelTestSuite.process_setup({"KOMPASS_TEST_RUNNER_PROBE": "set"})
        self.assertEqual(settings.KOMPASS_TEST_RUNNER_PROBE, "set")


class DiscoveryTestCase(SimpleTestCase):
    def test_every_test_class_is_star_imported(self):
        """A module missing from ``__init__``, or a class shadowed by another of
        the same name, would never run, and nothing else would say so."""
        loader = unittest.TestLoader()
        for package_name in STAR_IMPORTED_PACKAGES:
            package = importlib.import_module(package_name)
            for info in pkgutil.iter_modules(package.__path__):
                module = importlib.import_module("{}.{}".format(package_name, info.name))
                for name, value in vars(module).items():
                    if (
                        isinstance(value, type)
                        and issubclass(value, unittest.TestCase)
                        and value.__module__ == module.__name__
                        and loader.getTestCaseNames(value)
                    ):
                        with self.subTest(test_case="{}.{}".format(module.__name__, name)):
                            self.assertIs(getattr(package, name, None), value)
