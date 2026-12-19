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
#   CELERY_MAX_TASKS_PER_CHILD  tasks a child runs before it is replaced
#   CELERY_MAX_MEMORY_PER_CHILD resident memory (in KiB) past which a child is
#                               replaced once its current task is done
#   CELERY_PREFETCH_MULTIPLIER  tasks each child reserves ahead
exec celery -A jdav_web worker -l info \
    --concurrency "${CELERY_CONCURRENCY:-2}" \
    --max-tasks-per-child "${CELERY_MAX_TASKS_PER_CHILD:-200}" \
    --max-memory-per-child "${CELERY_MAX_MEMORY_PER_CHILD:-300000}" \
    --prefetch-multiplier "${CELERY_PREFETCH_MULTIPLIER:-1}"
