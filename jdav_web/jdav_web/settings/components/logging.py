# ruff: noqa F821

DJANGO_LOG_LEVEL = get_var("logging", "django_level", default="INFO")
ROOT_LOG_LEVEL = get_var("logging", "level", default="INFO")
LOG_ERROR_TO_EMAIL = get_var("logging", "email_admins", default=False)
LOG_EMAIL_BACKEND = (
    EMAIL_BACKEND if LOG_ERROR_TO_EMAIL else "django.core.mail.backends.console.EmailBackend"
)
LOG_ERROR_INCLUDE_HTML = get_var("logging", "error_report_include_html", default=False)

# Errors in the Celery worker and the LMTP mail router go to the admins as well
# (see jdav_web/error_reports.py), unless `email_worker_errors` is off. They are
# sent synchronously: through Celery, a failing mail task would report itself
# for as long as the relay is down. And at most one mail per kind of error and
# `error_email_interval` seconds; 0 mails every occurrence.
LOG_WORKER_ERRORS_TO_EMAIL = LOG_ERROR_TO_EMAIL and as_bool(
    get_var("logging", "email_worker_errors", default=True)
)
LOG_WORKER_EMAIL_BACKEND = (
    "django.core.mail.backends.smtp.EmailBackend"
    if EMAIL_BACKEND == "djcelery_email.backends.CeleryEmailBackend"
    else EMAIL_BACKEND
)
LOG_WORKER_ERROR_INTERVAL = as_int(
    get_var("logging", "error_email_interval", default=3600), "[logging] error_email_interval"
)
LOG_WORKER_ERROR_HANDLERS = ["report_worker_errors"] if LOG_WORKER_ERRORS_TO_EMAIL else []

# The error mails of requests leave out the keys of secret links, see
# jdav_web/exception_reporter.py.
DEFAULT_EXCEPTION_REPORTER = "jdav_web.exception_reporter.RedactingExceptionReporter"
DEFAULT_EXCEPTION_REPORTER_FILTER = "jdav_web.exception_reporter.RedactingExceptionReporterFilter"

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {
        "require_debug_false": {
            "()": "django.utils.log.RequireDebugFalse",
        },
        "require_debug_true": {
            "()": "django.utils.log.RequireDebugTrue",
        },
    },
    "formatters": {
        "simple": {
            "format": "[{asctime}: {levelname}/{name}] {message}",
            "style": "{",
        },
        "verbose": {
            "format": "[{asctime}: {levelname}/{name}] {pathname}:{lineno} {message}",
            "style": "{",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "simple",
        },
        "console_verbose": {
            "class": "logging.StreamHandler",
            "formatter": "verbose",
            "level": "ERROR",
        },
        "mail_admins": {
            "level": "ERROR",
            "class": "django.utils.log.AdminEmailHandler",
            "email_backend": LOG_EMAIL_BACKEND,
            "include_html": LOG_ERROR_INCLUDE_HTML,
            "filters": ["require_debug_false"],
        },
        "report_worker_errors": {
            "()": "jdav_web.error_reports.AdminErrorEmailHandler",
            "email_backend": LOG_WORKER_EMAIL_BACKEND,
            "interval": LOG_WORKER_ERROR_INTERVAL,
            "filters": ["require_debug_false"],
        },
    },
    "root": {
        "handlers": ["console"],
        "level": ROOT_LOG_LEVEL,
    },
    "loggers": {
        "django": {
            "handlers": ["console", "mail_admins"],
            "level": DJANGO_LOG_LEVEL,
            "propagate": False,
        },
        # Failed Celery tasks (logged by report_task_failure), the LMTP router
        # and aiosmtpd, which runs it. They still reach the console through the
        # root logger.
        "jdav_web.tasks": {"handlers": LOG_WORKER_ERROR_HANDLERS, "level": "ERROR"},
        "mailer.lmtp": {"handlers": LOG_WORKER_ERROR_HANDLERS},
        "mail.log": {"handlers": LOG_WORKER_ERROR_HANDLERS},
    },
}
