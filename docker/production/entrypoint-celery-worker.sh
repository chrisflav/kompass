#!/usr/bin/env bash

cd /app/jdav_web

# The worker sends mail (rate-limited to 10 chunks a minute anyway), renders the
# odd PDF and runs the periodic jobs: a handful of tasks an hour. Celery's own
# default starts one child process per CPU, each a full copy of Django that
# grows with every task it runs, for work that hardly ever overlaps. Every
# value can be overridden in the container's environment; see "Memory and
# worker processes" in the deployment docs.
#
#   CELERY_CONCURRENCY          child processes running tasks
#   CELERY_PREFETCH_MULTIPLIER  tasks the worker reserves per child
#   CELERY_MAX_TASKS_PER_CHILD  tasks a child runs before it is replaced
#   CELERY_MAX_MEMORY_PER_CHILD resident memory (in KiB) past which a child is
#                               replaced once its current task is done
#   CELERY_BEAT_EMBEDDED        `true` runs beat in this container, as a process
#                               forked from the worker: ~25 MB instead of the
#                               ~135 MB of the celery_beat container, which
#                               then stands idle (entrypoint-celery-beat.sh).
#                               Should a second beat start anyway (the
#                               variable not set for celery_beat, a second
#                               worker), it stands by: whichever beat holds the
#                               lock in Redis sends the periodic jobs
#                               (jdav_web/beat.py).
#
# A mail chunk waiting for the rate limit stays reserved, and while the worker
# has reserved as many tasks as it may, every task behind them waits: after a
# message to a few hundred members, the next one (or a notification) would be
# queued for minutes. 2 x 16 reserves enough to get past those as the old
# default of one child per CPU did; memory-wise a reserved task is nothing.
beat=()
if [ "${CELERY_BEAT_EMBEDDED:-false}" = "true" ]; then
    beat=(--beat --scheduler jdav_web.beat:SingleBeatScheduler)
fi

exec celery -A jdav_web worker -l info "${beat[@]}" \
    --concurrency "${CELERY_CONCURRENCY:-2}" \
    --prefetch-multiplier "${CELERY_PREFETCH_MULTIPLIER:-16}" \
    --max-tasks-per-child "${CELERY_MAX_TASKS_PER_CHILD:-200}" \
    --max-memory-per-child "${CELERY_MAX_MEMORY_PER_CHILD:-300000}"
