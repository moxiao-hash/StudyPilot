#!/usr/bin/env python3
"""Run the HC-M3 comparison with in-process ASGI and mock workers.

Use the agent-service test Python (FastAPI and httpx). No sockets, provider
credentials or paid calls are used. The baseline models four hard slots and
unprotected worker calls on the same HTTP stack.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

SERVICE = Path(__file__).resolve().parents[2] / 'agent-service'
sys.path.insert(0, str(SERVICE))

from app.api.main import create_app
from app.runtime.circuit_breaker import CircuitBreaker
from app.runtime.errors import UpstreamFailed
from tests.fakes import FakeControlWorker


class MockWorker(FakeControlWorker):
    def call(self, op, params, timeout_seconds=None):
        if op in ('create', 'resume', 'prompt'):
            time.sleep(.015)
        return super().call(op, params, timeout_seconds)


def identity(owner):
    return {'identity': {'issuer': 'studypilot-java', 'subjectRef': owner}}


async def run_load(state_dir: Path, requests: int, modern: bool) -> dict:
    options = dict(worker_limit=16, per_owner_worker_limit=4, admission_wait_seconds=.12,
                   backpressure_429=True) if modern else dict(worker_limit=4)
    app = create_app(state_dir, worker_factory=MockWorker, **options)
    manager = app.state.manager
    if not modern:
        manager.create = partial(manager.create, reclaim=False)
    base = '/agent/v1/sessions'
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://bench') as client:
        async def create_and_prompt(index):
            request = identity(f'user-{index % 4}')
            created = await client.post(base, json=request)
            if created.status_code != 200:
                return created.status_code, None, request
            sid = created.json()['session']['sessionId']
            prompt = await client.post(f'{base}/{sid}/prompt', json={
                'prompt': {'messageId': f'message-{index}', 'content': 'local benchmark'},
            })
            return prompt.status_code, sid, request

        start = time.perf_counter()
        results = await asyncio.gather(*(create_and_prompt(index) for index in range(requests)))
        elapsed = time.perf_counter() - start
        accepted = sum(code == 200 for code, _, _ in results)
        throttled = sum(code == 429 for code, _, _ in results)
        for code, sid, _ in results:
            if code == 200:
                manager.append_event(sid, f'finish-{sid}', 'TURN_FINISHED', {}, 'turn-fake0001')
        first = next(((sid, body) for code, sid, body in results if code == 200), None)
        recoveries = suspended = 0
        if first is not None:
            sid, body = first
            for _ in range(4):
                await client.post(base, json=body)
            suspended = int(manager.get(sid).extra.get('suspendedReason') is not None)
            if suspended:
                response = await client.post(f'{base}/{sid}/resume', json=body)
                recoveries = int(response.status_code == 200 and manager.get(sid).status == 'READY')
        return {
            'requests': requests, 'accepted': accepted, 'accepted_rate': accepted / requests,
            'rejected_409': sum(code == 409 for code, _, _ in results),
            'rejected_429': throttled, 'backpressure_rate': throttled / requests,
            'load_seconds': round(elapsed, 4), 'suspended': manager.suspended_total,
            'resume_attempts': suspended, 'resumed': recoveries,
            'resume_rate': recoveries / suspended if suspended else None,
        }


def time_outage(modern: bool) -> dict:
    breaker = CircuitBreaker()
    calls = 0

    def unavailable():
        nonlocal calls
        calls += 1
        time.sleep(.02)
        raise UpstreamFailed('simulated upstream outage')

    operation = partial(breaker.call, unavailable) if modern else unavailable
    for _ in range(5):
        try:
            operation()
        except UpstreamFailed:
            pass
    before = calls
    start = time.perf_counter()
    try:
        operation()
    except Exception as exc:
        return {'failure_code': exc.code, 'failure_ms': round((time.perf_counter() - start) * 1000, 3),
                'extra_upstream_calls': calls - before}


async def main(requests: int):
    with TemporaryDirectory(prefix='hc-m3-bench-', dir=SERVICE) as tmp:
        root = Path(tmp)
        baseline = await run_load(root / 'baseline', requests, modern=False)
        modern = await run_load(root / 'hc-m3', requests, modern=True)
    results = {'baseline': {**baseline, 'outage': time_outage(modern=False)},
               'hc_m3': {**modern, 'outage': time_outage(modern=True)}}
    print(json.dumps(results, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--requests', type=int, default=40)
    args = parser.parse_args()
    if args.requests < 1:
        parser.error('--requests must be positive')
    asyncio.run(main(args.requests))
