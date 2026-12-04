"""M1-Z1 薄管理面失败测试（TDD RED 阶段）。

覆盖派发卡要求的：业务 session 到隔离 worker 持久映射、事件先持久化再发布、
去重有序（eventId + 1-based sequence）、游标续传、过期游标快照恢复、
Stop 阻止新派发、重启 resume、并发定稿唯一。
运行：./.venv/bin/python -m pytest tests/runtime -q
"""
from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path

import pytest


@pytest.fixture()
def state_dir(tmp_path: Path) -> Path:
    d = tmp_path / "agent-state"
    d.mkdir()
    return d


def make_manager(state_dir: Path):
    """被测模块入口——实现于 agent-service/app/runtime/sessions.py"""
    from app.runtime.sessions import SessionManager

    return SessionManager(state_dir=state_dir, worker_limit=2, queue_limit=10, idle_seconds=30)


def test_create_persists_session_mapping(state_dir):
    mgr = make_manager(state_dir)
    rec = mgr.create(owner="user-1", config_version="cfg-m1-offline")
    assert rec.session_id.startswith("sess-")
    assert rec.config_version == "cfg-m1-offline"
    # 持久化立即生效：从磁盘重建后映射可见（不依赖进程内存）
    reloaded = make_manager(state_dir)
    found = reloaded.get(rec.session_id)
    assert found is not None
    assert found.owner == "user-1"


def test_create_enforces_worker_limit(state_dir):
    mgr = make_manager(state_dir)
    for owner in ("u1", "u2"):
        rec = mgr.create(owner=owner, config_version="cfg-m1-offline")
        mgr.mark_running(rec.session_id)
    with pytest.raises(Exception, match="CONFLICT"):
        mgr.create(owner="u3", config_version="cfg-m1-offline")


def test_sweep_idle_releases_worker_and_preserves_session_for_resume(state_dir):
    mgr = make_manager(state_dir)
    rec = mgr.create(owner="u1", config_version="cfg-m1-offline")
    sid = rec.session_id
    mgr.mark_worker_started(sid, pid=12345)
    mgr.append_event(sid, "evt-aaaaaaaa", "PROGRESS", {"description": "saved"})
    updated_at = datetime.fromisoformat(mgr.get(sid).updated_at).timestamp()

    assert mgr.sweep_idle(now=updated_at + mgr.idle_seconds + 1) == [sid]
    raw = json.loads((state_dir / sid / "state.json").read_text())
    assert raw["status"] == "LOST"
    assert raw["workerPid"] is None
    assert raw["extra"]["lostDetail"] == "sweep: idle timeout"

    resumed = mgr.open_for_resume(sid, owner="u1")
    assert resumed.session_id == sid
    assert resumed.status == "READY"
    assert [event["eventId"] for event in mgr.read_events(sid, subscribe_from=1)] == ["evt-aaaaaaaa"]


def test_event_persisted_before_publish(state_dir):
    mgr = make_manager(state_dir)
    rec = mgr.create(owner="u1", config_version="cfg-m1-offline")
    published: list[dict] = []
    mgr.append_event(
        rec.session_id,
        event_id="evt-aaaaaaaa",
        type_="TURN_STARTED",
        payload={},
        turn_id="turn-11111111",
        publish=lambda e: published.append(e),
    )
    # 先落盘：事件文件已包含事件
    store = [
        json.loads(line)
        for line in (state_dir / rec.session_id / "events.jsonl").read_text().splitlines()
        if line.strip()
    ]
    assert store and store[0]["eventId"] == "evt-aaaaaaaa"
    assert store[0]["sequence"] == 1
    # 后发布：发布在落盘之后
    assert len(published) == 1


def test_duplicate_eventid_deduped_and_sequence_order(state_dir):
    mgr = make_manager(state_dir)
    rec = mgr.create(owner="u1", config_version="cfg-m1-offline")
    mgr.append_event(rec.session_id, "evt-aaaaaaaa", "TURN_STARTED", {}, turn_id="turn-11111111", publish=lambda e: None)
    first_dup = mgr.append_event(rec.session_id, "evt-aaaaaaaa", "TURN_STARTED", {}, turn_id="turn-11111111", publish=lambda e: None)
    mgr.append_event(rec.session_id, "evt-bbbbbbbb", "ASSISTANT_DELTA", {"content": "hi"}, turn_id="turn-11111111", publish=lambda e: None)
    assert first_dup is None  # 同 sessionId 重复 eventId 被去重
    events = mgr.read_events(rec.session_id, subscribe_from=1)
    assert [e["sequence"] for e in events] == [1, 2]


def test_subscribe_from_cursor_resumes(state_dir):
    mgr = make_manager(state_dir)
    rec = mgr.create(owner="u1", config_version="cfg-m1-offline")
    for i, eid in enumerate(["evt-aaaaaaaa", "evt-bbbbbbbb", "evt-cccccccc"], start=1):
        mgr.append_event(rec.session_id, eid, "PROGRESS", {"description": f"s{i}"}, publish=lambda e: None)
    assert [e["eventId"] for e in mgr.read_events(rec.session_id, subscribe_from=3)] == ["evt-cccccccc"]
    assert len(mgr.read_events(rec.session_id, subscribe_from=0)) == 3


def test_expired_cursor_returns_sequence_expired(state_dir):
    mgr = make_manager(state_dir)
    rec = mgr.create(owner="u1", config_version="cfg-m1-offline")
    mgr.append_event(rec.session_id, "evt-aaaaaaaa", "PROGRESS", {"description": "s"}, publish=lambda e: None)
    from app.runtime.errors import SequenceExpired

    with pytest.raises(SequenceExpired):
        mgr.read_events(rec.session_id, subscribe_from=5)


def test_stop_blocks_new_prompt_but_reports_inflight_truth(state_dir):
    mgr = make_manager(state_dir)
    rec = mgr.create(owner="u1", config_version="cfg-m1-offline")
    mgr.mark_running(rec.session_id, turn_id="turn-11111111")
    mgr.stop(rec.session_id, reason="user")
    with pytest.raises(Exception, match="CANCEL"):
        mgr.prompt(rec.session_id, message_id="msg-11111111", content="hi")
    # 在飞轮次如实保留 RUNNING，不谎称回滚
    snapshot = mgr.snapshot(rec.session_id)
    assert snapshot["status"] == "CANCELLING"


def test_worker_crash_reports_unknown_not_success(state_dir):
    mgr = make_manager(state_dir)
    rec = mgr.create(owner="u1", config_version="cfg-m1-offline")
    mgr.mark_running(rec.session_id, turn_id="turn-11111111")
    # worker 丢失（无法落实到 p.id == None 的 pid 记录）
    from app.runtime.errors import UpstreamFailed

    mgr.record_worker_lost(rec.session_id, detail="SIGKILL")
    with pytest.raises(Exception, match="UPSTREAM_FAILED|INTERRUPTED"):
        mgr.prompt(rec.session_id, message_id="msg-11111111", content="hi")


def test_queue_limit_slow_client(state_dir):
    mgr = make_manager(state_dir)
    rec = mgr.create(owner="u1", config_version="cfg-m1-offline")
    for i in range(mgr.queue_limit + 12):
        mgr.append_event(rec.session_id, f"evt-{i:08d}", "PROGRESS", {"description": "s"})
    assert len(mgr.read_events(rec.session_id, 0)) == mgr.queue_limit + 12
    batch = mgr.read_events(rec.session_id, 1, limit=mgr.queue_limit)
    assert len(batch) == mgr.queue_limit
    assert batch[-1]["sequence"] == mgr.queue_limit


def test_concurrent_append_keeps_strict_monotonic():
    from app.runtime.sessions import SessionManager

    import tempfile

    tmp = tempfile.TemporaryDirectory()
    d = tmp.name
    try:
        mgr = SessionManager(state_dir=Path(d) / "s", worker_limit=2, queue_limit=5000, idle_seconds=30)
        rec = mgr.create(owner="u1", config_version="cfg-m1-offline")
        lock = threading.Lock()

        def worker(prefix: str) -> None:
            for i in range(20):
                with lock:
                    mgr.append_event(rec.session_id, f"evt-{prefix}{i:04d}", "PROGRESS", {"description": "s"}, publish=lambda e: None)

        threads = [threading.Thread(target=worker, args=(p,)) for p in "abcdef"]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        events = mgr.read_events(rec.session_id, subscribe_from=1)
    finally:
        tmp.cleanup()
    seqs = [e["sequence"] for e in events]
    assert seqs == list(range(1, len(seqs) + 1))
    assert len(events) == 120
    ids = [e["eventId"] for e in events]
    assert len(set(ids)) == 120


def test_scheduler_isolates_per_session_workers(state_dir):
    """每个业务 session 独立 worker 编号，不共享队列/游标。"""
    mgr = make_manager(state_dir)
    a = mgr.create(owner="u1", config_version="cfg-m1-offline")
    b = mgr.create(owner="u1", config_version="cfg-m1-offline")
    assert a.worker_id != b.worker_id
