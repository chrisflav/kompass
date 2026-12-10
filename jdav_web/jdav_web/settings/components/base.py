# ruff: noqa F821

import sys

# A production instance. Enables the checks and the transport hardening below.
deployed = as_bool(get_var("django", "deployed", default=False))

# Build paths inside the project like this: os.path.join(BASE_DIR, ...)
BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# SECURITY WARNING: keep the secret key used in production secret!
SECRET_KEY = get_var("django", "secret_key", default="secret")

# SECURITY WARNING: don't run with debug turned on in production!
DEBUG = as_bool(get_var("django", "debug", default=False))

ALLOWED_HOSTS = get_var("django", "allowed_hosts", default=[])

# Outside debug mode, Kompass does not start without a secret key of its own; a
# deployment does not start in debug mode either.
check_deployment(deployed, DEBUG, SECRET_KEY, command=sys.argv[1] if len(sys.argv) > 1 else None)

# Visitors reach a deployment over HTTPS only (TLS is terminated by the proxy in
# front of nginx), so its cookies are marked `Secure` and browsers never send
# them over plain HTTP. Turn off only for a deployment served without TLS.
SESSION_COOKIE_SECURE = as_bool(get_var("django", "secure_cookies", default=deployed))
CSRF_COOKIE_SECURE = SESSION_COOKIE_SECURE
# Strict-Transport-Security, for the responses Django sees as HTTPS: those to
# the hosts in `trust_forwarded_proto_hosts`. For the other hosts, let the TLS
# proxy send it. 0 sends no header.
SECURE_HSTS_SECONDS = as_int(
    get_var("django", "hsts_seconds", default=31536000 if deployed else 0), "[django] hsts_seconds"
)
SECURE_HSTS_INCLUDE_SUBDOMAINS = as_bool(
    get_var("django", "hsts_include_subdomains", default=False)
)

# hostname and base url
HOST = get_var("django", "host", default="localhost:8000")
PROTOCOL = get_var("django", "protocol", default="https")
BASE_URL = get_var("django", "base_url", default=HOST)
# Where the frontend is served, e.g. "https://kompass.example.org". Every link
# in outgoing mail goes there (see `mailer.mailutils.frontend_url`). The SPA
# serves the main domain by default, so that is the default too; in debug mode,
# the frontend's dev server (`npm run dev` in frontend/). It must not be empty:
# the system check `mailer.E001` refuses an explicit empty value.
FRONTEND_BASE_URL = get_var(
    "django",
    "frontend_base_url",
    default="http://localhost:5173" if DEBUG else "{}://{}".format(PROTOCOL, BASE_URL),
)

# Define media paths e.g. for image storage
MEDIA_URL = "/media/"
MEDIA_ROOT = get_var(
    "django", "media_root", default=os.path.join((os.path.join(BASE_DIR, os.pardir)), "media")
)

# Use Open ID Connect if possible
OIDC_ENABLED = get_var("oidc", "enabled", default=False)

# default primary key auto field type
DEFAULT_AUTO_FIELD = "django.db.models.AutoField"

# prevent large files from being unreadable by the server
# see
# https://stackoverflow.com/questions/51439689/django-nginx-error-403-forbidden-when-serving-media-files-over-some-size
FILE_UPLOAD_PERMISSIONS = 0o644

# Take the host from `X-Forwarded-Host` instead of `Host`. Only for a reverse
# proxy that rewrites `Host` and sets `X-Forwarded-Host` (e.g. Apache's
# `ProxyPass` without `ProxyPreserveHost On`); otherwise the client chooses the
# host Django believes it was asked for.
USE_X_FORWARDED_HOST = as_bool(get_var("django", "use_x_forwarded_host", default=False))

# How many reverse proxies in front of Django append to `X-Forwarded-For`, and
# so how far from its end the client's own address is read (see
# `contrib.ratelimit.client_ip`). The rate limits key on that address, and any
# entry before the trusted ones is whatever the client chose to send. The
# shipped nginx resolves the client behind the TLS proxy itself and replaces
# the header with that one address, hence 1. `0` ignores the header and uses
# the connecting address, for a Django reached without any proxy.
NUM_PROXIES = get_var("django", "num_proxies", default=1)
# The same count for anything that asks django-ninja's own `get_ident`.
NINJA_NUM_PROXIES = NUM_PROXIES

# TLS is terminated by the reverse proxy in front of nginx, so Django sees a
# plain HTTP request and would judge an `https://` Origin to be a mismatch.
# Trusting the proxy's own header tells the two apart — but `SECURE_PROXY_SSL_HEADER`
# would do so for *every* domain this process serves, including ones that have
# always run without it, which silently tightens their CSRF Referer checking.
# So the trust is named per host and applied by middleware instead.
TRUST_FORWARDED_PROTO_HOSTS = list(get_var("django", "trust_forwarded_proto_hosts", default=[]))

# Origins whose forms Django accepts POSTs from, as "https://host" entries. A
# second frontend domain proxying `/o/` needs to be listed here: the OAuth login
# form is served under that domain and posted back to it.
CSRF_TRUSTED_ORIGINS = list(get_var("django", "csrf_trusted_origins", default=[]))

# Application definition

INSTALLED_APPS = [
    "test_data.apps.TestDataConfig",
    "logindata.apps.LoginDataConfig",
    "contrib.apps.ContribConfig",
    "audit.apps.AuditConfig",
    "startpage.apps.StartpageConfig",
    "material.apps.MaterialConfig",
    "equipment.apps.EquipmentConfig",
    "members.apps.MembersConfig",
    "mailer.apps.MailerConfig",
    "finance.apps.FinanceConfig",
    "ludwigsburgalpin.apps.LudwigsburgalpinConfig",
    "feedback.apps.FeedbackConfig",
    "markdownify.apps.MarkdownifyConfig",
    "markdownx",
    "djcelery_email",
    "nested_admin",
    "django_celery_beat",
    "mozilla_django_oidc",
    "rules",
    "jet",
    "oauth2_provider",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
]

MIDDLEWARE = [
    "django.middleware.cache.UpdateCacheMiddleware",
    # Outermost but for the cache: writes the request's audit trail last.
    "audit.middleware.AuditMiddleware",
    "jdav_web.middleware.ForceLangMiddleware",
    "django.middleware.security.SecurityMiddleware",
    # Before CsrfViewMiddleware, which is what reads the resulting scheme.
    "jdav_web.middleware.ForwardedProtoForHostsMiddleware",
    # On the old administration's hostname, the pages are not to be indexed.
    "jdav_web.middleware.NoIndexOutsideFrontendMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # Ends the session of an account that must set up a second factor first.
    "logindata.middleware.TwoFactorSetupMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "django.middleware.cache.FetchFromCacheMiddleware",
]

if OIDC_ENABLED:
    MIDDLEWARE += ["mozilla_django_oidc.middleware.SessionRefresh"]

X_FRAME_OPTIONS = "SAMEORIGIN"

ROOT_URLCONF = "jdav_web.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [os.path.join(CONFIG_DIR_PATH, "templates"), os.path.join(BASE_DIR, "templates")],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
    # The LaTeX documents (`members.pdf.generate_tex`): `{{ value }}` is escaped for LaTeX
    # instead of HTML. See contrib/tex.py.
    {
        "NAME": "tex",
        "BACKEND": "contrib.tex.TexTemplates",
        "DIRS": [os.path.join(CONFIG_DIR_PATH, "templates"), os.path.join(BASE_DIR, "templates")],
        "APP_DIRS": True,
        "OPTIONS": {},
    },
]

WSGI_APPLICATION = "jdav_web.wsgi.application"

# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/1.10/howto/static-files/

STATIC_URL = "/static/"
STATICFILES_DIRS = [
    os.path.join(CONFIG_DIR_PATH, "static"),
    os.path.join(BASE_DIR, "static"),
]
# static root where all the static files are collected to
# use python3 manage.py collectstatic to collect static files in the STATIC_ROOT
# this is needed for deployment
STATIC_ROOT = get_var("django", "static_root", default="/var/www/jdav_web/static")
# Relative to the project, not to `/app`: the LaTeX templates interpolate this into an absolute
# `\includegraphics` argument (members/templates/members/tex_base.tex), and `pdflatex` runs with
# `-halt-on-error`, so a path that does not exist is a failed document rather than a missing
# logo. `/app` is where the project's own images put the checkout and is right there; it is not
# right anywhere else, which is every PDF test in an agent's container.
#
# BASE_DIR is this project directory — django-split-settings execs each component with the
# parent module's globals, so `__file__` is settings/__init__.py and three dirnames up is
# `<checkout>/jdav_web`. That makes this `/app/jdav_web/static` inside the images, unchanged.
DEFAULT_STATIC_PATH = get_var(
    "django", "default_static_path", default=os.path.join(BASE_DIR, "static")
)

# Locale files (translations)

LOCALE_PATHS = (os.path.join(BASE_DIR, "locale"),)

# Celery and Redis setup. The password is the one redis is started with
# (`requirepass`); the compose files pass the same `REDIS_PASSWORD` to both.
BROKER_URL = with_password(
    get_var("django", "broker_url", default="redis://redis:6379/0"),
    get_var("django", "redis_password", default=os.environ.get("REDIS_PASSWORD", "")),
)

# password hash algorithms used

PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.BCryptPasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher",
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.ScryptPasswordHasher",
]

# Sets what only a test run may have, such as a fast password hasher.
TEST_RUNNER = "jdav_web.test_runner.KompassTestRunner"

# Raster images only, which markdownx always re-encodes: it stores SVG and GIF
# as uploaded, and its check of SVGs for script is easily bypassed.
MARKDOWNX_UPLOAD_CONTENT_TYPES = ["image/jpeg", "image/png"]

MARKDOWNIFY = {
    "default": {
        "WHITELIST_TAGS": [
            "img",
            "abbr",
            "acronym",
            "a",
            "b",
            "blockquote",
            "em",
            "i",
            "li",
            "ol",
            "p",
            "strong",
            "ul",
            "br",
            "code",
            "span",
            "div",
            "class",
            "pre",
            "h1",
            "h2",
            "h3",
            "h4",
            "h5",
            "h6",
        ],
        # No `style`: an inline style can lay a post over the whole page, as a
        # fake sign-in form for one. The frontend's renderer drops it as well.
        "WHITELIST_ATTRS": [
            "src",
            "href",
            "alt",
            "class",
        ],
        "LINKIFY_TEXT": {
            "PARSE_URLS": True,
            # Next key/value-pairs only have effect if "PARSE_URLS" is True
            "PARSE_EMAIL": True,
            "CALLBACKS": [],
            "SKIP_TAGS": [],
        },
    }
}

# allowed characters in names appearing in urls on the website
STARTPAGE_URL_NAME_PATTERN = r"[\w\-: *]"

# admins to contact on error messages
ADMINS = get_var("section", "admins", default=[])
