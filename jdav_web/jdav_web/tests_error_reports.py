import logging
import uuid
from unittest import mock

from asgiref.sync import async_to_sync
from celery import shared_task
from django.core import mail
from django.core.cache.backends.locmem import LocMemCache
from django.test import override_settings
from django.test import RequestFactory
from django.test import SimpleTestCase
from django.views.debug import get_exception_reporter_class
from mailer.lmtp import RouterHandler

from jdav_web import error_reports
from jdav_web.error_reports import AdminErrorEmailHandler
from jdav_web.error_reports import TASK_LOGGER
from jdav_web.exception_reporter import RedactingExceptionReporter
from jdav_web.exception_reporter import RedactingExceptionReporterFilter

ADMINS = [("Admin", "admin@example.org")]
LOCMEM = "django.core.mail.backends.locmem.EmailBackend"


@shared_task
def failing_task(member_id, note=""):
    raise ValueError("member {} is broken".format(member_id))


def _isolate_cache(testcase):
    """A cache of the test's own: memcached is shared by the parallel test processes,
    which report the same errors."""
    testcase.cache = LocMemCache(str(uuid.uuid4()), {})
    patcher = mock.patch("jdav_web.error_reports.cache", testcase.cache)
    patcher.start()
    testcase.addCleanup(patcher.stop)
    error_reports._reported.clear()


def _failure(message="boom"):
    try:
        raise RuntimeError(message)
    except RuntimeError as e:
        return e


@override_settings(ADMINS=ADMINS)
class ReportTestCase(SimpleTestCase):
    """Attaches a report handler, as LOGGING does in a deployment, to ``logger``."""

    logger = TASK_LOGGER

    def setUp(self):
        _isolate_cache(self)
        self.handler = AdminErrorEmailHandler(email_backend=LOCMEM)
        log = logging.getLogger(self.logger)
        log.addHandler(self.handler)
        self.addCleanup(log.removeHandler, self.handler)
        # The test configuration logs only critical records, and the console
        # need not show the expected errors.
        self.addCleanup(log.setLevel, log.level)
        self.addCleanup(setattr, log, "propagate", log.propagate)
        log.setLevel(logging.ERROR)
        log.propagate = False


class TaskFailureTestCase(ReportTestCase):
    def test_failing_task_sends_exactly_one_mail(self):
        result = failing_task.apply(args=(42,), kwargs={"note": "x" * 500})
        self.assertTrue(result.failed())
        self.assertEqual(len(mail.outbox), 1)
        report = mail.outbox[0]
        self.assertEqual(report.to, ["admin@example.org"])
        self.assertIn("jdav_web.tests_error_reports.failing_task", report.subject)
        self.assertIn("member 42 is broken", report.subject)
        self.assertIn("Arguments: (42,)", report.body)
        self.assertIn("Traceback (most recent call last)", report.body)
        self.assertIn("ValueError", report.body)
        # Arguments are shortened, not copied.
        self.assertNotIn("x" * 50, report.body)
        self.assertIn("at the earliest in 60 minutes", report.body)

    def test_nested_arguments_are_not_copied(self):
        failing_task.apply(args=(1,), kwargs={"note": {"password": "hunter2"}})
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("{'note': {...}}", mail.outbox[0].body)
        self.assertNotIn("hunter2", mail.outbox[0].body)

    def test_interval_under_a_minute_is_given_in_seconds(self):
        self.handler.interval = 30
        failing_task.apply(args=(1,))
        self.assertIn("at the earliest in 30 seconds", mail.outbox[0].body)

    def test_repeated_failure_is_reported_once_per_interval(self):
        failing_task.apply(args=(1,))
        failing_task.apply(args=(2,))
        self.assertEqual(len(mail.outbox), 1)

    def test_failure_is_reported_again_after_the_interval(self):
        with mock.patch("jdav_web.error_reports.time.monotonic", return_value=0):
            failing_task.apply(args=(1,))
        self.cache.clear()
        with mock.patch("jdav_web.error_reports.time.monotonic", return_value=3600):
            failing_task.apply(args=(1,))
        self.assertEqual(len(mail.outbox), 2)

    def test_interval_zero_reports_every_failure(self):
        self.handler.interval = 0
        for member_id in range(3):
            failing_task.apply(args=(member_id,))
        self.assertEqual(len(mail.outbox), 3)

    def test_different_tasks_are_reported_separately(self):
        failing_task.apply(args=(1,))
        error_reports.report_task_failure(sender=None, task_id="1", exception=_failure())
        self.assertEqual(len(mail.outbox), 2)

    @override_settings(ADMINS=[])
    def test_no_admins_no_mail(self):
        failing_task.apply(args=(1,))
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(error_reports._reported, {})


class NoLoopTestCase(ReportTestCase):
    def test_failing_report_mail_does_not_loop(self):
        """A relay that is down: the report fails silently and nothing is reported about it."""
        self.handler.email_backend = "django.core.mail.backends.smtp.EmailBackend"
        with mock.patch("django.core.mail.backends.smtp.smtplib.SMTP") as smtp:
            smtp.side_effect = OSError("relay down")
            for _ in range(3):
                failing_task.apply(args=(1,))
        smtp.assert_called_once()
        # A relay that hangs must not block the LMTP event loop for long.
        self.assertEqual(smtp.call_args.kwargs["timeout"], error_reports.SMTP_TIMEOUT)
        self.assertEqual(len(mail.outbox), 0)

    def test_error_logged_while_reporting_is_not_reported(self):
        def send_messages(messages):
            logging.getLogger(TASK_LOGGER).error("failure inside the mail backend")
            return len(messages)

        with mock.patch(
            "django.core.mail.backends.locmem.EmailBackend.send_messages",
            side_effect=send_messages,
        ) as send:
            failing_task.apply(args=(1,))
        send.assert_called_once()

    def test_unexpected_error_goes_to_handle_error(self):
        with mock.patch.object(self.handler, "handleError") as handle_error:
            with mock.patch("django.core.mail.get_connection", side_effect=ImportError):
                failing_task.apply(args=(1,))
        handle_error.assert_called_once()
        self.assertEqual(len(mail.outbox), 0)


class DeduplicationTestCase(SimpleTestCase):
    def setUp(self):
        _isolate_cache(self)

    def test_cache_shares_reports_between_processes(self):
        self.assertTrue(error_reports.first_in_interval("sig", 3600))
        error_reports._reported.clear()  # another process
        self.assertFalse(error_reports.first_in_interval("sig", 3600))

    def test_without_cache_each_process_still_reports_once(self):
        # What PyMemcacheCache does with ignore_exc when memcached cannot be
        # reached: no exception, add() is False and get() is None.
        with (
            mock.patch.object(self.cache, "add", return_value=False),
            mock.patch.object(self.cache, "get", return_value=None),
        ):
            self.assertTrue(error_reports.first_in_interval("sig", 3600))
            self.assertFalse(error_reports.first_in_interval("sig", 3600))
            error_reports._reported.clear()  # another process
            self.assertTrue(error_reports.first_in_interval("sig", 3600))

    def test_cache_that_raises_does_not_stop_the_report(self):
        with mock.patch.object(self.cache, "add", side_effect=ConnectionRefusedError):
            self.assertTrue(error_reports.first_in_interval("sig", 3600))
            self.assertFalse(error_reports.first_in_interval("sig", 3600))

    def test_signature_ignores_the_arguments_of_the_message(self):
        def record(address):
            return logging.LogRecord(
                "mailer.lmtp", logging.ERROR, __file__, 1, "Failed for %s.", (address,), None
            )

        self.assertEqual(
            error_reports.signature(record("a@example.org")),
            error_reports.signature(record("b@example.org")),
        )

    def test_signature_tells_exceptions_apart(self):
        def record(exc):
            return logging.LogRecord(
                "mailer.lmtp", logging.ERROR, __file__, 1, "Failed.", (), (type(exc), exc, None)
            )

        self.assertNotEqual(
            error_reports.signature(record(_failure())),
            error_reports.signature(record(ValueError())),
        )

    def test_long_subject_is_shortened(self):
        handler = AdminErrorEmailHandler(email_backend=LOCMEM)
        record = logging.LogRecord("x", logging.ERROR, __file__, 1, "a\n" * 200, (), None)
        with override_settings(ADMINS=ADMINS):
            handler.emit(record)
        self.assertEqual(len(mail.outbox), 1)
        self.assertLess(len(mail.outbox[0].subject), 200)
        self.assertTrue(mail.outbox[0].subject.endswith("…"))

    def test_duration(self):
        self.assertEqual(error_reports.duration(1), "1 second")
        self.assertEqual(error_reports.duration(59), "59 seconds")
        self.assertEqual(error_reports.duration(60), "1 minute")
        self.assertEqual(error_reports.duration(3600), "60 minutes")


class Envelope:
    mail_from = "max@outside.example"
    content = original_content = b"Subject: secret\n\nThe body of the message\n"

    def __init__(self):
        self.rcpt_tos = ["foobar@club.example"]


class LmtpErrorTestCase(ReportTestCase):
    logger = "mailer.lmtp"

    def test_lmtp_error_is_reported_without_the_message(self):
        with mock.patch("mailer.lmtp._in_thread", side_effect=RuntimeError("db down")):
            reply = async_to_sync(RouterHandler().handle_DATA)(None, None, Envelope())
        self.assertTrue(reply.startswith("451"))
        self.assertEqual(len(mail.outbox), 1)
        report = mail.outbox[0]
        self.assertIn("foobar@club.example", report.subject)
        self.assertIn("db down", report.body)
        self.assertNotIn("body of the message", report.body)
        self.assertNotIn("secret", report.body)

    def test_repeated_lmtp_error_is_reported_once(self):
        with mock.patch("mailer.lmtp._in_thread", side_effect=RuntimeError("db down")):
            for _ in range(3):
                async_to_sync(RouterHandler().handle_DATA)(None, None, Envelope())
        self.assertEqual(len(mail.outbox), 1)


class SettingsTestCase(SimpleTestCase):
    def test_loggers_are_configured(self):
        from django.conf import settings

        for name in (TASK_LOGGER, "mailer.lmtp", "mail.log"):
            self.assertIn(name, settings.LOGGING["loggers"])
        handler = settings.LOGGING["handlers"]["report_worker_errors"]
        # Never through Celery: a failing mail task would report itself.
        self.assertNotIn("Celery", handler["email_backend"])
        self.assertIsInstance(handler["interval"], int)


class RequestErrorReportTestCase(SimpleTestCase):
    """The admins' mail about an error in a request leaves out the keys of links."""

    def report(self, path, **headers):
        request = RequestFactory().get(path, **headers)
        error = _failure()
        reporter = get_exception_reporter_class(request)(
            request, type(error), error, error.__traceback__, is_email=True
        )
        return reporter.get_traceback_text()

    def test_secret_query_parameters_are_redacted(self):
        text = self.report(
            "/api/members/public/echo?key=0f1e2d3c&page=2",
            HTTP_REFERER="https://kompass.example/echo?key=0f1e2d3c",
        )
        self.assertNotIn("0f1e2d3c", text)
        self.assertIn("http://testserver/api/members/public/echo?key=***&page=2", text)
        self.assertIn("key = '***'", text)
        self.assertIn("QUERY_STRING = 'key=***&page=2'", text)
        self.assertIn("HTTP_REFERER = 'https://kompass.example/echo?key=***'", text)
        # What is no secret stays, for whoever looks into the error.
        self.assertIn("page = '2'", text)

    def test_a_request_without_a_query_string_is_reported_as_is(self):
        text = self.report("/api/members/", HTTP_REFERER="https://kompass.example/members")
        self.assertIn("Request URL: http://testserver/api/members/\n", text)
        self.assertIn("HTTP_REFERER = 'https://kompass.example/members'", text)
        self.assertIn("No GET data", text)

    def test_a_report_without_a_request(self):
        error = _failure("no request")
        reporter = RedactingExceptionReporter(
            None, type(error), error, error.__traceback__, is_email=True
        )
        self.assertIn("Request data not supplied", reporter.get_traceback_text())


def _failing_view(request, key, page):
    raise RuntimeError("boom")


class FrameVariablesTestCase(SimpleTestCase):
    """With ``error_report_include_html``, the frames' variables leave out the keys too."""

    def report(self, request, **kwargs):
        try:
            _failing_view(request, **kwargs)
        except RuntimeError as e:
            error = e
        reporter = get_exception_reporter_class(request)(
            request, type(error), error, error.__traceback__, is_email=True
        )
        return reporter.get_traceback_html()

    def test_the_request_and_the_view_arguments_are_redacted(self):
        request = RequestFactory().get("/api/members/public/echo?key=0f1e2d3c&page=2")
        html = self.report(request, key="0f1e2d3c", page="2")
        self.assertNotIn("0f1e2d3c", html)
        # The request is still told, with its link.
        self.assertIn("/api/members/public/echo?key=***&amp;page=2", html)

    def test_secret_path_parameters_are_redacted(self):
        request = RequestFactory().get("/api/members/public/echo/5a6b7c8d")
        request.resolver_match = mock.Mock(kwargs={"key": "5a6b7c8d"})
        html = self.report(request, key="5a6b7c8d", page="2")
        self.assertNotIn("5a6b7c8d", html)
        self.assertIn("at /api/members/public/echo/***", html)

    def test_variables_without_a_secret_stay(self):
        request = RequestFactory().get("/api/members/?page=2")
        html = self.report(request, key="", page="seite-zwei")
        self.assertIn("seite-zwei", html)
        self.assertIn("/api/members/?page=2", html)

    def test_a_report_without_a_request(self):
        filter = RedactingExceptionReporterFilter()
        try:
            _failing_view(None, key="0f1e2d3c", page="seite-zwei")
        except RuntimeError as e:
            tb = e.__traceback__.tb_next
        variables = dict(filter.get_traceback_frame_variables(None, tb.tb_frame))
        self.assertEqual(variables["key"], "***")
        self.assertEqual(variables["page"], "seite-zwei")
