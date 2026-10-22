"""FastAPI 薄管理面入口：所有控制请求转发唯一 TS 控制插件前，仅做身份解析与持久映射。

- 不创建第二个 AgentHandle。
- 事件流从 events.jsonl 投影供 SSE；断线用 subscribeFrom 续传；过期游标给 410 + snapshot。
- Stop / resume / close 语义按派发卡。
"""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any, AsyncIterator

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse

from app.runtime.errors import (
    CancelBlocked,
    Conflict,
    NotFound,
    QueueFull,
    RuntimeErrorBase,
    SequenceExpired,
    UpstreamFailed,
)
from app.runtime.sessions import SessionManager

PROTOCOL_VERSION = "1.0-draft"


def _envelope(request_id: str, status: str, session: dict | None = None, turn: dict | None = None, error: dict | None = None) -> dict:
    out: dict[str, Any] = {"protocolVersion": PROTOCOL_VERSION, "kind": "response", "requestId": request_id, "status": status}
    if session:
        out["session"] = session
    if turn:
        out["turn"] = turn
    if error:
        out["error"] = error
    return out


def create_app(state_dir: Path | None = None) -> FastAPI:
    sd = Path(state_dir or os.environ.get("STUDYPILOT_AGENT_STATE_DIR", ".agent-state"))
    manager = SessionManager(state_dir=sd, worker_limit=4, queue_limit=200, idle_seconds=3600)

    app = FastAPI(title="StudyPilot Agent Service (M1 offline)", version="0.1.0")
    app.state.manager = manager

    def _err_response(request_id: str, exc: RuntimeErrorBase) -> JSONResponse:
        status_code_by_name = {
            "Conflict": 409,
            "CancelBlocked": 409,
            "QueueFull": 409,
            "SequenceExpired": 410,
            "NotFound": 404,
            "UpstreamFailed": 502,
        }
        code = status_code_by_name.get(type(exc).__name__, 500)
        return JSONResponse(_envelope(request_id, "REJECTED", error={"code": exc.code, "message": str(exc)}), status_code=code)

    @app.get("/agent/v1/health")
    async def health() -> dict:
        return {"protocolVersion": PROTOCOL_VERSION, "status": "OK", "offline": True}

    @app.post("/agent/v1/sessions")
    async def create_session(request: Request) -> JSONResponse:
        body = await request.json()
        rid = str(body.get("requestId") or "req-m1-default000")
        requester = body.get("requester") or {}
        identity = body.get("identity") or {}
        if not identity or identity.get("issuer") != "studypilot-java":
            return JSONResponse(_envelope(rid, "REJECTED", error={"code": "UNAUTHENTICATED", "message": "missing or invalid identity assertion"}), status_code=401)
        owner = str(requester.get("owner") or identity.get("subjectRef") or "anonymous")
        rec = manager.create(owner=owner, config_version=str(body.get("configVersion") or "cfg-m1-offline"))
        return JSONResponse(_envelope(rid, "ACCEPTED", session={"sessionId": rec.session_id, "configVersion": rec.config_version}))

    @app.post("/agent/v1/sessions/{sid}/resume")
    async def resume_session(sid: str, request: Request) -> JSONResponse:
        body = await request.json()
        rid = str(body.get("requestId") or "req-m1-resume000")
        requester = body.get("requester") or {}
        try:
            rec = manager.open_for_resume(sid, owner=str(requester.get("owner") or "anonymous"))
        except (NotFound, UpstreamFailed) as exc:
            return _err_response(rid, exc)
        return JSONResponse(_envelope(rid, "ACCEPTED", session={"sessionId": rec.session_id, "configVersion": rec.config_version}))

    @app.post("/agent/v1/sessions/{sid}/prompt")
    async def prompt(sid: str, request: Request) -> JSONResponse:
        body = await request.json()
        rid = str(body.get("requestId") or "req-m1-prompt000")
        prompt_payload = body.get("prompt") or {}
        try:
            manager.prompt(sid, message_id=str(prompt_payload.get("messageId") or "msg-m1-unknown0"), content=str(prompt_payload.get("content") or ""))
        except (CancelBlocked, NotFound, UpstreamFailed) as exc:
            return _err_response(rid, exc)
        # M1：真实模型循环由唯一 TS 控制插件驱动；此管理面只持久化状态并报告 READY 排队
        return JSONResponse(_envelope(rid, "ACCEPTED", session={"sessionId": sid}))

    @app.post("/agent/v1/sessions/{sid}/stop")
    async def stop(sid: str, request: Request) -> JSONResponse:
        body = await request.json()
        rid = str(body.get("requestId") or "req-m1-stop0000")
        try:
            manager.stop(sid, reason=str(body.get("reason") or "user"))
        except NotFound as exc:
            return _err_response(rid, exc)
        snapshot = manager.snapshot(sid)
        return JSONResponse(_envelope(rid, "ACCEPTED", session={"sessionId": sid, "status": snapshot["status"]}))

    @app.post("/agent/v1/sessions/{sid}/close")
    async def close(sid: str, request: Request) -> JSONResponse:
        body = await request.json()
        rid = str(body.get("requestId") or "req-m1-close0000")
        rec = manager.get(sid)
        if rec is None:
            return JSONResponse(_envelope(rid, "ACCEPTED"))  # 关闭幂等，未知会话算已关
        if rec.status == "CLOSED":
            return JSONResponse(_envelope(rid, "NO_OP", session={"sessionId": sid}))
        manager.close(sid)
        return JSONResponse(_envelope(rid, "ACCEPTED", session={"sessionId": sid}))

    @app.get("/agent/v1/sessions/{sid}/snapshot")
    async def snapshot(sid: str) -> JSONResponse:
        try:
            snap = manager.snapshot(sid)
        except NotFound as exc:
            raise HTTPException(404, str(exc)) from exc
        r = JSONResponse(snap)
        return r

    @app.get("/agent/v1/sessions/{sid}/events")
    async def events(sid: str, subscribeFrom: int = 0) -> StreamingResponse:
        try:
            initial = manager.read_events(sid, subscribe_from=subscribeFrom, wait_for_future=True)
        except SequenceExpired as exc:
            from fastapi import Response as _R

            resp = _R(status_code=410, content=json.dumps({"error": {"code": "SEQUENCE_EXPIRED", "message": str(exc)}}), media_type="application/json")
            resp.headers["X-Studypilot-Snapshot"] = "required"
            return resp
        except NotFound as exc:
            raise HTTPException(404, str(exc)) from exc

        async def gen() -> AsyncIterator[bytes]:
            last_seq = initial[-1]["sequence"] if initial else (subscribeFrom if subscribeFrom > 0 else 0)
            for e in initial:
                yield f"data: {json.dumps(e, ensure_ascii=False)}\n\n".encode()
            # 增量等待：M1 轮询文件直到轮次结束或超时
            for _ in range(600):  # ~60 秒上限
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
        pass

    return app
