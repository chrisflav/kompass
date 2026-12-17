#!/usr/bin/env bash

set -o errexit

cd /app

if ! [ -f completed_initial_run ]; then
    echo 'Initialising kompass master container'

    # The HTML docs are built into the image (docker/production/Dockerfile)
    # under jdav_web/static/docs, and collected from there with the rest.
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

# Generated documents an older version left in media/memberlists, and render
# directories a killed worker abandoned: they hold members' personal data. See
# contrib/management/commands/discard_old_renders.py. Must not stop the
# container from serving either.
python jdav_web/manage.py discard_old_renders \
    || echo 'Deleting old generated documents failed' >&2

# Register the frontend's OAuth2 redirect URIs, space-separated in
# FRONTEND_OAUTH_REDIRECT_URIS, e.g.
# `FRONTEND_OAUTH_REDIRECT_URIS=https://jdav-town.de/callback`. The client is
# `[oauth] frontend_client_id` from settings.toml, which has to be the id the
# frontend image was built with (`VITE_OAUTH_CLIENT_ID`).
#
# This resets the application on every start: its redirect URIs become exactly
# the ones listed here (`--replace`), and its type, grant, secret and consent
# setting what the frontend needs. A URI added by hand or under
# /o/applications/ is gone after the next restart; list it here instead.
#
# Unset or blank (only whitespace), the main domain's URI is added instead:
# `<frontend_base_url>/callback`, by default `<protocol>://<base_url>/callback`
# (`--deployment-default`), so that a fresh install can sign in. URIs already
# registered stay. A failure, a malformed URI included, is reported but must not
# stop the container from serving.
read -ra uris <<< "${FRONTEND_OAUTH_REDIRECT_URIS:-}"
if [ "${#uris[@]}" -gt 0 ]; then
    oauth_args=(--replace)
    for uri in "${uris[@]}"; do
        oauth_args+=(--redirect-uri "$uri")
    done
else
    oauth_args=(--deployment-default)
fi
python jdav_web/manage.py ensure_frontend_oauth_app "${oauth_args[@]}" \
    || echo 'Registering the frontend OAuth2 application failed' >&2

# exec: uwsgi is PID 1 then, and gets docker stop's SIGTERM (die-on-term).
exec uwsgi --ini docker/production/kompass.uwsgi.ini
