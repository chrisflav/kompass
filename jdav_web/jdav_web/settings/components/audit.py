# ruff: noqa F821

# The audit trail (`audit` app): how long it is kept, and what it leaves out.
# Every entry is kept for retention_days, reads only for read_retention_days
# (they are by far the most, and the most personal); 0 keeps them for good.
AUDIT_RETENTION_DAYS = as_int(
    get_var("audit", "retention_days", default=365), "[audit] retention_days"
)
AUDIT_READ_RETENTION_DAYS = as_int(
    get_var("audit", "read_retention_days", default=90), "[audit] read_retention_days"
)

# A list read records the ids it returned, up to this many; a longer one
# records the filter and the count instead.
AUDIT_MAX_LIST_IDS = as_int(get_var("audit", "max_list_ids", default=1000), "[audit] max_list_ids")

# Reads are written in batches across requests (one insert for this many, or
# once the oldest waited this many seconds), so a read costs no insert of its
# own. 0 writes each request's reads at its end.
AUDIT_READ_BUFFER_SIZE = as_int(
    get_var("audit", "read_buffer_size", default=100), "[audit] read_buffer_size"
)
AUDIT_READ_BUFFER_SECONDS = as_int(
    get_var("audit", "read_buffer_seconds", default=10), "[audit] read_buffer_seconds"
)

# Models (`app_label.model_name`) or whole apps not recorded: logs of their
# own, rows rewritten on every sign-in or beat tick, and the trail itself.
AUDIT_EXCLUDED_MODELS = [
    "audit",
    "admin.logentry",
    "auth.permission",
    "contenttypes",
    "sessions",
    "django_celery_beat",
    "oauth2_provider.accesstoken",
    "oauth2_provider.refreshtoken",
    "oauth2_provider.grant",
    "oauth2_provider.idtoken",
    "mailer.deliveryattempt",
    # One row per notified member: notify records ``notification.sent`` with counts instead.
    "notify.notificationdelivery",
    "notify.notificationoptout",
] + list(get_var("audit", "excluded_models", default=[]))
