# ruff: noqa F821

# Email setup

EMAIL_HOST = get_var("mail", "host", default="localhost")
EMAIL_PORT = get_var("mail", "port", default=587 if deployed else 25)
EMAIL_HOST_USER = get_var("mail", "user", default="user")
EMAIL_HOST_PASSWORD = get_var("mail", "password", default="secret")
EMAIL_USE_TLS = get_var("mail", "tls", default=True if deployed else False)

# Use console backend if configured, otherwise use Celery backend
EMAIL_USE_CONSOLE_BACKEND = get_var("mail", "use_console_backend", default=False)
if EMAIL_USE_CONSOLE_BACKEND:  # pragma: no cover
    EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
else:
    EMAIL_BACKEND = "djcelery_email.backends.CeleryEmailBackend"

# Celery Email Setup

CELERY_EMAIL_TASK_CONFIG = {
    "rate_limit": "10/m"  # * CELERY_EMAIL_CHUNK_SIZE (default: 10)
}

DEFAULT_SENDING_MAIL = get_var("mail", "default_sending_address", default="kompass@localhost")
DEFAULT_SENDING_NAME = get_var("mail", "default_sending_name", default="Kompass")

# Incoming mail routing
#
# Postfix delivers incoming mail here over LMTP instead of to dovecot, and
# kompass resolves the recipients itself. See mailer/lmtp.py.

LMTP_HOST = get_var("mail", "lmtp_host", default="0.0.0.0")
LMTP_PORT = get_var("mail", "lmtp_port", default=8024)

# The authserv-id our MTA writes into the Authentication-Results headers it
# adds. Sender restrictions on lists only trust results carrying this id, so
# the MTA must strip any such header from incoming mail. Unset, every sender
# to a restricted list is refused. See docs mail_routing.rst.
MAIL_AUTHSERV_ID = get_var("mail", "authserv_id", default="")

# Envelope senders of forwarded copies are <local_part>+<token>@DOMAIN, which
# postfix splits on its recipient_delimiter and routes back to us.
MAIL_BOUNCE_LOCAL_PART = get_var("mail", "bounce_local_part", default="bounce")

# Local parts no login may have as its username, because mail to them belongs
# to the operators: certificate authorities validate domains through admin@,
# hostmaster@ or postmaster@ (CA/B Forum baseline requirements), abuse and
# DMARC reports go to abuse@ and dmarc@, and RFC 2142 names the rest. The
# bounce local part and the local parts of the configured section and sending
# addresses are reserved as well, whatever this list says.
MAIL_RESERVED_LOCAL_PARTS = get_var(
    "mail",
    "reserved_local_parts",
    default=[
        "abuse",
        "admin",
        "administrator",
        "dmarc",
        "hostmaster",
        "mailer-daemon",
        "noc",
        "no-reply",
        "noreply",
        "postmaster",
        "root",
        "security",
        "ssladmin",
        "webmaster",
    ],
)

# How many external addresses a configured address may forward to. Each one
# gets a copy of every message, so the cap bounds what a single address sends.
MAIL_MAX_EXTERNAL_FORWARDS = get_var("mail", "max_external_forwards", default=10)

# Appended to the author's name in the rewritten From, as mailing lists do.
MAIL_MUNGE_DISPLAY_SUFFIX = get_var("mail", "munge_display_suffix", default="via Kompass")

# How long a delivered copy suppresses a repeat of the same Message-ID. Long
# enough to cover an MTA's retries, short enough that a sender reusing an id
# is not silenced forever.
MAIL_DUPLICATE_WINDOW_DAYS = get_var("mail", "duplicate_window_days", default=7)

# How long the record of a forwarded copy is kept (the delivery log). A copy is
# kept at least for duplicate_window_days, which it is needed for, and bounces
# for older copies are ignored.
MAIL_DELIVERY_ATTEMPT_RETENTION_DAYS = get_var(
    "mail", "delivery_attempt_retention_days", default=90
)

# Permanent bounces tolerated before an address stops being delivered to.
MAIL_HARD_BOUNCE_LIMIT = get_var("mail", "hard_bounce_limit", default=3)

# Guard against forwarding loops and oversized messages. The LMTP endpoint
# refuses anything above max_message_size; an address with more than one
# target, where every byte goes out once per target, anything above
# max_list_message_size.
MAIL_MAX_RECEIVED_HEADERS = get_var("mail", "max_received_headers", default=25)
MAIL_MAX_MESSAGE_SIZE = get_var("mail", "max_message_size", default=52428800)
MAIL_MAX_LIST_MESSAGE_SIZE = get_var("mail", "max_list_message_size", default=10485760)

# Forwarded copies per hour, per envelope sender and per local address. Mail
# beyond that is deferred and the MTA delivers it later. 0 disables a limit.
MAIL_SENDER_COPIES_PER_HOUR = get_var("mail", "sender_copies_per_hour", default=1000)
MAIL_ADDRESS_COPIES_PER_HOUR = get_var("mail", "address_copies_per_hour", default=2000)

# Notifications (#28): a rule that would send more mails than this in one hour
# sends the rest of that hour's in the next daily digest.
NOTIFY_MAX_PER_RULE_PER_HOUR = get_var("notify", "max_per_rule_per_hour", default=50)
