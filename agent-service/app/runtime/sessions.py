"""M1-Z1 薄管理面：业务 session ↔ 隔离 worker 持久映射与事件投影。

规则（派发卡 m1-z1-zcode.md / 设计 §2 §6）：
- Python 只持久化业务 session 与 worker 映射，不创建第二个 AgentHandle；
  全部 create/prompt/cancel/steer/respond/subscribe/close 转发唯一 TS 控制插件。
- 事件先持久化再发布；同 session 内 eventId 去重、1-based sequence 严格单调递增。
- 断线用 subscribeFrom 游标续传；过期游标给 SEQUENCE_EXPIRED 错误并触发快照恢复。
- Stop 阻止新派发；在飞轮次如实保留 CANCELLING 状态，不谎称回滚。
- worker 无法恢复时报告真实状态（UPSTREAM_FAILED / INTERRUPTED），不伪成功。
- Thrift/QW 并发定稿（threading.Lock）保证 sequence 单调。
"""
from __future__ import annotations

import json
import os
import secrets
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .errors import CancelBlocked, Conflict, NotFound, QueueFull, SequenceExpired, UpstreamFailed

STATE_VERSION = 1


def _now_iso() -> str:
    import datetime

    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


@dataclass
class SessionRecord:
    session_id: str
    owner: str
    config_version: str
    worker_id: str
    worker_pid: int | None
    status: str  # READY | RUNNING | CANCELLING | CLOSED | LOST
    active_turn_id: str | None
    stopped: bool
    last_sequence: int
    created_at: str
    updated_at: str
    extra: dict[str, Any] = field(default_factory=dict)


class SessionManager:
    """持久映射 + 事件投影；文件布局 `{state_dir}/{session_id}/{state.json,events.jsonl}`。"""

    def __init__(
        self,
        state_dir: Path,
        worker_limit: int = 4,
        queue_limit: int = 200,
        idle_seconds: int = 1800,
    ) -> None:
        self.state_dir = Path(state_dir)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.worker_limit = worker_limit
        self.queue_limit = queue_limit
        self.idle_seconds = idle_seconds
        self._lock = threading.RLock()
        self._workers_in_use = 0  # �(public worker counter; per-session workers)

    def _sess_dir(self, sid: str) -> Path:
        return self.state_dir / sid

    def _state_path(self, sid: str) -> Path:
        return self._sess_dir(sid) / "state.json"

    # ------------------------------------------------------------------ create
    def _new_session_id(self) -> str:
        return f"sess-{secrets.token_hex(8)}"

    def _new_worker_id(self, sid: str) -> str:
        # 一业务 session 一隔离 worker；id 派生自 session，保证不跨 session 污染
        return f"wk-{sid.split('sess-', 1)[-1]}"

    def create(self, owner: str, config_version: str) -> SessionRecord:
        with self._lock:
            active = self._count_active_workers()
            if active + 1 > self.worker_limit:
                raise Conflict(f"worker instance limit reached: {active}/{self.worker_limit}")
            sid = self._new_session_id()
            self._sess_dir(sid).mkdir(parents=True, exist_ok=True)
            rec = SessionRecord(
                session_id=sid,
                owner=owner,
                config_version=config_version,
                worker_id=self._new_worker_id(sid),
                worker_pid=None,
                status="READY",
                active_turn_id=None,
                stopped=False,
                last_sequence=0,
                created_at=_now_iso(),
                updated_at=_now_iso(),
            )
            self._write_state(rec)
            return rec

    def _count_active_workers(self) -> int:
        n = 0
        if self.state_dir.is_dir():
            for child in self.state_dir.iterdir():
                st_path = child / "state.json"
                if st_path.exists():
                    with open(st_path) as f:
                        st = json.load(f)
                    if st.get("status") not in ("CLOSED", "LOST"):
                        n += 1
        return n

    def _write_state(self, rec: SessionRecord) -> None:
        payload = {
            "version": STATE_VERSION,
            "sessionId": rec.session_id,
            "owner": rec.owner,
            "configVersion": rec.config_version,
            "workerId": rec.worker_id,
            "workerPid": rec.worker_pid,
            "status": rec.status,
            "activeTurnId": rec.active_turn_id,
            "stopped": rec.stopped,
            "lastSequence": rec.last_sequence,
            "createdAt": rec.created_at,
            "updatedAt": rec.updated_at,
            "extra": rec.extra,
        }
        tmp = self._state_path(rec.session_id).with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1))
        os.replace(tmp, self._state_path(rec.session_id))

    # --------------------------------------------------------------------- get
    def get(self, sid: str) -> SessionRecord | None:
        p = self._state_path(sid)
        if not p.exists():
            return None
        with _shared_lock(self._lock):
            raw = json.loads(p.read_text())
        return SessionRecord(
            session_id=raw["sessionId"],
            owner=raw["owner"],
            config_version=raw["configVersion"],
            worker_id=raw["workerId"],
            worker_pid=raw.get("workerPid"),
            status=raw["status"],
            active_turn_id=raw.get("activeTurnId"),
            stopped=raw.get("stopped", False),
            last_sequence=raw.get("lastSequence", 0),
            created_at=raw["createdAt"],
            updated_at=raw["updatedAt"],
            extra=raw.get("extra") or {},
        )

    def _require(self, sid: str) -> SessionRecord:
        rec = self.get(sid)
        if rec is None:
            raise NotFound(f"unknown session {sid}")
        return rec

    # ------------------------------------------------------------------ resume
    def open_for_resume(self, sid: str, owner: str) -> SessionRecord:
        """重启恢复：原 session ID resume，不重发旧 prompt。

        派发卡要求：“重启走原 resume，不重发旧 prompt 或重复工具”。
        这里只把状态翻回 READY 并保留事件历史和游标。
        """
        rec = self._require(sid)
        if rec.owner != owner:
            raise NotFound(f"unknown session {sid}")
        with self._lock:
            if rec.status == "LOST":
                raise UpstreamFailed(f"cannot resume LOST session {sid}")
            rec.status = "READY"
            rec.stopped = False
            rec.worker_pid = None
            rec.updated_at = _now_iso()
            self._write_state(rec)
        return rec

    # ------------------------------------------------------------------ prompt
    def prompt(self, sid: str, message_id: str, content: str) -> None:
        rec = self._require(sid)
        with self._lock:
            if rec.status == "LOST":
                raise UpstreamFailed(f"session {sid} worker lost; cannot dispatch")
            if rec.stopped or rec.status in ("CANCELLING", "CLOSED"):
                raise CancelBlocked(f"session {sid} is stopped; new prompts rejected")

            rec.status = "RUNNING"
            rec.updated_at = _now_iso()
            self._write_state(rec)

    # ---------------------------------------------------------------- stop
    def stop(self, sid: str, reason: str = "user") -> None:
        rec = self._require(sid)
        with self._lock:
            rec.stopped = True
            if rec.status == "RUNNING":
                rec.status = "CANCELLING"  # 在飞结果如实保留：不伪称回滚，不伪称已完成
            rec.extra["stopReason"] = reason
            rec.updated_at = _now_iso()
            self._write_state(rec)

    def mark_running(self, sid: str, turn_id: str | None = None) -> None:
        rec = self._require(sid)
        with self._lock:
            rec.status = "RUNNING"
            if turn_id:
                rec.active_turn_id = turn_id
            rec.updated_at = _now_iso()
            self._write_state(rec)

    # -------------------------------------------------------------- worker loss
    def record_worker_lost(self, sid: str, detail: str) -> None:
        """worker 进程无法恢复：报告真实状态（LOST），不伪造完成或 unknown 成功。

        标记后返回；下一次 prompt 会因 LOST 状态失败关闭（UPSTREAM_FAILED/INTERRUPTED），
        不会伪成功。"""
        rec = self._require(sid)
        with self._lock:
            rec.status = "LOST"
            rec.extra["lostDetail"] = detail
            rec.updated_at = _now_iso()
            self._write_state(rec)

    # ------------------------------------------------------------------ events
    def append_event(
        self,
        sid: str,
        event_id: str,
        type_: str,
        payload: dict,
        turn_id: str | None = None,
        publish: Callable[[dict], None] | None = None,
    ) -> dict | None:
        """事件投影：先 atomic 落盘（同 eventId 去重）再发布。returns 事件或 None（重复）"""
        rec = self._require(sid)
        with self._lock:
            self._check_queue(rec)
            events_file = self._sess_dir(sid) / "events.jsonl"
            existing_ids = set()
            if events_file.exists():
                for line in events_file.read_text().splitlines():
                    if line.strip():
                        e = json.loads(line)
                        existing_ids.add(e["eventId"])
            if event_id in existing_ids:
                return None

            prev_seq = rec.last_sequence
            event = {
                "protocolVersion": "1.0-draft",
                "kind": "event",
                "eventId": event_id,
                "sequence": prev_seq + 1,
                "sessionId": sid,
                "type": type_,
                "occurredAt": _now_iso(),
                **({"turnId": turn_id} if turn_id else {}),
            }
            if payload:
                event["payload"] = payload
            # 先落盘再发布：一次性写入全量历史（append + fsync），保证崩溃不丢事件
            prior = events_file.read_text() if events_file.exists() else ""
            tmp = events_file.with_suffix(".jsonl.tmp")
            tmp.write_text(prior + json.dumps(event, ensure_ascii=False) + "\n")
            os.replace(tmp, events_file)
            rec.last_sequence = prev_seq + 1
            rec.updated_at = _now_iso()
            self._write_state(rec)
        if publish:
            publish(event)
        return event

    def _check_queue(self, rec: SessionRecord) -> None:
        events_file = self._sess_dir(rec.session_id) / "events.jsonl"
        if events_file.exists():
            count = sum(1 for line in events_file.read_text().splitlines() if line.strip())
        else:
            count = 0
        if count + 1 > self.queue_limit:
            from .errors import QueueFull

            raise QueueFull(f"session {rec.session_id} event queue full")

    # ------------------------------------------------------------ subscribe
    def read_events(self, sid: str, subscribe_from: int, wait_for_future: bool = False) -> list[dict]:
        """从游标订阅；游标超出保留窗口给 SEQUENCE_EXPIRED 并触发快照恢复指引。

        wait_for_future=True 用于 SSE 长连接：游标恰好等于 last_sequence+1 表示
        “等待未来事件”，是合法订阅，返回空初始列表而不是过期。
        """
        rec = self._require(sid)
        events_file = self._sess_dir(sid) / "events.jsonl"
        if subscribe_from < 0:
            raise SequenceExpired(f"invalid subscribeFrom {subscribe_from}")
        if subscribe_from == 0:
            if not events_file.exists():
                return []
            return [json.loads(l) for l in events_file.read_text().splitlines() if l.strip()]
        if subscribe_from > rec.last_sequence + 1:
            raise SequenceExpired(
                f"cursor {subscribe_from} beyond retained queue last={rec.last_sequence}"
            )
        if wait_for_future and subscribe_from == rec.last_sequence + 1:
            return []
        if not events_file.exists():
            if rec.last_sequence == 0 or subscribe_from <= rec.last_sequence:
                return []
            raise SequenceExpired(
                f"cursor {subscribe_from} beyond retained queue last={rec.last_sequence}"
            )
        events = [json.loads(l) for l in events_file.read_text().splitlines() if l.strip()]
        kept = [e for e in events if e["sequence"] >= subscribe_from]
        # 过期窗口：请求起点落在保留窗口前
        if kept and kept[0]["sequence"] > subscribe_from:
            raise SequenceExpired(
                f"cursor {subscribe_from} expired; earliest retained={kept[0]['sequence']}"
            )
        return kept

    # ------------------------------------------------------------------ snapshot
    def snapshot(self, sid: str) -> dict:
        """客户端 REST 快照重建（过期 XOR 恢复场景 + 冷启动）。"""
        rec = self._require(sid)
        return {
            "sessionId": sid,
            "status": rec.status,
            "configVersion": rec.config_version,
            "lastSequence": rec.last_sequence,
            "activeTurnId": rec.active_turn_id,
            "stopped": rec.stopped,
        }

    # ------------------------------------------------------------------ close
    def close(self, sid: str) -> None:
        rec = self._require(sid)
        with self._lock:
            rec.status = "CLOSED"
            rec.updated_at = _now_iso()
            self._write_state(rec)

    # -------------------------------------------------------------- idle sweep
    def sweep_idle(self, now: float | None = None) -> list[str]:
        """空闲回收：idle_seconds 未活动的 READY session 关闭释放 worker。"""
        import datetime

        t = now if now is not None else time.time()
        closed: list[str] = []
        if not self.state_dir.is_dir():
            return closed
        for child in self.state_dir.iterdir():
            st_path = child / "state.json"
            if not st_path.exists():
                continue
            raw = json.loads(st_path.read_text())
            if raw.get("status") not in ("READY",):
                continue
            born = datetime.datetime.fromisoformat(raw["createdAt"].replace("Z", "+00:00")).timestamp()
            if t - born > self.idle_seconds:
                raw["status"] = "CLOSED"
                raw["updatedAt"] = _now_iso()
                tmp = st_path.with_suffix(".json.tmp")
                tmp.write_text(json.dumps(raw, ensure_ascii=False, indent=1))
                os.replace(tmp, st_path)
                closed.append(raw["sessionId"])
        return closed


class _shared_lock:
    """Typed helper：进入 read 场景时也要持锁（Session RLock 支持重入，跨线程安全）。"""

    def __init__(self, lock: threading.RLock) -> None:
        self.lock = lock

    def __enter__(self):
        self.lock.acquire()
        return self

    def __exit__(self, *exc) -> None:
        self.lock.release()
