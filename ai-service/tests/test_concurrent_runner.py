import asyncio
import time

import pytest

from app.scheduler.concurrent_runner import BoundedConcurrentJobRunner


@pytest.mark.anyio
async def test_drain_processes_twelve_jobs_in_four_slots() -> None:
    remaining = 12
    inflight = peak = empty = 0
    workers = set()

    async def process(worker_id: str) -> bool:
        nonlocal remaining, inflight, peak, empty
        workers.add(worker_id)
        if not remaining:
            empty += 1
            return False
        remaining -= 1
        inflight += 1
        peak = max(peak, inflight)
        await asyncio.sleep(0.12)
        inflight -= 1
        return True

    runner = BoundedConcurrentJobRunner("test-throughput", "worker", process, 4, 1)
    started = time.monotonic()
    await runner.drain()
    assert time.monotonic() - started < 0.8
    assert remaining == inflight == 0
    assert peak == 4
    assert empty == 1
    assert workers == {f"worker-slot-{slot}" for slot in range(4)}


@pytest.mark.anyio
async def test_error_and_timeout_are_isolated() -> None:
    ready = asyncio.Barrier(3)
    completed = asyncio.Event()
    timed_out = asyncio.Event()
    attempted = set()

    async def process(worker_id: str) -> bool:
        if worker_id in attempted:
            return False
        attempted.add(worker_id)
        await ready.wait()
        if worker_id.endswith("-0"):
            raise RuntimeError("test failure")
        if worker_id.endswith("-1"):
            try:
                await asyncio.sleep(10)
            finally:
                timed_out.set()
        await asyncio.sleep(0.01)
        completed.set()
        return True

    runner = BoundedConcurrentJobRunner("test-failure", "worker", process, 3, 0.1)
    await runner.drain()
    assert completed.is_set()
    assert timed_out.is_set()


@pytest.mark.anyio
async def test_shutdown_finishes_active_work_and_cancels_after_grace_period() -> None:
    started = asyncio.Event()
    finished = asyncio.Event()
    cleaned = asyncio.Event()
    calls = 0

    async def process(worker_id: str) -> bool:
        nonlocal calls
        calls += 1
        if worker_id.endswith("-0"):
            await asyncio.sleep(0.01)
            finished.set()
            return True
        started.set()
        try:
            await asyncio.sleep(10)
        finally:
            cleaned.set()
        return True

    runner = BoundedConcurrentJobRunner("test-shutdown", "worker", process, 2, 10)
    drain = asyncio.create_task(runner.drain())
    await started.wait()
    await runner.shutdown(timeout=0.1)
    await drain
    await runner.drain()
    assert finished.is_set() and cleaned.is_set()
    assert calls == 2


@pytest.mark.anyio
async def test_concurrent_material_blocking_phases_leave_event_loop_responsive() -> None:
    from threading import Event

    from app.material.chunking import MaterialChunker
    from app.material.parsers import MaterialParser
    from app.material.processing import MaterialProcessingService, ProcessingJob

    phases = {name: (Event(), Event()) for name in ("parse", "split", "upsert")}
    completed = set()
    failures = []

    def wait_for_heartbeat(name: str) -> None:
        entered, tick = phases[name]
        entered.set()
        assert tick.wait(1), f"Blocked event loop during {name}"

    async def heartbeat() -> None:
        while any(not tick.is_set() for _, tick in phases.values()):
            for entered, tick in phases.values():
                if entered.is_set():
                    tick.set()
            await asyncio.sleep(0.001)

    class BlockingParser(MaterialParser):
        def parse(self, material_type, content):
            wait_for_heartbeat("parse")
            return super().parse(material_type, content)

    class BlockingChunker(MaterialChunker):
        def split(self, document):
            wait_for_heartbeat("split")
            return super().split(document)

    class BlockingIndex:
        def upsert(self, material, chunks):
            wait_for_heartbeat("upsert")

    class Backend:
        async def claim_material_job(self, worker_id, lease_seconds):
            return ProcessingJob(worker_id, worker_id, "owner", "Notes", "TEXT", "REFERENCE", "LOCAL_ONLY")

        async def download_material_content(self, material_id):
            return b"Material text"

        async def complete_material_job(self, job_id, payload):
            assert payload["workerId"] == job_id
            completed.add(job_id)

        async def fail_material_job(self, job_id, worker_id, error):
            failures.append(job_id)

    service = MaterialProcessingService(
        Backend(), None, worker_id="fallback", parser=BlockingParser(),
        chunker=BlockingChunker(), index=BlockingIndex(),
    )
    beat = asyncio.create_task(heartbeat())
    try:
        assert await asyncio.gather(service.process_once("slot-0"), service.process_once("slot-1")) == [True, True]
        await asyncio.wait_for(beat, 1)
        assert completed == {"slot-0", "slot-1"}
        assert not failures
    finally:
        beat.cancel()
        await asyncio.gather(beat, return_exceptions=True)
