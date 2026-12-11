"""The test runner, which gives a test run the settings that only a test run may have.

They are applied here rather than in the settings modules, which cannot tell a
test run from any other: the run of ``manage.py test`` and each of its parallel
worker processes get them, whatever command line or tool started the run.
"""

import shutil
import tempfile

from django.conf import settings
from django.test.runner import DiscoverRunner
from django.test.runner import ParallelTestSuite
from django.test.utils import override_settings


def test_settings(media_root):
    return {
        # The test suite creates a few thousand users and OAuth applications,
        # and bcrypt is slow on purpose: hashing their passwords and client
        # secrets took over 90 % of the suite's time. MD5 is fast and unfit for
        # anything but a throwaway test database.
        "PASSWORD_HASHERS": ["django.contrib.auth.hashers.MD5PasswordHasher"],
        # The page cache outlives each test's rollback: an anonymous GET of a URL
        # one test requested a moment before got that test's page, whatever the
        # database now holds.
        "CACHE_MIDDLEWARE_SECONDS": 0,
        # The same for the public API's cache, which memcached even shares
        # between the parallel workers and their databases. Its own tests
        # turn it on.
        "PUBLIC_API_CACHE_SECONDS": 0,
        # Uploads and generated documents go to a directory of the run's own,
        # removed when it ends, not to the media directory of the checkout.
        "MEDIA_ROOT": media_root,
        # A task is run in the test's process when it is queued: there is no
        # broker. Tasks queued after a commit, like ``notify.emit``'s, run
        # when a test runs the commit callbacks.
        "CELERY_ALWAYS_EAGER": True,
    }


class KompassParallelTestSuite(ParallelTestSuite):
    def process_setup(*overrides):
        """Apply the run's settings in a worker started with ``spawn``.

        Such a worker imports the settings afresh and does not inherit the
        runner's overrides; one started with ``fork`` does. This runs before
        ``django.setup()``, when nothing has read the settings yet.
        """
        for name, value in overrides[0].items():
            setattr(settings, name, value)


class KompassTestRunner(DiscoverRunner):
    parallel_test_suite = KompassParallelTestSuite

    def setup_test_environment(self, **kwargs):
        super().setup_test_environment(**kwargs)
        self.media_root = tempfile.mkdtemp(prefix="kompass-test-media-")
        self.test_settings = test_settings(self.media_root)
        self.overridden_settings = override_settings(**self.test_settings)
        self.overridden_settings.enable()

    def teardown_test_environment(self, **kwargs):
        self.overridden_settings.disable()
        shutil.rmtree(self.media_root, ignore_errors=True)
        super().teardown_test_environment(**kwargs)

    def build_suite(self, *args, **kwargs):
        suite = super().build_suite(*args, **kwargs)
        if isinstance(suite, ParallelTestSuite):
            suite.process_setup_args = (self.test_settings,)
        return suite
