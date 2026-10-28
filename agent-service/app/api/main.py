"""FastAPI 薄管理面（R-Z1 整改后）：所有操作经真实 worker 通道转发唯一 TS 控制插件。

- Python 不创建第二个 AgentHandle；create/prompt/cancel/steer/respond/close 均转发
  DeepSeek 固定提交 208fd5e 的 `ctx.studyPilotControl`（经 app/integration/worker.py）。
- 只有控制插件真实接收并确认命令时才返回成功；worker 未就绪/死亡/超时一律显式失败。
- 事件由通道驱动：worker 投影事件 → SessionManager 先落盘再发布 → SSE/REST 消费。
"""
from __future__ import annotations

import asyncio
import json
import os
import secrets
import threading
from pathlib import Path
from typing import Any, AsyncIterator, Callable

from decimal import Decimal
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse

from app.integration.worker import ControlWorker, WorkerOpError, build_worker_command
from app.runtime.config import OFFICIAL_BASE_URL, OFFICIAL_MODEL, OFFICIAL_PROVIDER
from app.runtime.errors import (
    CancelBlocked,
    Conflict,
    NotFound,
    QueueFull,
    RuntimeErrorBase,
    SequenceExpired,
    UpstreamFailed,
)
from app.runtime.secret_store import DevEphemeralSecretStore, InvalidKeyError
from app.runtime.sessions import SessionManager
from app.runtime.trial_budget import (
    BudgetExhausted,
    TrialBudgetManager,
    calculate_actual_cost,
)

PROTOCOL_VERSION = "1.0-draft"


def _now_iso() -> str:
    import datetime

    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _envelope(request_id: str, status: str, session: dict | None = None, turn: dict | None = None, error: dict | None = None) -> dict:
    out: dict[str, Any] = {"protocolVersion": PROTOCOL_VERSION, "kind": "response", "requestId": request_id, "status": status}
    if session:
        out["session"] = session
    if turn:
        out["turn"] = turn
    if error:
        out["error"] = error
    return out


def _integration_from_env() -> dict | None:
    """生产启动装配：经环境变量提供 worker 通道参数（缺任一项则显式拒绝假成功）。"""
    runtime_root = os.environ.get("STUDYPILOT_AGENT_RUNTIME_ROOT")
    harness_root = os.environ.get("STUDYPILOT_HARNESS_ROOT")
    plugin_worktree = os.environ.get("STUDYPILOT_PLUGIN_WORKTREE")
    mock_requests = os.environ.get("STUDYPILOT_MOCK_REQUESTS")
    if not all([runtime_root, harness_root, plugin_worktree, mock_requests]):
        return None
    return {
        "runtime_root": runtime_root,
        "harness_root": harness_root,
        "plugin_worktree": plugin_worktree,
        "mock_requests": mock_requests,
    }


def create_app(
    state_dir: Path | None = None,
    integration: dict | None = None,
    worker_factory: Callable[[str], Any] | None = None,
) -> FastAPI:
    """integration: {runtime_root, harness_root, plugin_worktree, mock_requests}。

    worker_factory 仅供测试注入（同 ControlWorker 接口的假件）；生产路径用
    build_worker_command + ControlWorker 启动真实 dsh 进程。
    """
    if integration is None and worker_factory is None:
        integration = _integration_from_env()
    sd = Path(state_dir or os.environ.get("STUDYPILOT_AGENT_STATE_DIR", ".agent-state"))
    manager = SessionManager(state_dir=sd, worker_limit=4, queue_limit=2000, idle_seconds=3600)
    workers: dict[str, ControlWorker] = {}
    workers_lock = threading.Lock()

    # 官方试用：受控临时 SecretStore 与持久 5 元总预算管理器
    budget_file = sd / "trial_budget" / "budget.json"
    budget_manager = TrialBudgetManager(budget_file)
    in_flight_budget_reservations: dict[str, str] = {}

    def _on_key_revoked(owner: str) -> None:
        """Key 撤销时立即清理关联会话的活跃 worker，不留无密钥进程。"""
        with workers_lock:
            for sid, w in list(workers.items()):
                rec = manager.get(sid)
                if rec and rec.owner == owner and rec.extra.get("mode") == "deepseek-official":
                    workers.pop(sid, None)
                    try:
                        w.kill()
                    except Exception:
                        pass
                    manager.sync_worker_state(sid, worker_alive=False)

    secret_store = DevEphemeralSecretStore(on_revoked=_on_key_revoked)

    app = FastAPI(title="StudyPilot Agent Service (M1 offline & official)", version="0.3.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.manager = manager
    app.state.workers = workers
    app.state.secret_store = secret_store
    app.state.budget_manager = budget_manager

    def _new_rid() -> str:
        return f"req-{secrets.token_hex(8)}"

    def _err_response(request_id: str, exc: RuntimeErrorBase) -> JSONResponse:
        status_code_by_name = {
            "Conflict": 409,
            "CancelBlocked": 409,
            "QueueFull": 409,
            "SequenceExpired": 410,
            "NotFound": 404,
            "UpstreamFailed": 502,
            "BudgetExhausted": 409,
        }
        code = status_code_by_name.get(type(exc).__name__, 500)
        # RuntimeErrorBase.__str__ 已带 "CODE: " 前缀；信封单独携带 code，避免重复
        message = str(exc)
        prefix = f"{exc.code}: "
        if message.startswith(prefix):
            message = message[len(prefix):]
        return JSONResponse(_envelope(request_id, "REJECTED", error={"code": exc.code, "message": message}), status_code=code)

    def _worker_op_error(exc: WorkerOpError) -> RuntimeErrorBase:
        """把控制插件错误码映射为管理面语义（409/404/502），不吞码。"""
        if exc.op_code == "CONFLICT":
            return Conflict(str(exc))
        if exc.op_code == "NOT_FOUND":
            return NotFound(str(exc))
        return exc

    def _on_worker_event(session_id: str, event: dict) -> None:
        """worker 投影事件 → 先落盘（去重/单调）再发布。"""
        etype = str(event.get("type"))
        payload = event.get("payload") or {}
        manager.append_event(
            session_id,
            event_id=str(event.get("eventId")),
            type_=etype,
            payload=payload,
            turn_id=event.get("turnId"),
            call_id=event.get("callId"),
            publish=None,
        )
        if etype == "USAGE_REPORTED":
            res_id = in_flight_budget_reservations.pop(session_id, None)
            if res_id:
                inp = int(payload.get("inputTokens", 0))
                out = int(payload.get("outputTokens", 0))
                cache_read = int(payload.get("cacheReadTokens", 0))
                cost = calculate_actual_cost(input_tokens=inp, output_tokens=out, cache_read_tokens=cache_read)
                budget_manager.settle(res_id, cost)
        elif etype == "TURN_FINISHED":
            res_id = in_flight_budget_reservations.pop(session_id, None)
            if res_id:
                # 异常取消或无 usage 报告时：保守保留预留作为支出（fail-closed，绝不清零）
                budget_manager.settle_unknown_or_failed(res_id)
            rec = manager.get(session_id)
            if rec and rec.status in ("RUNNING", "CANCELLING"):
                with manager._lock:
                    rec.status = "READY"
                    rec.stopped = False
                    rec.active_turn_id = None
                    rec.updated_at = _now_iso()
                    manager._write_state(rec)

    def _reap_closed_or_dead_workers() -> list[str]:
        """清理已终结或已死亡的 worker 进程，释放 slot。"""
        reaped: list[str] = []
        with workers_lock:
            for sid, worker in list(workers.items()):
                rec = manager.get(sid)
                if rec is None or rec.status in ("CLOSED", "LOST") or not worker.is_alive():
                    workers.pop(sid, None)
                    if worker.is_alive():
                        if rec and rec.status == "CLOSED":
                            try:
                                # 向原控制插件派发真实 close，落盘 SESSION_CLOSED 终态
                                worker.call("close", {"sessionId": sid}, timeout_seconds=2.0)
                            except Exception:
                                pass
                        try:
                            worker.kill()
                        except Exception:
                            pass
                    manager.sync_worker_state(sid, worker_alive=False)
                    reaped.append(sid)
        return reaped

    def _start_real_worker(rec) -> ControlWorker:
        assert integration is not None
        mode = rec.extra.get("mode", "offline-mock")
        owner = rec.owner
        api_key = secret_store.get_key(owner) if mode == "deepseek-official" else None
        base_url = integration.get("base_url") if mode == "deepseek-official" else None
        command, env = build_worker_command(
            session_id=rec.session_id,
            runtime_root=Path(integration["runtime_root"]),
            harness_root=integration["harness_root"],
            plugin_worktree=integration["plugin_worktree"],
            mock_requests=integration["mock_requests"],
            api_key=api_key,
            mode=mode,
            base_url=base_url,
        )
        worker = ControlWorker(
            session_id=rec.session_id,
            command=command,
            env=env,
            runtime_root=Path(integration["runtime_root"]),
            on_event=_on_worker_event,
        )
        worker.start()
        return worker

    def _start_worker(rec) -> ControlWorker:
        if worker_factory is not None:
            return worker_factory(rec.session_id)
        if integration is None:
            raise UpstreamFailed("agent-service runtime integration is not configured; refusing to fake success")
        return _start_real_worker(rec)

    def _worker_for(sid: str) -> ControlWorker:
        with workers_lock:
            worker = workers.get(sid)
        if worker is None or not worker.is_alive():
            manager.sync_worker_state(sid, worker_alive=False)
            raise UpstreamFailed(f"worker for {sid} is not running; call resume to restart it")

        return worker

    def _assert_loopback_origin(request: Request) -> None:
        origin = request.headers.get("origin")
        if origin:
            host_part = origin.split("://")[-1].split(":")[0]
            if host_part not in ("localhost", "127.0.0.1", "::1", "testserver"):
                raise HTTPException(403, f"Forbidden Origin: {origin}")
        host_header = request.headers.get("host", "").split(":")[0]
        if host_header and host_header not in ("localhost", "127.0.0.1", "::1", "testserver"):
            raise HTTPException(403, f"Forbidden Host: {host_header}")

    @app.get("/agent/v1/settings/key")
    async def get_key_status(request: Request) -> dict:
        _assert_loopback_origin(request)
        owner = request.query_params.get("owner", "default-owner")
        status = secret_store.get_status(owner)
        bstate = budget_manager.get_state()
        return {
            **status,
            "budget": {
                "batchId": bstate.batch_id,
                "totalCny": float(bstate.total_budget_cny),
                "spentCny": float(bstate.spent_cny),
                "reservedCny": float(bstate.reserved_cny),
                "remainingCny": float(bstate.remaining_cny),
                "dispatches": bstate.dispatches,
            },
        }

    @app.post("/agent/v1/settings/key")
    async def set_key(request: Request) -> JSONResponse:
        _assert_loopback_origin(request)
        body = await request.json()
        owner = str(body.get("owner", "default-owner"))
        key = str(body.get("key", ""))
        try:
            secret_store.set_key(owner, key)
        except InvalidKeyError as exc:
            return JSONResponse({"status": "REJECTED", "error": {"code": exc.code, "message": str(exc)}}, status_code=400)
        return JSONResponse({"status": "ACCEPTED", "configured": True})

    @app.post("/agent/v1/settings/key/clear")
    async def clear_key(request: Request) -> JSONResponse:
        _assert_loopback_origin(request)
        body = await request.json() if request.headers.get("content-length", "0") not in ("0", "") else {}
        owner = str(body.get("owner", "default-owner"))
        secret_store.clear_key(owner)
        return JSONResponse({"status": "ACCEPTED", "configured": False})

    @app.get("/agent/v1/health")
    async def health() -> dict:
        return {
            "protocolVersion": PROTOCOL_VERSION,
            "status": "OK",
            "offline": True,
            "integration": bool(integration or worker_factory),
        }

    @app.post("/agent/v1/sessions")
    async def create_session(request: Request) -> JSONResponse:
        body = await request.json()
        rid = str(body.get("requestId") or _new_rid())
        identity = body.get("identity") or {}
        if not identity or identity.get("issuer") != "studypilot-java":
            return JSONResponse(_envelope(rid, "REJECTED", error={"code": "UNAUTHENTICATED", "message": "missing or invalid identity assertion"}), status_code=401)
        owner = str((body.get("requester") or {}).get("owner") or identity.get("subjectRef") or "anonymous")
        mode = str(body.get("mode") or "offline-mock")
        config_version = str(body.get("configVersion") or ("cfg-m1-official-01" if mode == "deepseek-official" else "cfg-m1-offline-01"))

        if mode == "deepseek-official":
            key = secret_store.get_key(owner)
            if not key:
                return JSONResponse(_envelope(
                    rid, "REJECTED",
                    error={"code": "UNAUTHENTICATED", "message": f"missing API key for {owner}; configure key before official trial"}
                ), status_code=401)
            bstate = budget_manager.get_state()
            if bstate.remaining_cny <= Decimal("0.000000"):
                return JSONResponse(_envelope(
                    rid, "REJECTED",
                    error={"code": "BUDGET_EXHAUSTED", "message": f"trial budget of 5 CNY is exhausted (spent: {bstate.spent_cny} CNY)"}
                ), status_code=409)

        _reap_closed_or_dead_workers()
        try:
            rec = manager.create(owner=owner, config_version=config_version)
            rec.extra["mode"] = mode
            manager._write_state(rec)
        except Conflict as exc:
            evicted_sid = manager._reclaim_oldest_ready(grace_seconds=10)
            if evicted_sid:
                _reap_closed_or_dead_workers()
                try:
                    rec = manager.create(owner=owner, config_version=config_version)
                    rec.extra["mode"] = mode
                    manager._write_state(rec)
                except Conflict as exc2:
                    return _err_response(rid, exc2)
            else:
                return _err_response(rid, exc)
        try:
            worker = _start_worker(rec)
            provider = "deepseek-official" if mode == "deepseek-official" else "mock"
            model = "deepseek-flash" if mode == "deepseek-official" else "mock-m1"
            result = worker.call("create", {
                "sessionId": rec.session_id,
                "configVersion": config_version,
                "provider": provider,
                "model": model,
                "maxTokens": 2048,
            })
        except (UpstreamFailed, Conflict) as exc:
            manager.record_worker_lost(rec.session_id, detail=str(exc))
            return _err_response(rid, exc)
        manager.mark_worker_started(rec.session_id, worker.pid or 0, worker.ready_info)
        with workers_lock:
            workers[rec.session_id] = worker
        turn = result.get("turn")
        return JSONResponse(_envelope(
            rid, "ACCEPTED",
            session={"sessionId": rec.session_id, "configVersion": config_version},
            turn=turn,
        ))

    @app.post("/agent/v1/sessions/{sid}/resume")
    async def resume_session(sid: str, request: Request) -> JSONResponse:
        body = await request.json()
        rid = str(body.get("requestId") or _new_rid())
        owner = str((body.get("requester") or {}).get("owner") or (body.get("identity") or {}).get("subjectRef") or "anonymous")
        _reap_closed_or_dead_workers()
        try:
            rec = manager.open_for_resume(sid, owner=owner)
        except (NotFound, UpstreamFailed, Conflict) as exc:
            return _err_response(rid, exc)
        spawned_here = False
        with workers_lock:
            worker = workers.get(sid)
        try:
            if worker is None or not worker.is_alive():
                worker = _start_worker(rec)
                spawned_here = True
                with workers_lock:
                    workers[sid] = worker
            mode = rec.extra.get("mode", "offline-mock")
            provider = "deepseek-official" if mode == "deepseek-official" else "mock"
            model = "deepseek-flash" if mode == "deepseek-official" else "mock-m1"
            result = worker.call("resume", {
                "sessionId": sid,
                "configVersion": rec.config_version,
                "provider": provider,
                "model": model,
                "maxTokens": 2048,
            })
        except WorkerOpError as exc:
            if spawned_here and worker is not None:
                with workers_lock:
                    workers.pop(sid, None)
                try: worker.kill()
                except Exception: pass
            mapped = _worker_op_error(exc)
            if isinstance(mapped, Conflict):
                manager.close(sid)
                return _err_response(rid, mapped)
            if isinstance(mapped, NotFound):
                return _err_response(rid, mapped)
            return _err_response(rid, exc)
        except (UpstreamFailed, Conflict, NotFound) as exc:
            if spawned_here and worker is not None:
                with workers_lock:
                    workers.pop(sid, None)
                try: worker.kill()
                except Exception: pass
            manager.record_worker_lost(sid, detail=str(exc))
            return _err_response(rid, exc)
        manager.mark_worker_started(sid, worker.pid or 0, worker.ready_info)
        return JSONResponse(_envelope(rid, "ACCEPTED", session={"sessionId": sid, "configVersion": rec.config_version}))

    @app.post("/agent/v1/sessions/{sid}/prompt")
    async def prompt(sid: str, request: Request) -> JSONResponse:
        body = await request.json()
        rid = str(body.get("requestId") or _new_rid())
        prompt_payload = body.get("prompt") or {}
        message_id = str(prompt_payload.get("messageId") or "")
        content = str(prompt_payload.get("content") or "")
        if not message_id or not content:
            return JSONResponse(_envelope(rid, "REJECTED", error={"code": "INVALID_REQUEST", "message": "prompt.messageId and prompt.content are required"}), status_code=400)
        rec = manager.get(sid)
        if rec is None:
            return _err_response(rid, NotFound(f"unknown session {sid}"))
        if rec.status == "LOST":
            return _err_response(rid, UpstreamFailed(f"session {sid} worker is not running; call resume to restart it"))
        if rec.stopped or rec.status in ("CANCELLING", "CLOSED"):
            return _err_response(rid, CancelBlocked(f"session {sid} is stopped; new prompts rejected (call resume to continue)"))

        mode = rec.extra.get("mode", "offline-mock")
        if mode == "deepseek-official":
            key = secret_store.get_key(rec.owner)
            if not key:
                return JSONResponse(_envelope(
                    rid, "REJECTED",
                    error={"code": "UNAUTHENTICATED", "message": f"API key for {rec.owner} was revoked; reconfigure key"}
                ), status_code=401)
            try:
                res_id = budget_manager.reserve(Decimal("0.250000"), session_id=sid, model="deepseek-flash")
                in_flight_budget_reservations[sid] = res_id
            except BudgetExhausted as exc:
                return _err_response(rid, exc)

        try:
            worker = _worker_for(sid)
            result = worker.call("prompt", {"sessionId": sid, "messageId": message_id, "content": content})
        except WorkerOpError as exc:
            in_flight_budget_reservations.pop(sid, None)
            mapped = _worker_op_error(exc)
            if isinstance(mapped, WorkerOpError):
                return _err_response(rid, exc)
            return _err_response(rid, mapped)
        except (UpstreamFailed, NotFound) as exc:
            in_flight_budget_reservations.pop(sid, None)
            return _err_response(rid, exc)
        manager.mark_running(sid)
        status = str(result.get("status") or "ACCEPTED")
        turn = result.get("turn")
        if status == "NO_OP":
            return JSONResponse(_envelope(rid, "NO_OP", session={"sessionId": sid}))
        return JSONResponse(_envelope(rid, "ACCEPTED", session={"sessionId": sid}, turn=turn))

    @app.post("/agent/v1/sessions/{sid}/stop")
    async def stop(sid: str, request: Request) -> JSONResponse:
        body = await request.json()
        rid = str(body.get("requestId") or _new_rid())
        rec = manager.get(sid)
        if rec is None:
            return _err_response(rid, NotFound(f"unknown session {sid}"))
        if rec.status == "CLOSED":
            return JSONResponse(_envelope(rid, "NO_OP", session={"sessionId": sid}))
        # 真实 Stop：必须验证 worker 存活并由控制插件确认 cancel；若 worker 已死，拒绝假成功
        try:
            worker = _worker_for(sid)
            worker.call("cancel", {"sessionId": sid})
        except WorkerOpError as exc:
            mapped = _worker_op_error(exc)
            if isinstance(mapped, WorkerOpError):
                return _err_response(rid, exc)
            return _err_response(rid, mapped)
        except (UpstreamFailed, NotFound) as exc:
            return _err_response(rid, exc)
        manager.stop(sid, reason=str(body.get("reason") or "user"))
        snapshot = manager.snapshot(sid)
        return JSONResponse(_envelope(rid, "ACCEPTED", session={"sessionId": sid, "status": snapshot["status"]}))

    @app.post("/agent/v1/sessions/{sid}/close")
    async def close(sid: str, request: Request) -> JSONResponse:
        body = await request.json()
        rid = str(body.get("requestId") or _new_rid())
        rec = manager.get(sid)
        if rec is None:
            return JSONResponse(_envelope(rid, "ACCEPTED"))  # 幂等：未知会话视为已关
        if rec.status == "CLOSED":
            return JSONResponse(_envelope(rid, "NO_OP", session={"sessionId": sid}))
        with workers_lock:
            worker = workers.pop(sid, None)
        if worker is not None and worker.is_alive():
            try:
                result = worker.call("close", {"sessionId": sid})
                if str(result.get("status")) == "NO_OP":
                    manager.close(sid)
                    return JSONResponse(_envelope(rid, "NO_OP", session={"sessionId": sid}))
            except (UpstreamFailed, NotFound) as exc:
                manager.close(sid)
                return _err_response(rid, exc)
            finally:
                threading.Thread(target=worker.shutdown, daemon=True).start()
        manager.close(sid)
        return JSONResponse(_envelope(rid, "ACCEPTED", session={"sessionId": sid}))

    @app.get("/agent/v1/sessions/{sid}/snapshot")
    async def snapshot(sid: str) -> JSONResponse:
        with workers_lock:
            worker = workers.get(sid)
        if worker is not None:
            manager.sync_worker_state(sid, worker.is_alive())
        try:
            snap = manager.snapshot(sid)
        except NotFound as exc:
            raise HTTPException(404, str(exc)) from exc
        return JSONResponse(snap)

    @app.get("/agent/v1/sessions/{sid}/events/range")
    async def events_range(sid: str, frm: int = 1, to: int | None = None) -> JSONResponse:
        """REST 事件区间（证据/快照恢复用）；from=1 表示首条。"""
        try:
            events = manager.read_events(sid, subscribe_from=frm)
        except SequenceExpired as exc:
            return JSONResponse({"error": {"code": "SEQUENCE_EXPIRED", "message": str(exc)}}, status_code=410)
        except NotFound as exc:
            raise HTTPException(404, str(exc)) from exc
        if to is not None:
            events = [e for e in events if e["sequence"] <= to]
        return JSONResponse({"sessionId": sid, "events": events})

    @app.get("/agent/v1/sessions/{sid}/events")
    async def events(sid: str, subscribeFrom: int = 0) -> StreamingResponse:
        try:
            initial = manager.read_events(sid, subscribe_from=subscribeFrom, wait_for_future=True)
        except SequenceExpired as exc:
            resp = JSONResponse({"error": {"code": "SEQUENCE_EXPIRED", "message": str(exc)}}, status_code=410)
            resp.headers["X-Studypilot-Snapshot"] = "required"
            return resp
        except NotFound as exc:
            raise HTTPException(404, str(exc)) from exc

        async def gen() -> AsyncIterator[bytes]:
            yield b": connected\n\n"
            last_seq = initial[-1]["sequence"] if initial else max(subscribeFrom, 1) - 1
            for e in initial:
                yield f"data: {json.dumps(e, ensure_ascii=False)}\n\n".encode()
            for _ in range(1800):  # ~3 分钟 SSE 存活窗口
                await asyncio.sleep(0.1)
                try:
                    tail = manager.read_events(sid, subscribe_from=last_seq + 1)
                except (SequenceExpired, NotFound):
                    tail = []
                for e in tail:
                    last_seq = e["sequence"]
                    yield f"data: {json.dumps(e, ensure_ascii=False)}\n\n".encode()
            yield f'data: {json.dumps({"type": "keepalive"}, ensure_ascii=False)}\n\n'.encode()

        return StreamingResponse(gen(), media_type="text/event-stream")

    @app.on_event("startup")
    async def on_startup() -> None:
        async def sweep() -> None:
            while True:
                await asyncio.sleep(60)
                try:
                    manager.sweep_idle()
                except Exception:
                    pass
        app.state.sweep_task = asyncio.create_task(sweep())

    @app.on_event("shutdown")
    async def on_shutdown() -> None:
        sweep_task = getattr(app.state, "sweep_task", None)
        if sweep_task is not None:
            sweep_task.cancel()
        with workers_lock:
            alive = list(workers.values())
            workers.clear()
        for worker in alive:
            threading.Thread(target=worker.shutdown, daemon=True).start()

    return app
