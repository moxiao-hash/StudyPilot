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

from .errors import CancelBlocked, Conflict, NotFound, SequenceExpired, UpstreamFailed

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
        if queue_limit < 1:
            raise ValueError("queue_limit must be positive")
        self.queue_limit = queue_limit  # per-client delivery batch; durable history has no queue cap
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

    def _reclaim_oldest_ready(
        self, grace_seconds: float = 10.0, now: float | None = None, *, business_owner: str | None = None,
    ) -> str | None:
        """当达到 worker 实例上限时，有界回收最老的一个 READY 会话（关闭释放槽位）。"""
        with self._lock:
            t = now if now is not None else time.time()
            import datetime
            candidates = []
            if not self.state_dir.is_dir():
                return None
            for child in self.state_dir.iterdir():
                st_path = child / "state.json"
                if not st_path.exists():
                    continue
                try:
                    raw = json.loads(st_path.read_text())
                except Exception:
                    continue
                if (raw.get("extra") or {}).get("businessOwner") != business_owner:
                    continue
                if raw.get("status") == "READY":
                    updated_str = raw.get("updatedAt", raw.get("createdAt"))
                    try:
                        updated = datetime.datetime.fromisoformat(updated_str.replace("Z", "+00:00")).timestamp()
                    except Exception:
                        continue
                    if t - updated >= grace_seconds:
                        candidates.append((updated, raw["sessionId"], st_path, raw))
            if not candidates:
                return None
            candidates.sort(key=lambda x: x[0])
            _, sid, st_path, raw = candidates[0]
            with self._lock:
                raw["status"] = "CLOSED"
                raw["updatedAt"] = _now_iso()
                raw["extra"] = {**(raw.get("extra") or {}), "evicted": "worker limit reclaim"}
                tmp = st_path.with_suffix(".json.tmp")
                tmp.write_text(json.dumps(raw, ensure_ascii=False, indent=1))
                os.replace(tmp, st_path)
            return sid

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
        self._atomic_write(self._state_path(rec.session_id),
                           json.dumps(payload, ensure_ascii=False, indent=1))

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

        CLOSED 是持久终态（H01 契约 SESSION_CLOSED 后不可恢复），立即拒绝，不改变状态；
        若会话本来处于活跃态（READY/RUNNING），复用原有槽位与 worker_pid；
        仅当会话此前不处于活跃态（LOST/需要重新准入）时才申请额外槽位与有界准入。
        """
        with self._lock:
            rec = self._require(sid)
            if rec.owner != owner:
                raise NotFound(f"unknown session {sid}")
            if rec.status == "CLOSED":
                raise Conflict(f"session {sid} ended with a durable SESSION_CLOSED; resume is forbidden after the terminal state")
            is_already_active = rec.status in ("READY", "RUNNING", "CANCELLING")
            if not is_already_active:
                active = self._count_active_workers()
                if active + 1 > self.worker_limit:
                    reclaimed = self._reclaim_oldest_ready(grace_seconds=10, business_owner=rec.extra.get("businessOwner"))
                    if not reclaimed:
                        raise Conflict(f"worker instance limit reached: {active}/{self.worker_limit}")
                rec.worker_pid = None
            rec.status = "READY"
            rec.stopped = False
            rec.updated_at = _now_iso()
            self._write_state(rec)
        return rec

    # ------------------------------------------------------------------ prompt
    def prompt(self, sid: str, message_id: str, content: str) -> None:
        with self._lock:
            rec = self._require(sid)
            if rec.status == "LOST":
                raise UpstreamFailed(f"session {sid} worker is not running; call resume to restart it")
            if rec.status in ("CANCELLING", "CLOSED"):
                raise CancelBlocked(f"session {sid} cannot accept prompt while {rec.status}")

            rec.status = "RUNNING"
            rec.stopped = False
            rec.updated_at = _now_iso()
            self._write_state(rec)

    # ---------------------------------------------------------------- stop
    def stop(self, sid: str, reason: str = "user") -> None:
        with self._lock:
            rec = self._require(sid)
            rec.stopped = True
            if rec.status == "RUNNING":
                rec.status = "CANCELLING"  # 在飞结果如实保留：不伪称回滚，不伪称已完成
            rec.extra["stopReason"] = reason
            rec.updated_at = _now_iso()
            self._write_state(rec)

    def mark_running(self, sid: str, turn_id: str | None = None) -> None:
        with self._lock:
            rec = self._require(sid)
            # The worker can emit completion or receive Stop before its prompt RPC ACK.
            # Neither a terminal event nor a newer Stop may be undone by that late ACK.
            if rec.stopped or rec.status in ("CANCELLING", "CLOSED", "LOST"):
                return
            if turn_id and any(row["type"] == "TURN_FINISHED"
                               and row.get("turnId") == turn_id
                               for row in self._event_rows(sid)):
                return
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
        with self._lock:
            rec = self._require(sid)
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
        call_id: str | None = None,
        publish: Callable[[dict], None] | None = None,
    ) -> dict | None:
        """事件投影：先 atomic 落盘（同 eventId 去重）再发布。returns 事件或 None（重复）"""
        with self._lock:
            rec = self._require(sid)
            events_file = self._sess_dir(sid) / "events.jsonl"
            committed = list(self._event_rows(sid))
            if any(e["eventId"] == event_id for e in committed):
                return None
            # The durable log may be one write ahead of state.json after a crash.
            prev_seq = committed[-1]["sequence"] if committed else 0
            event = {
                "protocolVersion": "1.0-draft",
                "kind": "event",
                "eventId": event_id,
                "sequence": prev_seq + 1,
                "sessionId": sid,
                "type": type_,
                "occurredAt": _now_iso(),
                **({"turnId": turn_id} if turn_id else {}),
                **({"callId": call_id} if call_id else {}),
            }
            if payload:
                event["payload"] = payload
            # Replace and fsync before publishing; discard only an uncommitted torn tail.
            history = "".join(json.dumps(row, ensure_ascii=False) + "\n"
                              for row in [*committed, event])
            self._atomic_write(events_file, history)
            rec.last_sequence = prev_seq + 1
            if type_ == "INTERACTION_REQUIRED":
                rec.extra["pendingInteraction"] = payload
            elif type_ == "TURN_FINISHED" or (type_ == "PROGRESS" and (payload or {}).get("stage") == "interaction"):
                rec.extra["pendingInteraction"] = None
            rec.updated_at = _now_iso()
            self._write_state(rec)
        if publish:
            publish(event)
        return event

    @staticmethod
    def _atomic_write(path: Path, content: str) -> None:
        tmp = path.with_suffix(path.suffix + ".tmp")
        with tmp.open("w", encoding="utf-8") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
        directory = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)

    def _event_rows(self, sid: str):
        """Yield committed projection rows; only a non-terminated invalid tail is recoverable.

        Never skip a malformed committed row or replay a model/tool action here.
        Native Harness remains responsible for recovering its own execution history.
        """
        path = self._sess_dir(sid) / "events.jsonl"
        if not path.exists():
            return
        previous = 0
        with path.open("rb") as stream:
            for raw in stream:
                if not raw.strip():
                    continue
                try:
                    row = json.loads(raw)
                except (ValueError, UnicodeDecodeError) as exc:
                    if not raw.endswith(b"\n"):
                        break
                    raise UpstreamFailed("corrupt committed event log") from exc
                if (not isinstance(row, dict) or row.get("sessionId") != sid
                        or not isinstance(row.get("eventId"), str)
                        or type(row.get("sequence")) is not int
                        or row["sequence"] != previous + 1):
                    raise UpstreamFailed("invalid committed event identity or sequence")
                previous = row["sequence"]
                yield row

    # ------------------------------------------------------------ subscribe
    def read_events(self, sid: str, subscribe_from: int, wait_for_future: bool = False,
                    limit: int | None = None) -> list[dict]:
        """Replay durable history, optionally in bounded delivery batches per client."""
        if subscribe_from < 0:
            raise SequenceExpired(f"invalid subscribeFrom {subscribe_from}")
        if limit is not None and limit < 1:
            raise ValueError("event batch limit must be positive")
        with self._lock:
            self._require(sid)
            kept = []
            last = 0
            for row in self._event_rows(sid):
                last = row["sequence"]
                if last >= max(subscribe_from, 1) and (limit is None or len(kept) < limit):
                    kept.append(row)
            if subscribe_from > last + 1:
                raise SequenceExpired(f"cursor {subscribe_from} beyond durable log last={last}")
            return kept

    # ------------------------------------------------------------------ snapshot
    def record_user_message(
        self,
        sid: str,
        *,
        message_id: str,
        content: str,
        turn_id: str | None = None,
        kind: str = "prompt",
        client_context: dict | None = None,
        after_sequence: int | None = None,
    ) -> None:
        with self._lock:
            rec = self._require(sid)
            if client_context is not None:
                rec.extra["clientContext"] = client_context
            if not rec.extra.get("title") and content.strip():
                rec.extra["title"] = content.strip()[:40]
            msgs: list[dict] = list(rec.extra.get("userMessages") or [])
            if not any(m.get("messageId") == message_id for m in msgs):
                msgs.append({
                    "messageId": message_id,
                    "content": content,
                    "turnId": turn_id,
                    "kind": kind,
                    "afterSequence": rec.last_sequence if after_sequence is None else after_sequence,
                    "clientContext": client_context if client_context is not None else rec.extra.get("clientContext"),
                    "at": _now_iso(),
                })
                rec.extra["userMessages"] = msgs
            rec.updated_at = _now_iso()
            self._write_state(rec)

    def list_sessions(
        self,
        *,
        owner: str | None = None,
        business_owner: str | None = None,
    ) -> list[dict]:
        items: list[dict] = []
        if not self.state_dir.is_dir():
            return items
        with _shared_lock(self._lock):
            for child in self.state_dir.iterdir():
                st_path = child / "state.json"
                if not st_path.exists():
                    continue
                try:
                    raw = json.loads(st_path.read_text())
                except Exception:
                    continue
                extra = raw.get("extra") or {}
                rec_biz_owner = extra.get("businessOwner")
                if business_owner is not None:
                    if rec_biz_owner != business_owner:
                        continue
                else:
                    if rec_biz_owner is not None:
                        continue
                    if owner is not None and raw.get("owner") != owner:
                        continue
                items.append({
                    "sessionId": raw["sessionId"],
                    "status": raw["status"],
                    "configVersion": raw["configVersion"],
                    "createdAt": raw["createdAt"],
                    "updatedAt": raw["updatedAt"],
                    "lastSequence": raw.get("lastSequence", 0),
                    "activeTurnId": raw.get("activeTurnId"),
                    "stopped": raw.get("stopped", False),
                    "title": extra.get("title") or "新对话",
                    "clientContext": extra.get("clientContext"),
                    "pendingInteraction": extra.get("pendingInteraction"),
                    "businessSource": extra.get("businessSource", "synthetic-fixture"),
                })
        items.sort(key=lambda x: str(x.get("updatedAt") or ""), reverse=True)
        return items

    def snapshot(self, sid: str) -> dict:
        """客户端 REST 快照重建（过期 XOR 恢复场景 + 冷启动）。"""
        with self._lock:
            rec = self._require(sid)
            rec.last_sequence = max((row["sequence"] for row in self._event_rows(sid)), default=0)
        return {
            "sessionId": sid,
            "status": rec.status,
            "configVersion": rec.config_version,
            "lastSequence": rec.last_sequence,
            "activeTurnId": rec.active_turn_id,
            "stopped": rec.stopped,
            "workerPid": rec.worker_pid,
            "title": rec.extra.get("title") or "新对话",
            "clientContext": rec.extra.get("clientContext"),
            "pendingInteraction": rec.extra.get("pendingInteraction"),
            "userMessages": list(rec.extra.get("userMessages") or []),
        }

    # ------------------------------------------------------------------ worker
    def mark_worker_started(self, sid: str, pid: int, worker_meta: dict | None = None) -> None:
        """真实 worker 进程已启动并被控制插件确认（R-Z1：可观察）。"""
        with self._lock:
            rec = self._require(sid)
            rec.worker_pid = pid
            if worker_meta:
                rec.extra["worker"] = worker_meta
            rec.updated_at = _now_iso()
            self._write_state(rec)

    def sync_worker_state(self, sid: str, worker_alive: bool) -> SessionRecord:
        """把 worker 存活事实同步进状态：进程死亡 → LOST（不伪称仍在运行）。"""
        with self._lock:
            rec = self._require(sid)
            if not worker_alive and rec.worker_pid is not None and rec.status in ("READY", "RUNNING", "CANCELLING"):
                rec.status = "LOST"
                rec.extra["lostDetail"] = "worker process exited unexpectedly"
                rec.updated_at = _now_iso()
                self._write_state(rec)
        return rec

    # ------------------------------------------------------------------ close
    def close(self, sid: str) -> None:
        with self._lock:
            rec = self._require(sid)
            rec.status = "CLOSED"
            rec.updated_at = _now_iso()
            self._write_state(rec)

    # -------------------------------------------------------------- idle sweep
    def sweep_idle(self, now: float | None = None) -> list[str]:
        """空闲回收：READY 且超时的 session 标记 LOST，释放 worker 后可恢复；
        RUNNING/CANCELLING 但 worker 进程已死的 session 标记 LOST。"""
        import datetime

        with self._lock:
            t = now if now is not None else time.time()
            lost: list[str] = []
            if not self.state_dir.is_dir():
                return lost
            for child in self.state_dir.iterdir():
                st_path = child / "state.json"
                if not st_path.exists():
                    continue
                raw = json.loads(st_path.read_text())
                status = raw.get("status")
                if status in ("CLOSED", "LOST"):
                    continue
                pid = raw.get("workerPid")
                if status in ("RUNNING", "CANCELLING") and isinstance(pid, int) and pid > 0:
                    try:
                        os.kill(pid, 0)
                    except OSError:
                        raw["status"] = "LOST"
                        raw["extra"] = {**(raw.get("extra") or {}), "lostDetail": "sweep: worker pid not alive"}
                        raw["updatedAt"] = _now_iso()
                        tmp = st_path.with_suffix(".json.tmp")
                        tmp.write_text(json.dumps(raw, ensure_ascii=False, indent=1))
                        os.replace(tmp, st_path)
                        lost.append(raw["sessionId"])
                        continue
                if status == "READY":
                    born = datetime.datetime.fromisoformat(raw.get("updatedAt", raw["createdAt"]).replace("Z", "+00:00")).timestamp()
                    if t - born > self.idle_seconds:
                        raw["status"] = "LOST"
                        raw["workerPid"] = None
                        raw["extra"] = {**(raw.get("extra") or {}), "lostDetail": "sweep: idle timeout"}
                        raw["updatedAt"] = _now_iso()
                        tmp = st_path.with_suffix(".json.tmp")
                        tmp.write_text(json.dumps(raw, ensure_ascii=False, indent=1))
                        os.replace(tmp, st_path)
                        lost.append(raw["sessionId"])
            return lost



class _shared_lock:
    """Typed helper：进入 read 场景时也要持锁（Session RLock 支持重入，跨线程安全）。"""

    def __init__(self, lock: threading.RLock) -> None:
        self.lock = lock

    def __enter__(self):
        self.lock.acquire()
        return self

    def __exit__(self, *exc) -> None:
        self.lock.release()
