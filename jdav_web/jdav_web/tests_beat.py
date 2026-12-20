import uuid
from unittest import skipUnless
from unittest.mock import patch

import redis
from django.conf import settings
from django.test import SimpleTestCase
from django_celery_beat.schedulers import DatabaseScheduler

from .beat import ACQUIRE
from .beat import BeatLock
from .beat import RELEASE
from .beat import SingleBeatScheduler
from .beat import STANDBY_INTERVAL
from .celery import app


class FakeRedis:
    """The part of Redis the lock uses, its two scripts done in Python, with a
    clock the test moves."""

    def __init__(self):
        self.now = 0
        self.values = {}

    def get(self, key):
        value, expires = self.values.get(key, (None, None))
        if value is None or expires <= self.now:
            return None
        return value.encode()

    def eval(self, script, numkeys, key, token, *args):
        holder = self.get(key)
        holder = holder.decode() if holder is not None else None
        if script == ACQUIRE:
            if holder in (None, token):
                self.values[key] = (token, self.now + int(args[0]))
                return 1
            return 0
        assert script == RELEASE
        if holder == token:
            del self.values[key]
            return 1
        return 0


class BrokenRedis:
    def eval(self, *args):
        raise redis.ConnectionError("Connection refused.")

    get = eval


class BeatLockTestCase(SimpleTestCase):
    def setUp(self):
        self.redis = FakeRedis()
        self.first = BeatLock(self.redis, timeout=60)
        self.second = BeatLock(self.redis, timeout=60)

    def test_one_holder(self):
        self.assertTrue(self.first.acquire())
        self.assertFalse(self.second.acquire())
        self.assertEqual(self.second.holder(), self.first.token)

    def test_renewal_keeps_it(self):
        self.first.acquire()
        for _ in range(5):
            self.redis.now += 50
            self.assertTrue(self.first.acquire())
            self.assertFalse(self.second.acquire())

    def test_expired_lock_is_taken_over(self):
        self.first.acquire()
        self.redis.now += 60
        self.assertIsNone(self.second.holder())
        self.assertTrue(self.second.acquire())
        self.assertFalse(self.first.acquire())

    def test_release(self):
        self.first.acquire()
        self.second.release()
        self.assertFalse(self.second.acquire())
        self.first.release()
        self.assertTrue(self.second.acquire())

    def test_tokens_differ(self):
        self.assertNotEqual(self.first.token, self.second.token)

    def test_from_settings_uses_the_broker(self):
        with patch.object(redis.Redis, "from_url") as from_url:
            lock = BeatLock.from_settings()
        self.assertEqual(from_url.call_args.args, (settings.BROKER_URL,))
        self.assertIs(lock.client, from_url.return_value)


def redis_reachable():
    try:
        return redis.Redis.from_url(settings.BROKER_URL, socket_connect_timeout=1).ping()
    except redis.RedisError:  # pragma: no cover - CI's test stack has Redis
        return False


@skipUnless(redis_reachable(), "no Redis at the broker URL")
class BeatLockRedisTestCase(SimpleTestCase):
    """The scripts themselves, against the Redis of the test stack."""

    def setUp(self):
        self.client = redis.Redis.from_url(settings.BROKER_URL)
        self.key = f"kompass:test:beat-lock:{uuid.uuid4().hex}"
        self.addCleanup(self.client.delete, self.key)

    def test_lock(self):
        first = BeatLock(self.client, key=self.key, timeout=60)
        second = BeatLock(self.client, key=self.key, timeout=60)
        self.assertTrue(first.acquire())
        self.assertFalse(second.acquire())
        self.assertEqual(second.holder(), first.token)
        self.client.expire(self.key, 5)
        self.assertTrue(first.acquire())
        self.assertGreater(self.client.ttl(self.key), 5)
        second.release()
        self.assertFalse(second.acquire())
        first.release()
        self.assertIsNone(first.holder())
        self.assertTrue(second.acquire())


class SingleBeatSchedulerTestCase(SimpleTestCase):
    """What the lock decides, without the database: django-celery-beat's
    reading and writing of the schedule (`lazy`, `tick`, `sync`) is left out.
    It commits and closes the connection itself, which a test cannot have."""

    def setUp(self):
        self.redis = FakeRedis()
        tick = patch.object(DatabaseScheduler, "tick", return_value=5)
        self.sent = tick.start()
        self.addCleanup(tick.stop)
        sync = patch.object(DatabaseScheduler, "sync")
        sync.start()
        self.addCleanup(sync.stop)

    def scheduler(self, client=None):
        scheduler = SingleBeatScheduler(app=app, lazy=True, lock=BeatLock(client or self.redis))
        scheduler._finalize.cancel()
        return scheduler

    def test_lock_from_settings(self):
        with patch.object(BeatLock, "from_settings", return_value=BeatLock(self.redis)):
            scheduler = SingleBeatScheduler(app=app, lazy=True)
        scheduler._finalize.cancel()
        self.assertIs(scheduler.lock.client, self.redis)

    def test_the_first_beat_sends(self):
        scheduler = self.scheduler()
        self.assertEqual(scheduler.tick(), 5)
        self.sent.assert_called_once()
        self.assertTrue(scheduler.active)

    def test_the_second_beat_stands_by(self):
        first, second = self.scheduler(), self.scheduler()
        first.tick()
        with self.assertLogs("jdav_web.beat", "WARNING") as logs:
            self.assertEqual(second.tick(), STANDBY_INTERVAL)
            self.assertEqual(second.tick(), STANDBY_INTERVAL)
        self.assertEqual(len(logs.output), 1)
        self.assertIn("Another Celery beat runs", logs.output[0])
        self.assertIn(first.lock.token, logs.output[0])
        self.assertEqual(self.sent.call_count, 1)
        self.assertIsNone(second.active)

    def test_takeover_rereads_the_schedule(self):
        first, second = self.scheduler(), self.scheduler()
        first.tick()
        second.tick()
        # The first stops without releasing (killed), its lock expires.
        self.redis.now += 60
        second._initial_read = False
        second._heap = []
        with self.assertLogs("jdav_web.beat", "INFO") as logs:
            self.assertEqual(second.tick(), 5)
        self.assertIn("holds its lock", logs.output[0])
        self.assertTrue(second._initial_read)
        self.assertIsNone(second._heap)
        # The first one, back, stands by and says so.
        with self.assertLogs("jdav_web.beat", "WARNING"):
            self.assertEqual(first.tick(), STANDBY_INTERVAL)
        self.assertIsNone(first.active)

    def test_close_releases_the_lock(self):
        first, second = self.scheduler(), self.scheduler()
        first.tick()
        second.tick()
        first.close()
        self.assertEqual(second.tick(), 5)
        # Closing one that stands by releases nothing.
        first.close()
        self.assertEqual(self.redis.get(second.lock.key).decode(), second.lock.token)

    def test_no_redis(self):
        scheduler = self.scheduler(BrokenRedis())
        with self.assertLogs("jdav_web.beat", "WARNING") as logs:
            self.assertEqual(scheduler.tick(), STANDBY_INTERVAL)
        self.assertIn("cannot reach Redis", logs.output[0])
        self.sent.assert_not_called()
        self.assertFalse(scheduler.active)

    def test_close_without_redis(self):
        scheduler = self.scheduler()
        scheduler.tick()
        scheduler.lock.client = BrokenRedis()
        with self.assertLogs("jdav_web.beat", "WARNING") as logs:
            scheduler.close()
        self.assertIn("could not release", logs.output[0])
