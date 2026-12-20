#!/usr/bin/env bash

cd /app/jdav_web

# With CELERY_BEAT_EMBEDDED=true, the celery_worker container runs beat itself
# (see entrypoint-celery-worker.sh). This container then only waits, so that a
# service left in the compose file costs no memory; delete it. See "Memory and
# worker processes" in the deployment docs.
if [ "${CELERY_BEAT_EMBEDDED:-false}" = "true" ]; then
    echo "CELERY_BEAT_EMBEDDED=true: beat runs in the celery_worker container, not here." >&2
    exec sleep infinity
fi

# Should beat run in the worker as well, because CELERY_BEAT_EMBEDDED reached
# only that container, the two do not both send the periodic jobs: whichever
# holds the lock in Redis does, the other stands by and logs why
# (jdav_web/beat.py).
#
# exec: celery is PID 1 then, and gets docker stop's SIGTERM.
exec celery -A jdav_web beat --scheduler jdav_web.beat:SingleBeatScheduler -l info
