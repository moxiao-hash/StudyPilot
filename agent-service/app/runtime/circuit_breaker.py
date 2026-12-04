"""Thread-safe circuit breakers for synchronous upstream calls."""
from __future__ import annotations

import math
import threading
import time
from collections.abc import Callable

from .errors import CircuitOpen, UpstreamFailed


class CircuitBreaker:
    def __init__(self, failure_threshold=5, recovery_timeout_seconds=30.0,
                 half_open_max_calls=1, clock=time.monotonic, *,
                 is_failure: Callable[[Exception], bool] | None = None):
        if min(failure_threshold, recovery_timeout_seconds, half_open_max_calls) <= 0:
            raise ValueError('circuit breaker limits must be positive')
        self._threshold = failure_threshold
        self._cooldown = recovery_timeout_seconds
        self._max_probes = half_open_max_calls
        self._clock = clock
        self._is_failure = is_failure or (lambda exc: isinstance(exc, (UpstreamFailed, TimeoutError)))
        self._lock = threading.Lock()
        self._state = 'CLOSED'
        self._generation = 0
        self._probes = 0
        self._retry_at = 0.0
        self._streak = self._failures = self._trips = 0

    def _transition(self, state: str) -> None:
        self._state = state
        self._generation += 1
        self._probes = 0

    def _expire_cooldown(self) -> None:
        if self._state == 'OPEN' and self._clock() >= self._retry_at:
            self._transition('HALF_OPEN')

    def _check_available(self) -> None:
        self._expire_cooldown()
        if self._state == 'OPEN':
            raise CircuitOpen(max(1, math.ceil(self._retry_at - self._clock())))
        if self._state == 'HALF_OPEN' and self._probes >= self._max_probes:
            raise CircuitOpen(1)

    def check_available(self) -> None:
        """Fail before changing local state when upstream already rejects calls."""
        with self._lock:
            self._check_available()

    def _acquire(self) -> int:
        with self._lock:
            self._check_available()
            if self._state == 'HALF_OPEN':
                self._probes += 1
            return self._generation

    def _complete(self, generation: int, failure: bool | None) -> None:
        with self._lock:
            if failure:
                self._failures += 1
            if generation != self._generation:
                return
            probing = self._state == 'HALF_OPEN'
            if probing:
                self._probes -= 1
            if failure is None:
                return
            if not failure:
                self._streak = 0
                if probing:
                    self._transition('CLOSED')
                return
            self._streak += 1
            if probing or self._streak >= self._threshold:
                self._trips += 1
                self._retry_at = self._clock() + self._cooldown
                self._transition('OPEN')

    def call(self, operation, *args, **kwargs):
        generation = self._acquire()
        outcome = None
        try:
            result = operation(*args, **kwargs)
            outcome = False
            return result
        except Exception as exc:
            if self._is_failure(exc):
                outcome = True
            raise
        finally:
            self._complete(generation, outcome)

    def snapshot(self) -> dict:
        with self._lock:
            self._expire_cooldown()
            return {'state': self._state, 'consecutiveFailures': self._streak,
                    'failuresTotal': self._failures, 'tripsTotal': self._trips}


class CircuitBreakerRegistry:
    def __init__(self, **breakers: CircuitBreaker):
        self._breakers = breakers

    def snapshot(self) -> dict:
        return {name: breaker.snapshot() for name, breaker in self._breakers.items()}
