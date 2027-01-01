"""Short-lived values: Redis when REDIS_URL is set, otherwise memory in this process."""
import time

from flask import current_app


class MemoryCache:
    def __init__(self):
        self._items = {} # key -> (expires at, value)

    def get(self, key):
        expires, value = self._items.get(key, (0, None))
        return value if expires > time.monotonic() else None

    def set(self, key, value, seconds):
        self._items[key] = (time.monotonic() + seconds, value)

    def add(self, key, value, seconds):
        """Sets only if absent. True if it was set."""
        if self.get(key) is not None:
            return False
        self.set(key, value, seconds)
        return True

    def count(self, key, seconds):
        """Counts calls in a window that starts with the first one."""
        expires, value = self._items.get(key, (0, 0))
        if expires <= time.monotonic():
            expires, value = time.monotonic() + seconds, 0
        self._items[key] = (expires, value + 1)
        return value + 1

    def delete(self, key):
        self._items.pop(key, None)

    def clear(self):
        self._items.clear()


class RedisCache:
    def __init__(self, url):
        import redis
        self._redis = redis.Redis.from_url(url, decode_responses=True)

    def get(self, key):
        return self._redis.get(f"ethercs:{key}")

    def set(self, key, value, seconds):
        self._redis.set(f"ethercs:{key}", value, ex=seconds)

    def add(self, key, value, seconds):
        return bool(self._redis.set(f"ethercs:{key}", value, ex=seconds, nx=True))

    def count(self, key, seconds):
        pipe = self._redis.pipeline()
        pipe.set(f"ethercs:{key}", 0, ex=seconds, nx=True)
        pipe.incr(f"ethercs:{key}")
        return pipe.execute()[1]

    def delete(self, key):
        self._redis.delete(f"ethercs:{key}")


def init_app(app):
    url = app.config.get("REDIS_URL")
    app.extensions["ethercs_cache"] = RedisCache(url) if url else MemoryCache()


def cache():
    return current_app.extensions["ethercs_cache"]
