"""Persisted history is not a slow-client queue; recover only incomplete tail rows."""
import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from app.runtime.sessions import SessionManager


def manager(tmp_path):
    mgr = SessionManager(tmp_path / 'state', queue_limit=3)
    return mgr, mgr.create('alice', 'cfg-test').session_id


def test_long_history_does_not_block_terminal_events_or_duplicate_delivery(tmp_path):
    mgr, sid = manager(tmp_path)
    for i in range(9):
        mgr.append_event(sid, f'e-{i}', 'PROGRESS', {})
    assert mgr.append_event(sid, 'e-0', 'PROGRESS', {}) is None
    mgr.append_event(sid, 'end', 'TURN_FINISHED', {'endReason': 'COMPLETED'})
    assert len(mgr.read_events(sid, 0)) == 10
    assert len(mgr.read_events(sid, 1, limit=3)) == 3
    assert [e['sequence'] for e in mgr.read_events(sid, 4, limit=3)] == [4, 5, 6]


def test_checkpoint_lag_cannot_reuse_durable_event_sequence(tmp_path):
    mgr, sid = manager(tmp_path)
    mgr.append_event(sid, 'first', 'PROGRESS', {})
    state = mgr._state_path(sid)
    raw = json.loads(state.read_text())
    raw['lastSequence'] = 0  # crash after log replace and before state replace
    state.write_text(json.dumps(raw))
    restored = SessionManager(tmp_path / 'state')
    assert restored.snapshot(sid)['lastSequence'] == 1
    restored.append_event(sid, 'second', 'PROGRESS', {})
    assert [e['sequence'] for e in restored.read_events(sid, 0)] == [1, 2]


def test_incomplete_tail_is_ignored_and_next_append_preserves_committed_rows(tmp_path):
    mgr, sid = manager(tmp_path)
    mgr.append_event(sid, 'first', 'PROGRESS', {})
    log = mgr._sess_dir(sid) / 'events.jsonl'
    with log.open('ab') as stream:
        stream.write(b'{"eventId":"partial","text":"\xe4\xb8')
    restored = SessionManager(tmp_path / 'state')
    assert [e['eventId'] for e in restored.read_events(sid, 0)] == ['first']
    restored.append_event(sid, 'second', 'TURN_FINISHED', {})
    assert [e['eventId'] for e in restored.read_events(sid, 0)] == ['first', 'second']


def test_committed_corruption_is_reported_instead_of_silently_skipped(tmp_path):
    mgr, sid = manager(tmp_path)
    log = mgr._sess_dir(sid) / 'events.jsonl'
    log.write_text('{broken}\n')
    with pytest.raises(Exception, match='corrupt|invalid'):
        mgr.read_events(sid, 0)


def test_concurrent_writers_need_no_external_test_lock(tmp_path):
    mgr, sid = manager(tmp_path)
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda i: mgr.append_event(sid, f'e-{i}', 'PROGRESS', {}), range(30)))
    assert [e['sequence'] for e in mgr.read_events(sid, 0)] == list(range(1, 31))


def test_late_ack_cannot_revive_a_turn_that_already_finished(tmp_path):
    mgr, sid = manager(tmp_path)
    mgr.append_event(sid, 'start', 'TURN_STARTED', {}, turn_id='turn-fast')
    mgr.append_event(sid, 'end', 'TURN_FINISHED', {'endReason': 'COMPLETED'}, turn_id='turn-fast')
    mgr.mark_running(sid, 'turn-fast')
    assert mgr.snapshot(sid)['status'] == 'READY'
    assert mgr.snapshot(sid)['activeTurnId'] is None
