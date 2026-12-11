#!/usr/bin/env bash
#
# Starts deploy/complete/docker-compose.yaml, the full stack with its own
# MariaDB, the way an operator does, and checks that the domains are served the
# way the deployment docs say: the frontend on port 3000 (the main domain), and
# on port 3001 the deprecated hostname of the old administration, which 3.0
# removed: it only forwards to the frontend and keeps the sign-in.
#
# With UPGRADE_FROM set to a published application image, the database is first
# created by that image's master container, and the stack is then started on it
# with the images under test: an upgrade rather than a fresh deploy.
#
# FRONTEND_OAUTH_REDIRECT_URIS goes into the deployment's .env if it is set
# (even to nothing). Unset, the deployment has none, as after the installation
# guide, and the master registers the main domain's redirect URI by itself.
#
# The images under test, by local tag:
#   KOMPASS_APP_IMAGE    (default kompass:production)
#   KOMPASS_NGINX_IMAGE  (default kompass-nginx:ci)
#   KOMPASS_SPA_IMAGE    (default kompass-spa:ci)
#
# Run from the repository root. Needs docker with the compose plugin and curl.

set -euo pipefail

export KOMPASS_APP_IMAGE="${KOMPASS_APP_IMAGE:-kompass:production}"
export KOMPASS_NGINX_IMAGE="${KOMPASS_NGINX_IMAGE:-kompass-nginx:ci}"
export KOMPASS_SPA_IMAGE="${KOMPASS_SPA_IMAGE:-kompass-spa:ci}"
UPGRADE_FROM="${UPGRADE_FROM:-}"

REPO="$(pwd)"
WORK="$(mktemp -d)"
PROJECT="kompass-smoke-$$"

cleanup() {
    status=$?
    if [ "$status" -ne 0 ]; then
        (cd "$WORK" && docker compose -p "$PROJECT" ps -a && docker compose -p "$PROJECT" logs --tail 200) || true
    fi
    (cd "$WORK" && docker compose -p "$PROJECT" down -v --remove-orphans) >/dev/null 2>&1 || true
    exit "$status"
}
trap cleanup EXIT

fail() {
    echo "::error::$*"
    exit 1
}

# --- the deployment directory, as the installation guide lays it out --------

cp "$REPO/deploy/complete/docker-compose.yaml" "$WORK/docker-compose.yaml"
mkdir -p "$WORK/config"

# Compose merges this file into docker-compose.yaml on its own; it only swaps
# the published images for the ones under test.
cat > "$WORK/docker-compose.override.yaml" <<'EOF'
services:
    master:
        image: ${KOMPASS_APP_IMAGE}
    spa_master:
        image: ${KOMPASS_APP_IMAGE}
    celery_worker:
        image: ${KOMPASS_APP_IMAGE}
    celery_beat:
        image: ${KOMPASS_APP_IMAGE}
    lmtp:
        image: ${KOMPASS_APP_IMAGE}
    nginx:
        image: ${KOMPASS_NGINX_IMAGE}
    spa:
        image: ${KOMPASS_SPA_IMAGE}
EOF

DB_PASSWORD="$(openssl rand -hex 16)"
cat > "$WORK/docker.env" <<EOF
MYSQL_ROOT_PASSWORD=$(openssl rand -hex 16)
MYSQL_PASSWORD=$DB_PASSWORD
MYSQL_USER=kompass
MYSQL_DATABASE=kompass
EOF

echo "REDIS_PASSWORD=$(openssl rand -hex 16)" > "$WORK/.env"
if [ -n "${FRONTEND_OAUTH_REDIRECT_URIS+set}" ]; then
    echo "FRONTEND_OAUTH_REDIRECT_URIS=$FRONTEND_OAUTH_REDIRECT_URIS" >> "$WORK/.env"
    EXPECTED_REDIRECT_URIS="$FRONTEND_OAUTH_REDIRECT_URIS"
else
    # <protocol>://<base_url>/callback, base_url defaulting to host.
    EXPECTED_REDIRECT_URIS=http://localhost/callback
fi
# Not for the compose commands below: the .env file is the deployment's.
unset FRONTEND_OAUTH_REDIRECT_URIS

# The template's [django] settings for the two domains, on localhost and plain
# HTTP: `localhost` is the main domain, `admin.localhost` the old administration's
# (deprecated: it only forwards to the main domain and keeps the sign-in).
cat > "$WORK/config/settings.toml" <<EOF
[django]
deployed = true
secure_cookies = false
protocol = 'http'
secret_key = '$(openssl rand -hex 32)'
allowed_hosts = ['localhost', 'admin.localhost']
host = 'localhost'
csrf_trusted_origins = ['http://localhost', 'http://admin.localhost']
broker_url = 'redis://redis:6379/0'
memcached_url = 'cache:11211'
media_root = '/var/www/jdav_web/media'
static_root = '/var/www/jdav_web/static'

[database]
engine = 'django.db.backends.mysql'
host = 'db'
port = 3306
database = 'kompass'
user = 'kompass'
password = '$DB_PASSWORD'
EOF

cd "$WORK"
compose() { docker compose -p "$PROJECT" "$@"; }

# Waits until Django answers through the nginx published on `port`, i.e. the
# entrypoint got through collectstatic, compilemessages and migrate (the
# master's) and uwsgi serves. Not the socket file: one left on the volume by the
# previous master exists before the new one listens. `restart: on-failure`
# restarts a master that came up before MariaDB accepted connections, so an exit
# along the way is not a failure yet.
wait_for_django() {
    local port="$1" host="$2" status
    for _ in $(seq 180); do
        status="$(curl -s -o /dev/null -w '%{http_code}' -H "Host: $host" \
            "http://127.0.0.1:$port/accounts/login/" || true)"
        if [ "$status" = 200 ]; then
            return 0
        fi
        sleep 2
    done
    fail "Django did not answer on port $port (last status $status)"
}

# --- the release being upgraded from ----------------------------------------

if [ -n "$UPGRADE_FROM" ]; then
    echo "Creating the database with $UPGRADE_FROM"
    KOMPASS_APP_IMAGE="$UPGRADE_FROM" compose up -d --quiet-pull db master nginx
    wait_for_django 3001 admin.localhost
    compose stop master
    # The stopped master leaves its socket on the shared volume, where nginx
    # finds it before the new master listens. wait_for_django copes with that,
    # this only spares the first requests a 502.
    KOMPASS_APP_IMAGE="$UPGRADE_FROM" compose run --rm --no-deps --entrypoint rm master \
        -f /tmp/uwsgi/kompass.sock \
        || echo "::warning::Could not remove the old master's socket"
fi

# --- the images under test ---------------------------------------------------

compose up -d --quiet-pull --pull missing
# The master first: it runs the migrations, which spa_master does not wait for.
wait_for_django 3001 admin.localhost
wait_for_django 3000 localhost

manage() { compose exec -T master python jdav_web/manage.py "$@"; }

# Every migration applied, and the system checks pass on the deployed config.
manage migrate --check
manage check

# The entrypoint registered the frontend's redirect URIs: the ones in
# FRONTEND_OAUTH_REDIRECT_URIS, or else the main domain's.
manage shell -c "
from django.conf import settings
from oauth2_provider.models import Application
app = Application.objects.get(client_id=settings.FRONTEND_OAUTH_CLIENT_ID)
assert app.redirect_uris.split() == '$EXPECTED_REDIRECT_URIS'.split(), app.redirect_uris
"

# The mails link to the frontend on the main domain unless told otherwise.
manage shell -c "
from django.conf import settings
assert settings.FRONTEND_BASE_URL == 'http://localhost', settings.FRONTEND_BASE_URL
assert 'http://localhost' in settings.WEBAUTHN_ORIGINS, settings.WEBAUTHN_ORIGINS
assert 'http://admin.localhost' in settings.WEBAUTHN_ORIGINS, settings.WEBAUTHN_ORIGINS
assert settings.WEBAUTHN_RP_ID == 'localhost', settings.WEBAUTHN_RP_ID
"

# --- HTTP ---------------------------------------------------------------------

# Prints "<status> <content-type>" and leaves the body in $WORK/body and the
# headers in $WORK/headers. Further arguments go to curl.
request() {
    local port="$1" host="$2" path="$3"
    shift 3
    curl -s -o "$WORK/body" -D "$WORK/headers" -w '%{http_code} %{content_type}' \
        -H "Host: $host" "$@" "http://127.0.0.1:$port$path"
}

expect() {
    local what="$1" got="$2" want="$3"
    case "$got" in
        $want) echo "ok: $what ($got)" ;;
        *) fail "$what: expected $want, got $got" ;;
    esac
}

body_has() {
    grep -q "$2" "$WORK/body" || fail "$1: the response does not contain $2"
}

# The main domain: the frontend, with Django behind it on the same origin.
expect "main domain: the frontend" "$(request 3000 localhost /)" "200 text/html*"
body_has "main domain" '<div id="root">'
# An old bookmark of the administration gets the frontend, whose router
# forwards it to the matching page (frontend/src/features/public/legacyAdminRoutes.tsx).
expect "main domain: old admin bookmark" \
    "$(request 3000 localhost /de/kompass/members/member/1/change/)" "200 text/html*"
body_has "old admin bookmark" '<div id="root">'
expect "main domain: /admin" "$(request 3000 localhost /admin/)" "200 text/html*"
body_has "/admin" '<div id="root">'
expect "main domain: the API" "$(request 3000 localhost /api/startpage/sections)" "401 application/json*"
expect "main domain: the sign-in form" "$(request 3000 localhost /accounts/login/)" "200 text/html*"
body_has "sign-in form" 'csrfmiddlewaretoken'
expect "main domain: OAuth2 authorization" \
    "$(request 3000 localhost '/o/authorize/?response_type=code&client_id=kompass-frontend-dev')" "302 *"
expect "main domain: static files" "$(request 3000 localhost /static/downtime/502.html)" "200 text/html*"

# The old administration's hostname (deprecated): the administration is gone, so
# its addresses forward to the same page on the frontend, and its static files
# (Django's admin, django-jet) are no longer there.
expect_to_frontend() {
    local what="$1" path="$2" location="$3"
    expect "$what" "$(request 3001 admin.localhost "$path")" "302 *"
    grep -qiE "^Location: http://localhost$location\s*\$" "$WORK/headers" \
        || fail "$what: does not forward to the frontend's $location"
}
expect_to_frontend "admin host: the administration" /de/kompass/ /kompass/
expect_to_frontend "admin host: an old admin bookmark" \
    /de/kompass/members/member/1/change/ /kompass/members/member/1/change/
expect_to_frontend "admin host: the administration's sign-in" /de/kompass/login/ /kompass/login/
expect_to_frontend "admin host: django-jet's translations" /de/jet/jsi18n/ /jet/jsi18n/
expect "admin host: its sign-in form" "$(request 3001 admin.localhost /accounts/login/)" "200 text/html*"
body_has "admin host sign-in form" 'csrfmiddlewaretoken'
grep -qi '^X-Robots-Tag: noindex' "$WORK/headers" \
    || fail "admin host: the sign-in form is not marked noindex"
expect "admin host: static files" "$(request 3001 admin.localhost /static/downtime/502.html)" "200 text/html*"
# After an upgrade the static volume still holds what the old image collected:
# `collectstatic` adds files and never removes them. Only a new deployment is
# free of the admin's.
if [ -z "$UPGRADE_FROM" ]; then
    expect "admin host: no administration styles" \
        "$(request 3001 admin.localhost /static/admin/css/base.css)" "404 *"
    expect "admin host: no django-jet styles" \
        "$(request 3001 admin.localhost /static/jet/css/themes/default/base.css)" "404 *"
fi

# Signing in on the admin host: the password, then the second factor.
manage shell -c "
from django.contrib.auth.models import User
from logindata import two_factor
from logindata.models import TOTPDevice
user = User.objects.create_user('smoke', password='smoke-test-password-1', is_staff=True)
TOTPDevice.objects.create(
    user=user, name='smoke', encrypted_secret=two_factor.encrypt_secret('JBSWY3DPEHPK3PXP')
)
"
JAR="$WORK/cookies"
request 3001 admin.localhost /accounts/login/ -c "$JAR" >/dev/null
CSRF="$(sed -n 's/.*name="csrfmiddlewaretoken" value="\([^"]*\)".*/\1/p' "$WORK/body" | head -n 1)"
[ -n "$CSRF" ] || fail "admin host: no CSRF token in the sign-in form"
expect "admin host: the password" \
    "$(request 3001 admin.localhost /accounts/login/ -b "$JAR" -c "$JAR" \
        -H 'Origin: http://admin.localhost' -H 'Referer: http://admin.localhost/accounts/login/' \
        --data-urlencode "csrfmiddlewaretoken=$CSRF" \
        --data-urlencode username=smoke --data-urlencode password=smoke-test-password-1)" "302 *"
grep -qi '^Location: /accounts/login/two-factor/' "$WORK/headers" \
    || fail "admin host: the password does not lead to the second factor"
expect "admin host: the second factor" \
    "$(request 3001 admin.localhost /accounts/login/two-factor/ -b "$JAR" -c "$JAR")" "200 text/html*"
body_has "second factor" 'name="code"'

echo "The compose setup serves the frontend on the main domain, and the old admin hostname forwards to it."
