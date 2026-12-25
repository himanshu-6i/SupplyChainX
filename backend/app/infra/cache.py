"""Cache & distributed rate-limiter port with Redis and in-memory adapters."""

from __future__ import annotations

import json
import logging
import threading
import time
from abc import ABC, abstractmethod
from collections import defaultdict, deque
from typing import Any

from app.core.config import Settings
from app.core.metrics import metrics

logger = logging.getLogger(__name__)


class CachePort(ABC):
    backend_name: str

    @abstractmethod
    def get_json(self, key: str, namespace: str = "default") -> Any | None: ...

    @abstractmethod
    def set_json(
        self, key: str, value: Any, ttl_seconds: int = 45, namespace: str = "default"
    ) -> None: ...

    @abstractmethod
    def delete(self, key: str) -> None: ...

    @abstractmethod
    def delete_prefix(self, prefix: str) -> None: ...

    @abstractmethod
    def allow_rate_limit(
        self, bucket_key: str, limit: int, window_seconds: int = 60
    ) -> tuple[bool, int]: ...

    @abstractmethod
    def health(self) -> dict[str, object]: ...


class InMemoryCache(CachePort):
    """Thread-safe TTL cache & sliding-window rate limiter mirroring Redis semantics."""

    backend_name = "memory"

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._store: dict[str, tuple[float, str]] = {}
        self._rate_windows: dict[str, deque[float]] = defaultdict(deque)
        self._hits = 0
        self._misses = 0

    def get_json(self, key: str, namespace: str = "default") -> Any | None:
        now = time.monotonic()
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                self._misses += 1
                metrics.inc_counter(
                    "cache_operations_total",
                    labels={"namespace": namespace, "result": "miss"},
                )
                return None
            expires_at, raw = entry
            if now >= expires_at:
                del self._store[key]
                self._misses += 1
                metrics.inc_counter(
                    "cache_operations_total",
                    labels={"namespace": namespace, "result": "miss"},
                )
                return None
            self._hits += 1
            metrics.inc_counter(
                "cache_operations_total",
                labels={"namespace": namespace, "result": "hit"},
            )
            return json.loads(raw)

    def set_json(
        self, key: str, value: Any, ttl_seconds: int = 45, namespace: str = "default"
    ) -> None:
        expires_at = time.monotonic() + max(1, ttl_seconds)
        raw = json.dumps(value, default=str)
        with self._lock:
            self._store[key] = (expires_at, raw)

    def delete(self, key: str) -> None:
        with self._lock:
            self._store.pop(key, None)

    def delete_prefix(self, prefix: str) -> None:
        with self._lock:
            for k in [k for k in self._store if k.startswith(prefix)]:
                del self._store[k]

    def allow_rate_limit(
        self, bucket_key: str, limit: int, window_seconds: int = 60
    ) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            dq = self._rate_windows[bucket_key]
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if len(dq) >= limit:
                return False, 0
            dq.append(now)
            return True, limit - len(dq)

    def health(self) -> dict[str, object]:
        with self._lock:
            total = self._hits + self._misses
            hit_rate = round((self._hits / total) * 100.0, 1) if total else 0.0
            return {
                "backend": self.backend_name,
                "status": "UP",
                "keys": len(self._store),
                "hits": self._hits,
                "misses": self._misses,
                "hit_rate_pct": hit_rate,
            }


class RedisCache(CachePort):
    """Production Redis adapter with cache-aside TTL and sorted-set sliding window limiter."""

    backend_name = "redis"

    def __init__(self, redis_url: str) -> None:
        import redis  # type: ignore[import-not-found]

        self._client = redis.Redis.from_url(
            redis_url, decode_responses=True, socket_connect_timeout=3, socket_timeout=2
        )
        self._hits = 0
        self._misses = 0

    def get_json(self, key: str, namespace: str = "default") -> Any | None:
        try:
            raw = self._client.get(key)
        except Exception as exc:
            logger.warning("Redis GET failed (%s), treating as miss", exc)
            return None
        if raw is None:
            self._misses += 1
            metrics.inc_counter(
                "cache_operations_total",
                labels={"namespace": namespace, "result": "miss"},
            )
            return None
        self._hits += 1
        metrics.inc_counter(
            "cache_operations_total",
            labels={"namespace": namespace, "result": "hit"},
        )
        return json.loads(raw)

    def set_json(
        self, key: str, value: Any, ttl_seconds: int = 45, namespace: str = "default"
    ) -> None:
        try:
            self._client.setex(key, max(1, ttl_seconds), json.dumps(value, default=str))
        except Exception as exc:
            logger.warning("Redis SETEX failed (%s)", exc)

    def delete(self, key: str) -> None:
        try:
            self._client.delete(key)
        except Exception as exc:
            logger.warning("Redis DELETE failed (%s)", exc)

    def delete_prefix(self, prefix: str) -> None:
        try:
            keys = list(self._client.scan_iter(match=f"{prefix}*", count=200))
            if keys:
                self._client.delete(*keys)
        except Exception as exc:
            logger.warning("Redis delete_prefix failed (%s)", exc)

    def allow_rate_limit(
        self, bucket_key: str, limit: int, window_seconds: int = 60
    ) -> tuple[bool, int]:
        now = time.time()
        window_start = now - window_seconds
        rk = f"rl:{bucket_key}"
        try:
            pipe = self._client.pipeline()
            pipe.zremrangebyscore(rk, 0, window_start)
            pipe.zadd(rk, {f"{now:.6f}": now})
            pipe.zcard(rk)
            pipe.expire(rk, window_seconds + 5)
            _, _, count, _ = pipe.execute()
            allowed = count <= limit
            return allowed, max(0, limit - int(count))
        except Exception as exc:
            logger.warning("Redis rate-limit check failed (%s); failing open", exc)
            return True, limit

    def health(self) -> dict[str, object]:
        try:
            pong = bool(self._client.ping())
            total = self._hits + self._misses
            hit_rate = round((self._hits / total) * 100.0, 1) if total else 0.0
            return {
                "backend": self.backend_name,
                "status": "UP" if pong else "DOWN",
                "hits": self._hits,
                "misses": self._misses,
                "hit_rate_pct": hit_rate,
            }
        except Exception as exc:
            return {"backend": self.backend_name, "status": "DOWN", "error": str(exc)}


def build_cache(settings: Settings) -> CachePort:
    if settings.cache_backend.lower() == "redis":
        try:
            cache = RedisCache(settings.redis_url)
            if cache.health().get("status") == "UP":
                logger.info("Connected to Redis cache at %s", settings.redis_url)
                return cache
            logger.warning("Redis unavailable; falling back to in-memory cache")
        except Exception as exc:
            logger.warning("Redis adapter init failed (%s); using in-memory cache", exc)
    return InMemoryCache()
