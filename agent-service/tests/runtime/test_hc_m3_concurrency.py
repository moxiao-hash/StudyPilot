import pytest

from app.runtime.errors import Conflict
from app.runtime.sessions import SessionManager


def test_owner_quota_suspends_ready_and_preserves_history(tmp_path):
    manager = SessionManager(tmp_path, worker_limit=3, per_owner_worker_limit=1)
    first = manager.create('fixed', 'cfg', business_owner='alice', reclaim=True)
    manager.append_event(first.session_id, 'progress-1', 'PROGRESS', {})
    other = manager.create('fixed', 'cfg', business_owner='bob', reclaim=True)
    second = manager.create('fixed', 'cfg', business_owner='alice', reclaim=True)
    lost = manager.get(first.session_id)
    assert lost.status == 'LOST'
    assert lost.worker_pid is None
    assert lost.extra['suspendedReason'] == 'worker limit reclaim'
    assert manager.get(other.session_id).status == 'READY'
    manager.mark_running(second.session_id)
    with pytest.raises(Conflict):
        manager.open_for_resume(first.session_id, 'fixed')
    manager.close(second.session_id)
    assert manager.open_for_resume(first.session_id, 'fixed').status == 'READY'
    assert manager.read_events(first.session_id, 1)[0]['eventId'] == 'progress-1'
    assert SessionManager(tmp_path)._count_active_workers('alice') == 1


def test_cross_owner_reclaim_observes_grace_and_never_evicts_running(tmp_path):
    from time import time

    manager = SessionManager(tmp_path, worker_limit=2, reclaim_grace_seconds=60)
    ready = manager.create('one', 'cfg')
    running = manager.create('two', 'cfg')
    manager.mark_running(running.session_id)
    with pytest.raises(Conflict):
        manager.create('three', 'cfg')
    assert manager._reclaim_oldest_ready(grace_seconds=60, now=time() + 61) == ready.session_id
    assert manager.get(running.session_id).status == 'RUNNING'


def test_admission_wakes_on_turn_finish_and_rejects_queue_overflow(tmp_path):
    import asyncio

    import httpx
    from app.api.main import create_app
    from tests.fakes import FakeControlWorker

    async def scenario():
        app = create_app(tmp_path, worker_factory=FakeControlWorker, worker_limit=1,
                         admission_wait_seconds=.5, max_waiters=1, backpressure_429=True)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
            body = {'identity': {'issuer': 'studypilot-java', 'subjectRef': 'one'}}
            first = await client.post('/agent/v1/sessions', json=body)
            sid = first.json()['session']['sessionId']
            app.state.manager.mark_running(sid, 'turn-1')
            queued = asyncio.create_task(client.post('/agent/v1/sessions', json=body))
            for _ in range(100):
                health = (await client.get('/agent/v1/health')).json()
                if health['capacity']['waiters'] == 1:
                    break
                await asyncio.sleep(.001)
            assert health['capacity']['waiters'] == 1
            overflow = await client.post('/agent/v1/sessions', json=body)
            assert overflow.status_code == 429
            assert overflow.json()['error']['code'] == 'CAPACITY_EXHAUSTED'
            assert overflow.headers['retry-after'] == '1'
            await asyncio.to_thread(app.state.manager.open_for_resume, sid, 'one')
            assert not queued.done()
            # Exercise the same callback that runs on the control worker reader thread.
            await asyncio.to_thread(app.state.manager.append_event, sid, 'finished',
                                    'TURN_FINISHED', {}, 'turn-1')
            assert (await queued).status_code == 200
            assert app.state.manager.get(sid).status == 'LOST'
            health = (await client.get('/agent/v1/health')).json()['capacity']
            assert health['waiters'] == 0
            assert health['suspendedTotal'] == health['backpressureRejectedTotal'] == 1
            metrics = await client.get('/agent/v1/metrics')
            assert 'version=0.0.4' in metrics.headers['content-type']
            assert 'studypilot_agent_sessions_suspended_total 1\n' in metrics.text

    asyncio.run(scenario())


def test_admission_wait_timeout_and_cancellation_release_waiter():
    import asyncio

    from app.runtime.concurrency import AdmissionController
    from app.runtime.errors import CapacityExhausted, WorkerCapacityConflict

    def busy():
        raise WorkerCapacityConflict('busy')

    async def scenario():
        admission = AdmissionController(.02, 1, True)
        waiting = asyncio.create_task(admission.reserve(busy))
        await asyncio.sleep(0)
        assert admission.waiters == 1
        waiting.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiting
        assert admission.waiters == 0
        with pytest.raises(CapacityExhausted):
            await admission.reserve(busy)
        assert admission.waiters == 0
        assert admission.rejected_total == 1

    asyncio.run(scenario())


def test_lifespan_reaps_idle_worker_and_restores_same_session(tmp_path):
    import time

    from app.api.main import create_app
    from fastapi.testclient import TestClient
    from tests.fakes import FakeControlWorker

    app = create_app(tmp_path, worker_factory=FakeControlWorker, idle_seconds=.02,
                     idle_sweep_interval_seconds=.01)
    body = {'identity': {'issuer': 'studypilot-java', 'subjectRef': 'one'}}
    with TestClient(app) as client:
        sid = client.post('/agent/v1/sessions', json=body).json()['session']['sessionId']
        worker = app.state.workers[sid]
        deadline = time.monotonic() + 2
        while worker.is_alive() and time.monotonic() < deadline:
            time.sleep(.005)
        assert not worker.is_alive()
        assert app.state.manager.get(sid).extra['suspendedReason'] == 'idle timeout'
        assert client.post(f'/agent/v1/sessions/{sid}/resume', json=body).status_code == 200
        assert app.state.workers[sid] is not worker


@pytest.mark.parametrize('max_connections', [1, 2])
def test_sse_global_and_session_limits_release_on_disconnect(tmp_path, max_connections):
    import asyncio

    import httpx
    from app.api.main import create_app
    from tests.fakes import FakeControlWorker

    async def scenario():
        app = create_app(tmp_path, worker_factory=FakeControlWorker,
                         max_sse_connections=max_connections, max_sse_per_session=1)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
            body = {'identity': {'issuer': 'studypilot-java', 'subjectRef': 'one'}}
            first, second = [(await client.post('/agent/v1/sessions', json=body)).json()['session']['sessionId']
                             for _ in range(2)]
            for sid in (first, second):
                path = f'/agent/v1/sessions/{sid}/events'
                connected, disconnected = asyncio.Event(), asyncio.Event()

                async def receive():
                    await disconnected.wait()
                    return {'type': 'http.disconnect'}

                async def send(message):
                    if message['type'] == 'http.response.start':
                        assert message['status'] == 200
                        connected.set()

                stream = asyncio.create_task(app({
                    'type': 'http', 'asgi': {'version': '3.0', 'spec_version': '2.3'},
                    'http_version': '1.1', 'method': 'GET', 'scheme': 'http', 'path': path,
                    'query_string': b'', 'headers': [], 'client': ('127.0.0.1', 1000),
                    'server': ('test', 80),
                }, receive, send))
                try:
                    await asyncio.wait_for(connected.wait(), 1)
                    for refused_sid in ((first, second) if max_connections == 1 else (sid,)):
                        refused = await client.get(f'/agent/v1/sessions/{refused_sid}/events')
                        assert refused.status_code == 429
                        assert refused.headers['retry-after'] == '1'
                finally:
                    disconnected.set()
                    await asyncio.wait_for(stream, 1)
                assert (await client.get('/agent/v1/health')).json()['sse']['activeConnections'] == 0

    asyncio.run(scenario())


def test_worker_startup_failures_trip_and_reject_without_starting_another_worker(tmp_path):
    from app.api.main import create_app
    from fastapi.testclient import TestClient

    starts = []

    def broken_worker(sid):
        starts.append(sid)
        raise TimeoutError('startup timed out')

    app = create_app(tmp_path, worker_factory=broken_worker)
    body = {'identity': {'issuer': 'studypilot-java', 'subjectRef': 'one'}}
    with TestClient(app) as client:
        for _ in range(5):
            assert client.post('/agent/v1/sessions', json=body).status_code == 502
        rejected = client.post('/agent/v1/sessions', json=body)
        assert rejected.status_code == 503
        assert rejected.json()['error']['code'] == 'UPSTREAM_CIRCUIT_OPEN'
        assert int(rejected.headers['retry-after']) > 0
        assert len(starts) == 5
        assert client.get('/agent/v1/health').json()['capacity']['activeWorkers'] == 0


def test_prompt_restores_suspended_session_without_replay(tmp_path):
    from app.api.main import create_app
    from fastapi.testclient import TestClient
    from tests.fakes import FakeControlWorker

    app = create_app(tmp_path, worker_factory=FakeControlWorker, worker_limit=1)
    identity = {'identity': {'issuer': 'studypilot-java', 'subjectRef': 'one'}}
    with TestClient(app) as client:
        first = client.post('/agent/v1/sessions', json=identity).json()['session']['sessionId']
        app.state.manager.append_event(first, 'retained-event', 'PROGRESS', {'description': 'saved'})
        client.post('/agent/v1/sessions', json=identity)
        assert app.state.manager.get(first).status == 'LOST'
        response = client.post(f'/agent/v1/sessions/{first}/prompt', json={
            'prompt': {'messageId': 'new-message', 'content': 'go'},
        })
        assert response.status_code == 200
        assert [op for op, _ in app.state.workers[first].calls] == ['resume', 'prompt']
        assert app.state.manager.read_events(first, 1)[0]['eventId'] == 'retained-event'


def test_environment_overrides_concurrency_settings(tmp_path, monkeypatch):
    from app.api.main import create_app
    from fastapi.testclient import TestClient
    from tests.fakes import FakeControlWorker

    monkeypatch.setenv('STUDYPILOT_AGENT_WORKER_LIMIT', '8')
    monkeypatch.setenv('STUDYPILOT_AGENT_PER_OWNER_WORKER_LIMIT', '2')
    monkeypatch.setenv('STUDYPILOT_AGENT_IDLE_SECONDS', '0.5')
    monkeypatch.setenv('STUDYPILOT_AGENT_IDLE_SWEEP_INTERVAL_SECONDS', '0.1')
    app = create_app(tmp_path, worker_factory=FakeControlWorker, worker_limit=16,
                     per_owner_worker_limit=4)
    with TestClient(app) as client:
        capacity = client.get('/agent/v1/health').json()['capacity']
        assert capacity['workerLimit'] == 8
        assert capacity['perOwnerWorkerLimit'] == 2
    assert app.state.manager.idle_seconds == .5


def test_waiting_cross_owner_can_reclaim_when_grace_expires(tmp_path):
    import asyncio

    from app.runtime.concurrency import AdmissionController

    manager = SessionManager(tmp_path, worker_limit=1, reclaim_grace_seconds=.06)
    first = manager.create('alice', 'cfg')
    admission = AdmissionController(.5, 1, True)

    async def scenario():
        task = asyncio.create_task(admission.reserve(lambda: manager.create('bob', 'cfg')))
        await asyncio.sleep(0)
        assert admission.waiters == 1
        assert (await task).owner == 'bob'
        assert manager.get(first.session_id).status == 'LOST'

    asyncio.run(scenario())


def test_worker_starting_during_key_revocation_is_discarded(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from tests.api.test_runtime_source import service
    from tests.api.test_official_security import KEY
    from tests.fakes import FakeControlWorker

    started, release = Event(), Event()
    workers = []

    def factory(sid):
        worker = FakeControlWorker(sid)
        workers.append(worker)
        started.set()
        assert release.wait(3)
        return worker

    with service(tmp_path, factory=factory) as client, ThreadPoolExecutor(1) as executor:
        assert client.post('/agent/v1/settings/key', json={'key': KEY}).status_code == 200
        pending = executor.submit(client.post, '/agent/v1/sessions', json={'mode': 'deepseek-official'})
        try:
            assert started.wait(2)
            assert client.delete('/agent/v1/settings/key').status_code == 200
        finally:
            release.set()
        assert pending.result().status_code == 409
        assert not workers[0].is_alive()
        assert not workers[0].calls
        assert not client.app.state.workers
