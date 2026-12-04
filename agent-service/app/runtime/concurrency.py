"""Admission waiters and HTTP stream capacity."""
from __future__ import annotations

import asyncio
import threading
from collections import Counter
from contextlib import suppress

from starlette.responses import StreamingResponse

from .errors import CapacityExhausted, WorkerCapacityConflict


class AdmissionController:
    def __init__(self, wait_seconds: float, max_waiters: int, backpressure_429: bool):
        if min(wait_seconds, max_waiters) < 0:
            raise ValueError('admission limits must be nonnegative')
        self.wait_seconds = wait_seconds
        self.max_waiters = max_waiters
        self.enabled = backpressure_429 or wait_seconds > 0
        self._waiters: dict[asyncio.Event, asyncio.AbstractEventLoop] = {}
        self._lock = threading.Lock()
        self._rejected_total = 0

    @property
    def waiters(self) -> int:
        with self._lock:
            return len(self._waiters)

    @property
    def rejected_total(self) -> int:
        with self._lock:
            return self._rejected_total

    def notify(self) -> None:
        # Worker completion callbacks run on reader threads.
        with self._lock:
            for event, loop in self._waiters.items():
                with suppress(RuntimeError):  # The request loop may already have closed.
                    loop.call_soon_threadsafe(event.set)

    async def reserve(self, attempt):
        event = asyncio.Event()
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.wait_seconds
        try:
            while True:
                event.clear()
                # Subscribe before checking capacity so a worker callback cannot
                # release a slot between a failed check and subscription.
                with self._lock:
                    if self.wait_seconds and len(self._waiters) < self.max_waiters:
                        self._waiters[event] = loop
                try:
                    return attempt()
                except WorkerCapacityConflict as exc:
                    if not self.enabled:
                        raise
                    remaining = deadline - loop.time()
                    with self._lock:
                        if event not in self._waiters or remaining <= 0:
                            self._rejected_total += 1
                            raise CapacityExhausted(str(exc)) from exc
                    wait_for = remaining if exc.retry_in is None else min(remaining, exc.retry_in)
                    try:
                        await asyncio.wait_for(event.wait(), wait_for)
                    except TimeoutError:
                        if wait_for >= remaining:
                            with self._lock:
                                self._rejected_total += 1
                            raise CapacityExhausted(str(exc)) from exc
        finally:
            with self._lock:
                self._waiters.pop(event, None)


class SSECapacity:
    def __init__(self, max_connections: int, max_per_session: int):
        if min(max_connections, max_per_session) < 1:
            raise ValueError('SSE limits must be positive')
        self.max_connections = max_connections
        self.max_per_session = max_per_session
        self._active_connections = 0
        self._rejected_total = 0
        self._per_session: Counter[str] = Counter()
        self._lock = threading.Lock()

    def snapshot(self) -> dict:
        with self._lock:
            return {'activeConnections': self._active_connections, 'maxConnections': self.max_connections,
                    'rejectedTotal': self._rejected_total}

    def acquire(self, sid: str) -> None:
        with self._lock:
            if (self._active_connections >= self.max_connections
                    or self._per_session[sid] >= self.max_per_session):
                self._rejected_total += 1
                raise CapacityExhausted('SSE connection limit reached')
            self._active_connections += 1
            self._per_session[sid] += 1

    def release(self, sid: str) -> None:
        with self._lock:
            self._active_connections -= 1
            self._per_session[sid] -= 1
            if self._per_session[sid] == 0:
                del self._per_session[sid]


class LimitedEventStream(StreamingResponse):
    def __init__(self, content, capacity: SSECapacity, sid: str):
        super().__init__(content, media_type='text/event-stream')
        self.capacity = capacity
        self.sid = sid

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            self.capacity.release(self.sid)
