#!/usr/bin/env bash
# Runs uwsgi with the ini file given, and the size of its worker pool taken
# from the container's environment where it is set there:
#
#   UWSGI_PROCESSES      worker processes
#   UWSGI_THREADS        threads per worker
#   UWSGI_RELOAD_ON_RSS  MB of resident memory past which a worker is replaced
#
# uwsgi reads UWSGI_* variables on its own as well, but a value in the ini
# file wins over those; given on the command line after it, they win instead.
# See "Memory and worker processes" in the deployment docs.

args=(--ini "$1")
if [ -n "${UWSGI_PROCESSES:-}" ]; then
    args+=(--processes "$UWSGI_PROCESSES")
fi
if [ -n "${UWSGI_THREADS:-}" ]; then
    args+=(--threads "$UWSGI_THREADS")
fi
if [ -n "${UWSGI_RELOAD_ON_RSS:-}" ]; then
    args+=(--reload-on-rss "$UWSGI_RELOAD_ON_RSS")
fi

# exec: uwsgi is PID 1 then, and gets docker stop's SIGTERM (die-on-term).
exec uwsgi "${args[@]}"
