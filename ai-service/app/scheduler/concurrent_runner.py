"""Drain one lease queue with a fixed number of asynchronous worker slots."""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable

from prometheus_client import Counter, Gauge, Histogram

logger = logging.getLogger(__name__)
INFLIGHT = Gauge("studypilot_ai_worker_inflight", "Active worker attempts", ("queue",))
JOBS = Counter("studypilot_ai_worker_jobs_total", "Worker attempts", ("queue", "outcome"))
DURATION = Histogram("studypilot_ai_worker_duration_seconds", "Worker attempt duration", ("queue",))


class BoundedConcurrentJobRunner:
    def __init__(
        self,
        queue: str,
        worker_id: str,
        process_once: Callable[[str], Awaitable[bool]],
        max_concurrency: int,
        job_timeout_seconds: float,
    ) -> None:
        if max_concurrency < 1 or job_timeout_seconds <= 0:
            raise ValueError("Worker concurrency and timeout must be positive")
        self._queue = queue
        self._worker_id = worker_id
        self._process_once = process_once
        self._max_concurrency = max_concurrency
        self._timeout = job_timeout_seconds
        self._slots = asyncio.Semaphore(max_concurrency)
        self._tasks: list[asyncio.Task[None]] = []
        self._closed = False

    async def drain(self) -> None:
        if self._closed or self._tasks:
            return
        empty = asyncio.Event()
        self._tasks = [
            asyncio.create_task(self._run_slot(f"{self._worker_id}-slot-{slot}", empty))
            for slot in range(self._max_concurrency)
        ]
        try:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        finally:
            self._tasks = []

    async def _run_slot(self, worker_id: str, empty: asyncio.Event) -> None:
        inflight = INFLIGHT.labels(self._queue)
        duration = DURATION.labels(self._queue)

        async def poll() -> bool | None:
            if self._closed or empty.is_set():
                return None
            processed = await self._process_once(worker_id)
            if not processed:
                empty.set()
            return processed

        async with self._slots:
            while not self._closed and not empty.is_set():
                outcome = "cancelled"
                started = time.monotonic()
                inflight.inc()
                try:
                    processed = await asyncio.wait_for(poll(), timeout=self._timeout)
                    if processed is None:
                        outcome = None
                        return
                    if not processed:
                        outcome = "empty"
                        return
                    outcome = "processed"
                except TimeoutError:
                    outcome = "timeout"
                    logger.warning("Worker attempt timed out for queue %s", self._queue)
                    return
                except Exception:
                    outcome = "error"
                    logger.exception("Worker attempt failed for queue %s", self._queue)
                    return
                finally:
                    inflight.dec()
                    duration.observe(time.monotonic() - started)
                    if outcome is not None:
                        JOBS.labels(self._queue, outcome).inc()

    async def shutdown(self, timeout: float) -> None:
        self._closed = True
        if not self._tasks:
            return
        _, pending = await asyncio.wait(self._tasks, timeout=timeout)
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
