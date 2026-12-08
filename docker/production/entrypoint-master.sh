#!/usr/bin/env bash

set -o errexit

cd /app

if ! [ -f completed_initial_run ]; then
    echo 'Initialising kompass master container'

    cd docs
    make html
    cp -r build/html /app/jdav_web/static/docs
    cd /app

    python jdav_web/manage.py collectstatic --noinput
    python jdav_web/manage.py compilemessages --locale de

    python jdav_web/manage.py migrate
    python jdav_web/manage.py ensuresuperuser

    # Populate test data on staging environments only
    if [ "$POPULATE_TEST_DATA" = "true" ]; then
        echo 'Populating test data for staging environment...'
        python jdav_web/manage.py populate_test_data
    fi

    touch completed_initial_run
fi

# Unconditional, and after `migrate`: the section's finance rules live in its
# configuration directory, and a pull that changed them has to be picked up on
# the next start rather than on the next release. An unchanged package hashes
# to the version already stored, so this is a no-op most of the time. A package
# that fails its checks is stored as a draft, the previous version stays
# active, and the command says so loudly -- which must not stop the container
# from serving, hence the `|| true`.
python jdav_web/manage.py importruleset || true

# Optional: register the frontend's OAuth2 redirect URIs, which otherwise is a
# manual `ensure_frontend_oauth_app` run per frontend domain. Space-separated,
# e.g. `FRONTEND_OAUTH_REDIRECT_URIS=https://neu.jdav-town.de/callback`. The
# client is `[oauth] frontend_client_id` from settings.toml, which has to be the
# id the frontend image was built with (`VITE_OAUTH_CLIENT_ID`). The command
# only ever adds URIs, so it is safe on every start; a URI dropped here stays
# registered until it is removed under /o/applications/. A failure is reported
# but must not stop the container from serving.
if [ -n "${FRONTEND_OAUTH_REDIRECT_URIS:-}" ]; then
    read -ra uris <<< "$FRONTEND_OAUTH_REDIRECT_URIS"
    oauth_args=()
    for uri in "${uris[@]}"; do
        oauth_args+=(--redirect-uri "$uri")
    done
    python jdav_web/manage.py ensure_frontend_oauth_app "${oauth_args[@]}" \
        || echo 'Registering the frontend OAuth2 application failed' >&2
fi

uwsgi --ini docker/production/kompass.uwsgi.ini
