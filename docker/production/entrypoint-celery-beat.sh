#!/usr/bin/env bash

cd /app/jdav_web

# With CELERY_BEAT_EMBEDDED=true, the celery_worker container runs beat itself
# (see entrypoint-celery-worker.sh), and a second beat would start every
# periodic job twice: two reminders, two crisis intervention lists. This
# container then only waits, so that a service left in the compose file does
# no harm; delete it. See "Memory and worker processes" in the deployment docs.
if [ "${CELERY_BEAT_EMBEDDED:-false}" = "true" ]; then
    echo "CELERY_BEAT_EMBEDDED=true: beat runs in the celery_worker container, not here." >&2
    exec sleep infinity
fi

# exec: celery is PID 1 then, and gets docker stop's SIGTERM.
exec celery -A jdav_web beat --scheduler django_celery_beat.schedulers:DatabaseScheduler -l info
