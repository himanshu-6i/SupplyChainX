"""Reliability primitives: exponential backoff with jitter, circuit breaker, chaos toggles.

Follows AWS Builders' Library best practices:
- Full-jitter exponential backoff prevents thundering herds on downstream recovery.
- Three-state Circuit Breaker (CLOSED -> OPEN -> HALF_OPEN) isolates failing dependencies.
- Controlled fault-injection registry allows live demos of failure recovery & DLQ replay.
"""

from __future__ import annotations

import asyncio
import enum
import random
import threading
import time
from dataclasses import dataclass, field
from typing import Awaitable, Callable, TypeVar

from app.core.metrics import metrics

T = TypeVar("T")


class CircuitState(str, enum.Enum):
    CLOSED = "CLOSED"
    HALF_OPEN = "HALF_OPEN"
    OPEN = "OPEN"


_STATE_TO_GAUGE = {
    CircuitState.CLOSED: 0.0,
    CircuitState.HALF_OPEN: 1.0,
    CircuitState.OPEN: 2.0,
}


class CircuitBreakerOpenError(RuntimeError):
    """Raised when a call is short-circuited because the breaker is OPEN."""

    def __init__(self, breaker_name: str, retry_after_seconds: float) -> None:
        self.breaker_name = breaker_name
        self.retry_after_seconds = retry_after_seconds
        super().__init__(
            f"Circuit breaker '{breaker_name}' is OPEN (retry after {retry_after_seconds:.1f}s)"
        )


@dataclass
class RetryPolicy:
    max_retries: int = 3
    base_delay_seconds: float = 0.05
    max_delay_seconds: float = 1.5
    jitter: bool = True

    def compute_delay(self, attempt: int) -> float:
        """Attempt is 1-indexed retry attempt number."""
        cap = min(self.max_delay_seconds, self.base_delay_seconds * (2 ** (attempt - 1)))
        if self.jitter:
            # AWS "Full Jitter" strategy
            return random.uniform(0.0, cap)
        return cap


class CircuitBreaker:
    """Thread-safe three-state circuit breaker."""

    def __init__(
        self,
        name: str,
        failure_threshold: int = 3,
        recovery_timeout_seconds: float = 15.0,
        half_open_success_threshold: int = 2,
    ) -> None:
        self.name = name
        self.failure_threshold = failure_threshold
        self.recovery_timeout_seconds = recovery_timeout_seconds
        self.half_open_success_threshold = half_open_success_threshold

        self._lock = threading.Lock()
        self._state = CircuitState.CLOSED
        self._consecutive_failures = 0
        self._consecutive_successes = 0
        self._total_failures = 0
        self._total_successes = 0
        self._total_short_circuits = 0
        self._opened_at: float | None = None
        self._last_error: str | None = None
        self._last_transition_at = time.time()
        metrics.set_gauge("circuit_breaker_state", 0.0, {"breaker": self.name})

    def _transition(self, new_state: CircuitState) -> None:
        if self._state != new_state:
            self._state = new_state
            self._last_transition_at = time.time()
            metrics.set_gauge(
                "circuit_breaker_state",
                _STATE_TO_GAUGE[new_state],
                {"breaker": self.name},
            )

    def _check_allow(self) -> None:
        with self._lock:
            if self._state == CircuitState.OPEN:
                elapsed = time.time() - (self._opened_at or 0.0)
                if elapsed >= self.recovery_timeout_seconds:
                    self._transition(CircuitState.HALF_OPEN)
                    self._consecutive_successes = 0
                else:
                    self._total_short_circuits += 1
                    raise CircuitBreakerOpenError(
                        self.name, self.recovery_timeout_seconds - elapsed
                    )

    def record_success(self) -> None:
        with self._lock:
            self._total_successes += 1
            self._consecutive_failures = 0
            if self._state == CircuitState.HALF_OPEN:
                self._consecutive_successes += 1
                if self._consecutive_successes >= self.half_open_success_threshold:
                    self._opened_at = None
                    self._transition(CircuitState.CLOSED)
            elif self._state == CircuitState.CLOSED:
                self._consecutive_successes += 1

    def record_failure(self, exc: Exception) -> None:
        with self._lock:
            self._total_failures += 1
            self._consecutive_successes = 0
            self._consecutive_failures += 1
            self._last_error = str(exc)
            if self._state == CircuitState.HALF_OPEN:
                self._opened_at = time.time()
                self._transition(CircuitState.OPEN)
            elif (
                self._state == CircuitState.CLOSED
                and self._consecutive_failures >= self.failure_threshold
            ):
                self._opened_at = time.time()
                self._transition(CircuitState.OPEN)

    def reset(self) -> None:
        with self._lock:
            self._consecutive_failures = 0
            self._consecutive_successes = 0
            self._opened_at = None
            self._last_error = None
            self._transition(CircuitState.CLOSED)

    def force_open(self, reason: str = "manual_trip") -> None:
        with self._lock:
            self._last_error = reason
            self._opened_at = time.time()
            self._transition(CircuitState.OPEN)

    async def call_async(self, func: Callable[[], Awaitable[T]]) -> T:
        self._check_allow()
        try:
            result = await func()
        except Exception as exc:
            self.record_failure(exc)
            raise
        else:
            self.record_success()
            return result

    def call_sync(self, func: Callable[[], T]) -> T:
        self._check_allow()
        try:
            result = func()
        except Exception as exc:
            self.record_failure(exc)
            raise
        else:
            self.record_success()
            return result

    def status(self) -> dict[str, object]:
        with self._lock:
            retry_after = 0.0
            if self._state == CircuitState.OPEN and self._opened_at is not None:
                retry_after = max(
                    0.0, self.recovery_timeout_seconds - (time.time() - self._opened_at)
                )
            return {
                "name": self.name,
                "state": self._state.value,
                "failure_threshold": self.failure_threshold,
                "recovery_timeout_seconds": self.recovery_timeout_seconds,
                "consecutive_failures": self._consecutive_failures,
                "total_failures": self._total_failures,
                "total_successes": self._total_successes,
                "total_short_circuits": self._total_short_circuits,
                "retry_after_seconds": round(retry_after, 1),
                "last_error": self._last_error,
                "last_transition_at": self._last_transition_at,
            }


async def retry_async(
    func: Callable[[], Awaitable[T]],
    policy: RetryPolicy,
    operation_name: str,
    on_retry: Callable[[int, Exception, float], None] | None = None,
    non_retryable: tuple[type[Exception], ...] = (CircuitBreakerOpenError,),
) -> tuple[T, int]:
    """Execute async callable with exponential backoff + jitter. Returns (result, attempts)."""
    attempt = 0
    while True:
        try:
            return await func(), attempt
        except non_retryable:
            raise
        except Exception as exc:
            if attempt >= policy.max_retries:
                raise
            attempt += 1
            delay = policy.compute_delay(attempt)
            metrics.inc_counter(
                "event_retries_total", labels={"operation": operation_name}
            )
            if on_retry is not None:
                on_retry(attempt, exc, delay)
            await asyncio.sleep(delay)


def retry_sync(
    func: Callable[[], T],
    policy: RetryPolicy,
    operation_name: str,
    non_retryable: tuple[type[Exception], ...] = (CircuitBreakerOpenError,),
) -> tuple[T, int]:
    attempt = 0
    while True:
        try:
            return func(), attempt
        except non_retryable:
            raise
        except Exception:
            if attempt >= policy.max_retries:
                raise
            attempt += 1
            delay = policy.compute_delay(attempt)
            metrics.inc_counter(
                "event_retries_total", labels={"operation": operation_name}
            )
            time.sleep(delay)


@dataclass
class ChaosSettings:
    """Controlled fault-injection state for demonstrating resilience in real time."""

    carrier_api_fail_rate: float = 0.0
    consumer_fail_next_count: int = 0
    force_inventory_shortage: bool = False
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def should_fail_carrier(self) -> bool:
        with self._lock:
            return self.carrier_api_fail_rate > 0 and (
                random.random() < self.carrier_api_fail_rate
            )

    def consume_forced_consumer_failure(self) -> bool:
        with self._lock:
            if self.consumer_fail_next_count > 0:
                self.consumer_fail_next_count -= 1
                return True
            return False

    def snapshot(self) -> dict[str, object]:
        with self._lock:
            return {
                "carrier_api_fail_rate": self.carrier_api_fail_rate,
                "consumer_fail_next_count": self.consumer_fail_next_count,
                "force_inventory_shortage": self.force_inventory_shortage,
            }

    def update(
        self,
        carrier_api_fail_rate: float | None = None,
        consumer_fail_next_count: int | None = None,
        force_inventory_shortage: bool | None = None,
    ) -> dict[str, object]:
        with self._lock:
            if carrier_api_fail_rate is not None:
                self.carrier_api_fail_rate = max(0.0, min(1.0, carrier_api_fail_rate))
            if consumer_fail_next_count is not None:
                self.consumer_fail_next_count = max(0, consumer_fail_next_count)
            if force_inventory_shortage is not None:
                self.force_inventory_shortage = bool(force_inventory_shortage)
            return {
                "carrier_api_fail_rate": self.carrier_api_fail_rate,
                "consumer_fail_next_count": self.consumer_fail_next_count,
                "force_inventory_shortage": self.force_inventory_shortage,
            }


class BreakerRegistry:
    def __init__(self) -> None:
        self._breakers: dict[str, CircuitBreaker] = {
            "carrier_gateway": CircuitBreaker(
                "carrier_gateway", failure_threshold=3, recovery_timeout_seconds=12.0
            ),
            "notification_service": CircuitBreaker(
                "notification_service",
                failure_threshold=4,
                recovery_timeout_seconds=10.0,
            ),
            "geocoding_provider": CircuitBreaker(
                "geocoding_provider", failure_threshold=3, recovery_timeout_seconds=15.0
            ),
        }

    def get(self, name: str) -> CircuitBreaker:
        if name not in self._breakers:
            self._breakers[name] = CircuitBreaker(name)
        return self._breakers[name]

    def all_statuses(self) -> list[dict[str, object]]:
        return [b.status() for b in self._breakers.values()]


breakers = BreakerRegistry()
chaos = ChaosSettings()
