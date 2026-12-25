import asyncio
import time

import pytest

from app.core.reliability import (
    CircuitBreaker,
    CircuitBreakerOpenError,
    CircuitState,
    RetryPolicy,
    retry_async,
)
from app.infra.cache import InMemoryCache


def test_circuit_breaker_full_lifecycle():
    cb = CircuitBreaker(
        "test_dep",
        failure_threshold=2,
        recovery_timeout_seconds=0.15,
        half_open_success_threshold=2,
    )

    # Trigger 2 consecutive failures -> OPEN
    for _ in range(2):
        with pytest.raises(RuntimeError):
            cb.call_sync(lambda: (_ for _ in ()).throw(RuntimeError("boom")))
    assert cb.status()["state"] == CircuitState.OPEN.value

    # Short-circuited immediately while OPEN
    with pytest.raises(CircuitBreakerOpenError):
        cb.call_sync(lambda: "ok")
    assert cb.status()["total_short_circuits"] == 1

    # Wait recovery timeout -> HALF_OPEN -> 2 successes -> CLOSED
    time.sleep(0.18)
    assert cb.call_sync(lambda: "ok") == "ok"
    assert cb.status()["state"] == CircuitState.HALF_OPEN.value
    assert cb.call_sync(lambda: "ok") == "ok"
    assert cb.status()["state"] == CircuitState.CLOSED.value


def test_retry_async_succeeds_after_transient_failures():
    attempts = {"count": 0}

    async def flaky():
        attempts["count"] += 1
        if attempts["count"] < 3:
            raise TimeoutError("transient timeout")
        return "recovered"

    policy = RetryPolicy(max_retries=3, base_delay_seconds=0.005, max_delay_seconds=0.02, jitter=True)
    result, retries_used = asyncio.run(retry_async(flaky, policy, "test_op"))
    assert result == "recovered"
    assert retries_used == 2


def test_sliding_window_rate_limiter():
    cache = InMemoryCache()
    assert cache.allow_rate_limit("client:1", limit=2, window_seconds=10) == (True, 1)
    assert cache.allow_rate_limit("client:1", limit=2, window_seconds=10) == (True, 0)
    assert cache.allow_rate_limit("client:1", limit=2, window_seconds=10) == (False, 0)
