# ruff: noqa F821
# REST API (django-ninja) and CORS configuration.
# Loaded after components/base.py so it can extend INSTALLED_APPS / MIDDLEWARE.

INSTALLED_APPS += ["corsheaders"]

# CorsMiddleware must run before CommonMiddleware; place it just after
# SecurityMiddleware.
MIDDLEWARE.insert(
    MIDDLEWARE.index("django.middleware.security.SecurityMiddleware") + 1,
    "corsheaders.middleware.CorsMiddleware",
)

# Stop the site-wide cache middleware from storing /api/ responses (which are
# per-user, bearer-authenticated and must never be shared across users).
# Placed just inside UpdateCacheMiddleware so it runs before that middleware's
# process_response decides whether to cache.
MIDDLEWARE.insert(
    MIDDLEWARE.index("django.middleware.cache.UpdateCacheMiddleware") + 1,
    "jdav_web.middleware.ApiNoCacheMiddleware",
)

# Answer the public website's routes (/api/startpage/public/) from a short
# cache. Last, right before the view, so every middleware above still runs on a
# cached answer and adds what depends on the request.
MIDDLEWARE.append("jdav_web.middleware.PublicApiCacheMiddleware")

# Pin /api/ to the site language. Must run after LocaleMiddleware, whose
# choice (cookie, then Accept-Language) it deliberately overrides.
MIDDLEWARE.insert(
    MIDDLEWARE.index("django.middleware.locale.LocaleMiddleware") + 1,
    "jdav_web.middleware.ApiLocaleMiddleware",
)

# The OpenAPI schema (/api/openapi.json) and the interactive docs (/api/docs).
# They list every route and its parameters: a map for whoever probes the API,
# and of no use to a deployment's users. Off by default where `deployed`.
API_DOCS = as_bool(get_var("api", "docs", default=not deployed))

CORS_ALLOWED_ORIGINS = list(get_var("api", "cors_allowed_origins", default=[]))
CORS_ALLOW_CREDENTIALS = as_bool(get_var("api", "cors_allow_credentials", default=False))

# Rate limits applied to the ninja API (see contrib/api/throttling.py), keyed by
# the client address (see NUM_PROXIES) for unauthenticated requests and by
# token for authenticated ones. Rates use django-ninja's "<num>/<period>"
# syntax (period: s, m, h, d) and are read on every request.
#
# The anonymous and authenticated rates apply to every route. The public
# routes add a stricter limit of their own on top:
#   password     routes that check a guessable password: the registration
#                password and the echo's birth date
#   secret_key   routes keyed by a random secret from a mail (confirmations,
#                invitations, unsubscribing, uploads, setting a password)
#   public_form  forms anyone may submit (waiting list, Ludwigsburg Alpin)
# and the routes that mail members on a leader's request have their own:
#   invitation   sending and resending excursion invitations
API_ANON_THROTTLE_RATE = get_var("api", "anon_throttle_rate", default="120/m")
API_AUTH_THROTTLE_RATE = get_var("api", "auth_throttle_rate", default="2000/m")
API_PASSWORD_THROTTLE_RATE = get_var("api", "password_throttle_rate", default="30/h")
API_SECRET_KEY_THROTTLE_RATE = get_var("api", "secret_key_throttle_rate", default="120/h")
API_PUBLIC_FORM_THROTTLE_RATE = get_var("api", "public_form_throttle_rate", default="20/h")
API_INVITATION_THROTTLE_RATE = get_var("api", "invitation_throttle_rate", default="60/h")

# Anonymised access tokens for agents (see the development manual's "Anonymised
# access tokens"): read-only personal tokens that only reach /api/anonymised/,
# which serves stored, small-cell-suppressed tables and masked feedback. Off
# until the legal points are signed off; while off, no such token can be
# created or used and no snapshot is taken.
API_ANONYMISED_ENABLED = as_bool(get_var("api", "anonymised_enabled", default=False))
# The smallest number of persons a published cell counts (k); never below 3,
# which a system check refuses.
API_ANONYMISED_MIN_CELL_SIZE = int(get_var("api", "anonymised_min_cell_size", default=5))
# Days after a quarter before its event tables are frozen, so that attendances
# entered late still count.
API_ANONYMISED_FREEZE_DAYS = int(get_var("api", "anonymised_freeze_days", default=14))
# Full years after which a year's snapshots are deleted.
API_ANONYMISED_SNAPSHOT_YEARS = int(get_var("api", "anonymised_snapshot_years", default=5))
# Resolved feedback older than this many months is left out of /api/anonymised/feedback.
API_ANONYMISED_FEEDBACK_MONTHS = int(get_var("api", "anonymised_feedback_months", default=12))
# The AI providers whose processing agreement covers feedback (names, shown in
# the token dialog), as the legal note requires.
API_ANONYMISED_FEEDBACK_PROVIDERS = list(
    get_var("api", "anonymised_feedback_providers", default=[])
)

# Allow the local Vite dev server (frontend prototype) during development.
if DEBUG:
    CORS_ALLOWED_ORIGINS += [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]
