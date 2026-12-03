# ruff: noqa F821

# Database
# https://docs.djangoproject.com/en/1.10/ref/settings/#databases

# `engine` selects the database backend: `django.db.backends.mysql` (the default, MySQL and
# MariaDB), `django.db.backends.postgresql`, or `django.db.backends.sqlite3`, which the test
# path uses with a file under /tmp, so that it needs no database server. The drivers for the
# first two, `mysqlclient` and `psycopg`, are both dependencies.
DATABASE_ENGINE = get_var("database", "engine", default="django.db.backends.mysql")
# The port the server listens on by default, for each engine that has one.
DATABASE_DEFAULT_PORTS = {
    "django.db.backends.mysql": 3306,
    "django.db.backends.postgresql": 5432,
}

DATABASES = {
    "default": {
        "ENGINE": DATABASE_ENGINE,
        "NAME": get_var("database", "database", default="kompass"),
        "USER": get_var("database", "user", default="kompass"),
        "PASSWORD": get_var("database", "password", default="secret"),
        "HOST": get_var("database", "host", default="db"),
        "PORT": get_var(
            "database", "port", default=DATABASE_DEFAULT_PORTS.get(DATABASE_ENGINE, "")
        ),
        # Keep a connection open for this many seconds instead of opening one per
        # request (0 does that). Django holds one connection per thread, so this
        # costs at most one per uwsgi thread and celery process.
        "CONN_MAX_AGE": int(get_var("database", "conn_max_age", default=60)),
        # Check a reused connection before a request uses it, so one the server
        # dropped in the meantime (a restart, `wait_timeout`) is replaced instead
        # of failing that request.
        "CONN_HEALTH_CHECKS": as_bool(get_var("database", "conn_health_checks", default=True)),
        # Passed to the driver as they are, so they are specific to the engine: e.g.
        # `charset` or `init_command` for MySQL, `sslmode` for PostgreSQL. None by default.
        "OPTIONS": get_var("database", "options", default={}),
    }
}
