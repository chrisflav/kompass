"""Celery beat that runs only once, however many are started.

Beat sends each periodic job when it is due; two beats send it twice: two
reminders, two crisis intervention lists. With `CELERY_BEAT_EMBEDDED=true` beat
runs inside the Celery worker, and the `celery_beat` container is meant to idle
(docker/production/entrypoint-celery-beat.sh) -- but only if it sees the
variable as well. So every beat takes a lock in Redis, the broker it sends to,
before it sends anything, and renews it on every tick. A beat that finds the
lock taken stands by, says so in its log and tries again; when the holder stops
(or dies, and its lock expires), it takes over.
"""

import logging
import os
import socket
import uuid

import redis
from django.conf import settings
from django_celery_beat.schedulers import DatabaseScheduler

logger = logging.getLogger(__name__)

LOCK_KEY = "kompass:celery-beat:lock"

# How long the lock outlives the last renewal. The holder renews it on every
# tick, at most `beat_max_loop_interval` (django-celery-beat: 5 s) apart, so
# this is how long a beat that died unannounced keeps the other from starting.
LOCK_TIMEOUT = 60

# How often a beat standing by tries to take the lock.
STANDBY_INTERVAL = 10

# Take the lock if it is free, renew it if it is ours. One script, so that
# nothing can take the lock between reading and writing it.
ACQUIRE = """
local holder = redis.call('GET', KEYS[1])
if holder == false then
    redis.call('SET', KEYS[1], ARGV[1], 'EX', ARGV[2])
    return 1
end
if holder == ARGV[1] then
    redis.call('EXPIRE', KEYS[1], ARGV[2])
    return 1
end
return 0
"""

RELEASE = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
    return redis.call('DEL', KEYS[1])
end
return 0
"""


class BeatLock:
    """The lock one beat holds while it sends periodic jobs."""

    def __init__(self, client, key=LOCK_KEY, timeout=LOCK_TIMEOUT):
        self.client = client
        self.key = key
        self.timeout = timeout
        # Which beat holds it, for the log of the other one.
        self.token = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"

    @classmethod
    def from_settings(cls):
        client = redis.Redis.from_url(
            settings.BROKER_URL, socket_timeout=5, socket_connect_timeout=5
        )
        return cls(client)

    def acquire(self):
        """Take or renew the lock; whether this beat holds it now."""
        return bool(self.client.eval(ACQUIRE, 1, self.key, self.token, self.timeout))

    def release(self):
        """Give the lock up, if this beat holds it."""
        self.client.eval(RELEASE, 1, self.key, self.token)

    def holder(self):
        holder = self.client.get(self.key)
        return holder.decode() if holder is not None else None


class SingleBeatScheduler(DatabaseScheduler):
    """django-celery-beat's scheduler, sending nothing unless it holds the lock."""

    def __init__(self, *args, lock=None, **kwargs):
        self.lock = lock or BeatLock.from_settings()
        # True while this beat holds the lock, None while it stands by.
        self.active = False
        super().__init__(*args, **kwargs)

    def tick(self, *args, **kwargs):
        try:
            held = self.lock.acquire()
        except redis.RedisError as exc:
            # Nothing could be sent without Redis anyway, and the other beat
            # may hold the lock without this one seeing it.
            logger.warning("Celery beat cannot reach Redis for its lock, standing by: %s", exc)
            self.active = False
            return STANDBY_INTERVAL
        if not held:
            # Said on the first tick standing by, not on every one after it.
            if self.active is not None:
                logger.warning(
                    "Another Celery beat runs (%s), this one stands by: periodic jobs would "
                    "otherwise be sent twice. See 'Memory and worker processes' in the "
                    "deployment docs.",
                    self.lock.holder(),
                )
                self.active = None
            return STANDBY_INTERVAL
        if not self.active:
            logger.info("Celery beat holds its lock and sends the periodic jobs.")
            self.active = True
            # The other beat may have sent jobs since this one read the
            # schedule: read when they last ran again, before sending any.
            self._initial_read = True
            self._heap = None
        return super().tick(*args, **kwargs)

    def close(self):
        super().close()
        if self.active:
            try:
                # The other beat need not wait for the lock to expire.
                self.lock.release()
            except redis.RedisError as exc:
                logger.warning("Celery beat could not release its lock: %s", exc)
