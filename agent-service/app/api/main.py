"""FastAPI 薄管理面（R-Z1 整改后）：所有操作经真实 worker 通道转发唯一 TS 控制插件。

- Python 不创建第二个 AgentHandle；create/prompt/cancel/steer/respond/close 均转发
  DeepSeek 固定提交 208fd5e 的 `ctx.studyPilotControl`（经 app/integration/worker.py）。
- 只有控制插件真实接收并确认命令时才返回成功；worker 未就绪/死亡/超时一律显式失败。
- 事件由通道驱动：worker 投影事件 → SessionManager 先落盘再发布 → SSE/REST 消费。
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import mimetypes
import os
import re
import secrets
import subprocess
import tempfile
import threading
import urllib.parse
from collections import Counter
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Any, AsyncIterator, Callable

from decimal import Decimal
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse

from app.integration.worker import ControlWorker, WorkerOpError, build_worker_command
from app.runtime.circuit_breaker import CircuitBreaker, CircuitBreakerRegistry
from app.runtime.concurrency import AdmissionController, LimitedEventStream, SSECapacity
from app.runtime.config import OfficialTrialAccess, is_loopback_host
from app.runtime.local_pairing import (
    LocalPairingManager,
    PairingConflict,
    PairingExpired,
    PairingForbidden,
    PairingInvalidRequest,
    PairingNotFound,
    PairingRateLimited,
    PairingRejected,
)
from app.runtime.errors import (
    CancelBlocked,
    CapacityExhausted,
    CircuitOpen,
    Conflict,
    NotFound,
    QueueFull,
    RuntimeErrorBase,
    SequenceExpired,
    UpstreamFailed,
    WorkerCapacityConflict,
)
from app.runtime.secret_store import DevEphemeralSecretStore, InvalidKeyError
from app.runtime.sessions import SessionManager
from app.runtime.trial_budget import TrialBudgetManager
from app.integration.business_client import (
    JavaBusinessClient,
    BusinessClientError,
    BusinessAuthError,
    BusinessAccessError,
)
from app.integration.task_actions import ACTION_ID, FixtureTaskActions
from app.runtime.business_binding import BusinessBindingManager, BusinessBindingOwnerMismatch
from app.runtime.provider_profiles import ProviderProfileStore

logger = logging.getLogger(__name__)

PROTOCOL_VERSION = "1.0-draft"


_ALLOWED_CLIENT_CONTEXT_KEYS = frozenset({
    "route",
    "routeKey",
    "entityType",
    "entityId",
    "selectedEntityId",
})
_FORBIDDEN_CLIENT_CONTEXT_KEYS = frozenset({
    "ownerId",
    "owner",
    "userId",
    "subjectId",
    "requester",
    "identity",
    "token",
    "accessToken",
    "refreshToken",
    "authorization",
    "apiKey",
    "api_key",
    "secret",
    "password",
    "url",
    "effect",
})


def _check_no_forbidden_ctx_keys(val: Any) -> str | None:
    if isinstance(val, list):
        for item in val:
            found = _check_no_forbidden_ctx_keys(item)
            if found:
                return found
        return None
    if not isinstance(val, dict):
        return None
    for k, v in val.items():
        if k in _FORBIDDEN_CLIENT_CONTEXT_KEYS:
            return k
        nested = _check_no_forbidden_ctx_keys(v)
        if nested:
            return nested
    return None


def _sanitize_client_context(raw: Any) -> dict[str, str] | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError("clientContext must be a JSON object")
    forbidden = _check_no_forbidden_ctx_keys(raw)
    if forbidden:
        raise ValueError(f"clientContext must not carry identity, credential, or control field '{forbidden}'")
    out: dict[str, str] = {}
    for k, v in raw.items():
        if k not in _ALLOWED_CLIENT_CONTEXT_KEYS:
            raise ValueError(f"clientContext contains undeclared key '{k}'")
        if v is None:
            continue
        if not isinstance(v, str):
            raise ValueError(f"clientContext.{k} must be a string")
        trimmed = v.strip()
        if not trimmed:
            continue
        if len(trimmed) > 128:
            raise ValueError(f"clientContext.{k} exceeds 128 characters")
        out[k] = trimmed
    return out or None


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
    *,
    official_trial: dict | None = None,
    official_test_client_hosts: tuple[str, ...] = (),
    trial_budget_manager: TrialBudgetManager | None = None,
    official_only: bool = False,
    pairing_enabled: bool = False,
    local_direct_enabled: bool = False,
    business_client: JavaBusinessClient | None = None,
    business_binding_manager: BusinessBindingManager | None = None,
    task_action_fixture: bool = False,
    official_task_preview: bool = False,
    internal_service_token: str | None = None,
    require_business_auth: bool = False,
    worker_limit: int = 4,
    per_owner_worker_limit: int | None = None,
    idle_seconds: float = 3600,
    reclaim_grace_seconds: float = 10.0,
    idle_sweep_interval_seconds: float = 30.0,
    admission_wait_seconds: float = 0.0,
    max_waiters: int = 8,
    backpressure_429: bool = False,
    max_sse_connections: int = 64,
    max_sse_per_session: int = 4,
) -> FastAPI:
    """integration: {runtime_root, harness_root, plugin_worktree, mock_requests}。

    worker_factory 仅供测试注入（同 ControlWorker 接口的假件）；生产路径用
    build_worker_command + ControlWorker 启动真实 dsh 进程。

    访问模式：默认保持原有静态 token 校验；`local_direct_enabled=True` 时为本机开发直连模式（无手动配对/比较码），但仍严格校验精确 Origin/Host/本机 peer/固定 owner。
    """
    if integration is None and worker_factory is None:
        integration = _integration_from_env()
    sd = Path(state_dir or os.environ.get("STUDYPILOT_AGENT_STATE_DIR", ".agent-state"))
    worker_limit = int(os.environ.get('STUDYPILOT_AGENT_WORKER_LIMIT', worker_limit))
    owner_limit_override = os.environ.get('STUDYPILOT_AGENT_PER_OWNER_WORKER_LIMIT')
    if owner_limit_override is not None:
        per_owner_worker_limit = int(owner_limit_override)
    idle_seconds = float(os.environ.get('STUDYPILOT_AGENT_IDLE_SECONDS', idle_seconds))
    idle_sweep_interval_seconds = float(os.environ.get(
        'STUDYPILOT_AGENT_IDLE_SWEEP_INTERVAL_SECONDS', idle_sweep_interval_seconds,
    ))
    if idle_sweep_interval_seconds <= 0:
        raise ValueError('idle sweep interval must be positive')
    admission = AdmissionController(admission_wait_seconds, max_waiters, backpressure_429)
    sse_capacity = SSECapacity(max_sse_connections, max_sse_per_session)
    manager = SessionManager(
        state_dir=sd, worker_limit=worker_limit, queue_limit=2000, idle_seconds=idle_seconds,
        per_owner_worker_limit=per_owner_worker_limit, reclaim_grace_seconds=reclaim_grace_seconds,
        on_capacity_change=admission.notify,
    )
    worker_breaker = CircuitBreaker(is_failure=lambda exc: (
        isinstance(exc, WorkerOpError) and exc.op_code == 'UPSTREAM_FAILED'
        or isinstance(exc, (UpstreamFailed, OSError, subprocess.TimeoutExpired))
        and not isinstance(exc, WorkerOpError)
    ))
    workers: dict[str, ControlWorker] = {}
    workers_lock = threading.Lock()
    worker_config_epochs: Counter[tuple[str, str | None]] = Counter()
    worker_lifecycle_lock = asyncio.Lock()
    inflight_prompts: dict[str, int] = {}

    # M2-Z2: Java 真实只读业务桥客户端与会话业务身份绑定管理（纯内存）
    # The default client also supports legacy business tools in offline fixtures.
    java_model_resolution = business_client is not None or require_business_auth
    if business_client is None:
        business_client = JavaBusinessClient()
    if business_binding_manager is None:
        business_binding_manager = BusinessBindingManager(client=business_client)

    if task_action_fixture and official_only:
        raise ValueError("M4 fixture cannot run in official mode")
    if official_task_preview and not official_only:
        raise ValueError("official task preview requires an official-only service")
    task_actions = FixtureTaskActions(business_client) if task_action_fixture or official_task_preview else None
    action_mode = "deepseek-official" if official_task_preview else "offline-mock"

    access = OfficialTrialAccess.load(
        official_trial,
        official_test_client_hosts,
        pairing_enabled=pairing_enabled,
        local_direct_enabled=local_direct_enabled,
    )
    pairing_manager: LocalPairingManager | None = None
    if access.enabled and pairing_enabled:
        instance_id = f"inst-{secrets.token_hex(12)}"
        pairing_manager = LocalPairingManager(
            instance_id=instance_id,
            owner=access.owner,
            allowed_origins=access.allowed_origins,
            allowed_hosts=access.allowed_hosts,
            test_client_hosts=official_test_client_hosts,
        )
    authorization_revoked = False
    # Stable project batch path is owned by TrialBudgetManager; never reset on app startup.
    budget_manager = trial_budget_manager or (TrialBudgetManager() if access.enabled else None)

    def _on_key_revoked(owner: str) -> None:
        """Key 撤销时立即清理关联会话的活跃 worker，不留无密钥进程。"""
        with workers_lock:
            worker_config_epochs['local', owner] += 1
            for sid, w in list(workers.items()):
                rec = manager.get(sid)
                if rec and not rec.extra.get("javaModelConfig") and rec.owner == owner and rec.extra.get("mode") == "deepseek-official":
                    workers.pop(sid, None)
                    try:
                        w.kill()
                    except Exception:
                        pass
                    manager.sync_worker_state(sid, worker_alive=False)
                    with manager._lock:
                        current = manager.get(sid)
                        current.extra.setdefault("runtimeEvidence", {"attempts": 0})["status"] = "request-failed"
                        manager._write_state(current)

    secret_store = DevEphemeralSecretStore(on_revoked=_on_key_revoked)
    provider_store = ProviderProfileStore(state_dir=sd, secret_store=secret_store)
    resolved_internal_token = (
        internal_service_token
        if internal_service_token is not None
        else os.environ.get("INTERNAL_SERVICE_TOKEN", "")
    ).strip()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        async def sweep() -> None:
            while True:
                await asyncio.sleep(idle_sweep_interval_seconds)
                try:
                    async with worker_lifecycle_lock:
                        with workers_lock:
                            managed_workers = set(workers)
                        manager.sweep_idle(managed_workers=managed_workers)
                        await _reap_workers()
                except Exception:
                    logger.exception('idle worker sweep failed')

        sweep_task = asyncio.create_task(sweep())
        try:
            yield
        finally:
            sweep_task.cancel()
            with suppress(asyncio.CancelledError):
                await sweep_task
            if pairing_manager is not None:
                pairing_manager.close()
            with workers_lock:
                alive = list(workers.values())
                workers.clear()
            await asyncio.gather(*(asyncio.to_thread(worker.shutdown) for worker in alive),
                                 return_exceptions=True)

    java_breaker = getattr(business_client, 'circuit_breaker', CircuitBreaker())
    app = FastAPI(lifespan=lifespan, title="StudyPilot Agent Service (M1 offline & official)", version="0.3.0")
    breakers = CircuitBreakerRegistry(java=java_breaker, worker=worker_breaker)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(dict.fromkeys(["http://localhost:5173", "http://127.0.0.1:5173", *access.allowed_origins])),
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Retry-After"],
    )
    app.state.manager = manager
    app.state.workers = workers
    app.state.secret_store = secret_store
    app.state.budget_manager = budget_manager
    app.state.local_pairing = pairing_manager
    app.state.business_client = business_client
    app.state.business_binding = business_binding_manager

    def _new_rid() -> str:
        return f"req-{secrets.token_hex(8)}"

    def _err_response(request_id: str, exc: RuntimeErrorBase) -> JSONResponse:
        status_code_by_name = {
            "Conflict": 409,
            "WorkerCapacityConflict": 409,
            "CapacityExhausted": 429,
            "CircuitOpen": 503,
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
        headers = {'Retry-After': str(exc.retry_after)} if isinstance(exc, (CapacityExhausted, CircuitOpen)) else None
        return JSONResponse(_envelope(request_id, "REJECTED", error={"code": exc.code, "message": message}),
                            status_code=code, headers=headers)

    @app.exception_handler(CircuitOpen)
    async def upstream_unavailable(_: Request, exc: CircuitOpen) -> JSONResponse:
        return _err_response(_new_rid(), exc)

    def _worker_op_error(exc: WorkerOpError) -> RuntimeErrorBase:
        """把控制插件错误码映射为管理面语义（409/404/502），不吞码。"""
        if exc.op_code == "CONFLICT":
            return Conflict(str(exc))
        if exc.op_code == "NOT_FOUND":
            return NotFound(str(exc))
        if exc.op_code == "UPSTREAM_FAILED":
            return UpstreamFailed(str(exc))
        return exc

    def _on_worker_event(session_id: str, event: dict) -> None:
        """worker 投影事件 → 先落盘（去重/单调）再发布。"""
        manager.append_event(
            session_id,
            event_id=str(event.get('eventId')),
            type_=str(event.get('type')),
            payload=event.get('payload') or {},
            turn_id=event.get('turnId'),
            call_id=event.get('callId'),
        )

    def _reap_closed_or_dead_workers() -> list[str]:
        """清理已终结或已死亡的 worker 进程，释放 slot。"""
        retired = []
        with workers_lock:
            for sid, worker in list(workers.items()):
                rec = manager.get(sid)
                if (rec is None or rec.worker_pid is None or rec.status in ('CLOSED', 'LOST')
                        or not worker.is_alive()):
                    workers.pop(sid)
                    if rec is not None and rec.status not in ('CLOSED', 'LOST'):
                        manager.sync_worker_state(sid, worker_alive=False)
                    retired.append((rec, worker))
        for rec, worker in retired:
            if worker.is_alive():
                if rec is not None and rec.status == 'CLOSED':
                    with suppress(UpstreamFailed):
                        worker.call('close', {'sessionId': rec.session_id}, timeout_seconds=2.0)
                    worker.kill()
                else:
                    try:
                        worker.shutdown()
                    except UpstreamFailed:
                        worker.kill()
        return [rec.session_id for rec, _ in retired if rec is not None]

    async def _reap_workers() -> None:
        await _finish_thread(_reap_closed_or_dead_workers)

    async def _finish_thread(operation, *args):
        task = asyncio.create_task(asyncio.to_thread(operation, *args))
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            # Keep the lifecycle reservation until the underlying thread is done.
            with suppress(Exception):
                await task
            raise

    def _active_provider_config(mode: str, owner: str | None) -> dict | None:
        if mode != "deepseek-official":
            return None
        if integration and integration.get("base_url") is not None:
            return None
        target_owner = owner or access.owner
        if not target_owner or not provider_store.has_owner_config(target_owner):
            return None
        return provider_store.get_active_runtime_config(target_owner)

    def _resolve_effective_model_config(business_owner_id: str | None) -> dict:
        scope = ('java', business_owner_id) if java_model_resolution else ('local', access.owner)
        with workers_lock:
            generation = (worker_config_epochs['all', None], worker_config_epochs[scope])
        if java_model_resolution:
            if not business_owner_id:
                return {"configured": False, "source": "NONE"}
            try:
                config = business_client.resolve_ai_model_config(
                    business_owner_id, internal_token=resolved_internal_token,
                )
                return {**config, '_workerConfigEpoch': (scope, generation)}
            except BusinessClientError as exc:
                raise HTTPException(503, "无法解析 StudyPilot 模型配置") from exc

        profile = _active_provider_config("deepseek-official", access.owner) or {}
        key = profile.get("apiKey") or secret_store.get_key(access.owner)
        return {**profile, "configured": bool(key), "apiKey": key,
                "providerId": profile.get("id"), "provider": profile.get("name"),
                '_workerConfigEpoch': (scope, generation)}

    async def _serialize_worker_lifecycle():
        async with worker_lifecycle_lock:
            yield

    def _runtime_binding(mode: str, pconf: dict | None = None) -> dict:
        """Only server assembly facts define provenance; client metadata is ignored."""
        from urllib.parse import urlsplit

        official = mode == "deepseek-official"
        model_name = (
            str(pconf.get("model") or "deepseek-flash").strip()
            if (official and pconf is not None)
            else "deepseek-flash"
        )
        target = None
        required = ("runtime_root", "harness_root", "plugin_worktree") + (() if official else ("mock_requests",))
        valid = bool(integration and all(integration.get(k) for k in required))
        override = integration.get("base_url") if integration and official else None
        if official and valid:
            if override is not None:
                base = override
                try:
                    parsed = urlsplit(base)
                    allowed = base == "https://api.deepseek.com" or (
                        parsed.scheme == "http" and parsed.hostname in ("127.0.0.1", "::1")
                        and parsed.port and parsed.path in ("", "/") and not parsed.query
                        and not parsed.fragment and not parsed.username and not parsed.password)
                    if allowed:
                        target = base.rstrip("/")
                    else:
                        valid = False
                except (ValueError, TypeError):
                    valid = False
            elif pconf is not None:
                base = str(pconf.get("baseUrl") or "https://api.deepseek.com").strip().rstrip("/")
                if base.endswith("/chat/completions"):
                    base = base[:-len("/chat/completions")].rstrip("/")
                try:
                    parsed = urlsplit(base)
                    allowed = (
                        parsed.scheme == "https" and bool(parsed.netloc)
                        and not parsed.query and not parsed.fragment
                        and not parsed.username and not parsed.password
                    )
                    if allowed:
                        target = base.rstrip("/")
                    else:
                        valid = False
                except (ValueError, TypeError):
                    valid = False
            else:
                base = "https://api.deepseek.com"
                target = base
        transport = ("fake-wire" if worker_factory is not None else
                     "unavailable" if not valid else
                     "offline-mock" if not official else
                     "fake-wire" if override is not None else "official")
        return {
            "transport": transport,
            "provider": "deepseek-official" if official else "mock",
            "model": model_name if official else "mock-m1",
            "protocol": "chat-completions" if official else "mock",
            "endpoint": target if worker_factory is None else None,
            "assembly": "worker-factory" if worker_factory is not None else "native-guard-v1",
        }

    def _runtime_source(rec=None, config: dict | None = None) -> dict:
        if config is None and rec is None:
            config = _resolve_effective_model_config(None)
        binding = rec.extra.get("runtimeBinding") if rec else _runtime_binding("deepseek-official", config)
        evidence = rec.extra.get("runtimeEvidence", {}) if rec else {}
        if not binding:
            binding = {"transport": "unavailable", "provider": None, "model": None,
                       "protocol": None, "endpoint": None}
        transport = binding["transport"]
        status = ("mock" if transport == "offline-mock" else
                  "engineering-test" if transport == "fake-wire" else
                  "request-failed" if transport == "unavailable" else
                  evidence.get("status", "configured") if rec else
                  "configured" if config and config.get("configured") else "awaiting-key")
        if transport == "official" and rec and not rec.extra.get("javaModelConfig") and not secret_store.get_key(rec.owner):
            status = "awaiting-key"
        source = {k: binding[k] for k in ("transport", "provider", "model", "protocol", "endpoint")}
        if (rec and rec.extra.get("javaModelConfig")) or (not rec and java_model_resolution):
            source["endpoint"] = None
        source.update(sessionId=rec.session_id if rec else None,
                      configVersion=rec.config_version if rec else None, status=status,
                      attempts=evidence.get("attempts", 0))
        if "lastHttpStatus" in evidence:
            source["lastHttpStatus"] = evidence["lastHttpStatus"]
        return source

    def _bind_runtime(rec, mode: str, config: dict | None) -> None:
        with manager._lock:
            rec.extra["mode"] = mode
            rec.extra["runtimeBinding"] = _runtime_binding(mode, config)
            rec.extra["runtimeMaxTokens"] = int((config or {}).get("maxTokens") or (4096 if config else 2048))
            rec.extra["runtimeEvidence"] = {"attempts": 0}
            manager._write_state(rec)

    def _assert_runtime_binding(rec) -> None:
        mode = rec.extra.get("mode", "offline-mock")
        if official_only and mode != "deepseek-official":
            raise Conflict("official trial service cannot resume an offline session")
        binding = rec.extra.get("runtimeBinding")
        if not binding or (
            not rec.extra.get("javaModelConfig")
            and binding != _runtime_binding(mode, _active_provider_config(mode, rec.owner))
        ):
            raise Conflict("session runtime assembly changed or original provenance is unavailable; create a new session")
        if binding["transport"] == "unavailable":
            raise UpstreamFailed("session runtime assembly is unavailable")

    def _worker_session_params(rec, config: dict | None) -> dict:
        binding = rec.extra["runtimeBinding"]
        return {
            "sessionId": rec.session_id,
            "configVersion": rec.config_version,
            "provider": binding["provider"],
            "model": binding["model"],
            "maxTokens": rec.extra.get("runtimeMaxTokens") or (config or {}).get("maxTokens") or 2048,
        }

    def _on_request(session_id: str, evidence: dict) -> None:
        # Dedicated guard RPC, never inferred from generic H01 events or worker ready metadata.
        with manager._lock:
            rec = manager.get(session_id)
            if rec is None:
                raise UpstreamFailed("request session unavailable")
            _assert_runtime_binding(rec)
            state = rec.extra.setdefault("runtimeEvidence", {"attempts": 0})
            action = evidence["action"]
            if action == "attempt":
                state["attempts"] += 1
                state["status"] = "configured"
                state.pop("lastHttpStatus", None)
            elif action == "response":
                state["lastHttpStatus"] = evidence["httpStatus"]
            elif action == "complete":
                state["status"] = "request-confirmed"
            elif action == "failed":
                state["status"] = "request-failed"
            manager._write_state(rec)

    def _start_real_worker(rec, config: dict | None) -> ControlWorker:
        assert integration is not None
        mode = rec.extra.get("mode", "offline-mock")
        base_url = integration.get("base_url") if mode == "deepseek-official" else None
        api_key = config.get("apiKey") if config else None
        provider_config = config if config and config.get("model") else None
        business_source = rec.extra.get("businessSource", "synthetic-fixture")
        command, env = build_worker_command(
            session_id=rec.session_id,
            runtime_root=Path(integration["runtime_root"]),
            harness_root=integration["harness_root"],
            plugin_worktree=integration["plugin_worktree"],
            mock_requests=integration["mock_requests"],
            api_key=api_key,
            mode=mode,
            base_url=base_url,
            business_source=business_source,
            task_action_fixture=task_action_fixture and mode == "offline-mock" and business_source == "java-real",
            official_task_preview=official_task_preview and mode == "deepseek-official" and business_source == "java-real",
            provider_config=provider_config,
        )
        worker = ControlWorker(
            session_id=rec.session_id,
            command=command,
            env=env,
            runtime_root=Path(integration["runtime_root"]),
            on_event=_on_worker_event,
            budget_manager=budget_manager,
            on_request=_on_request,
            business_client=business_client,
            business_binding_manager=business_binding_manager,
            task_actions=task_actions if mode == action_mode and business_source == "java-real" else None,
        )
        try:
            worker.start()
        except (OSError, UpstreamFailed, TimeoutError, subprocess.TimeoutExpired):
            worker.kill()
            raise
        return worker

    def _start_worker(rec, config: dict | None) -> ControlWorker:
        _assert_runtime_binding(rec)
        if worker_factory is not None:
            return worker_factory(rec.session_id)
        if integration is None:
            raise UpstreamFailed("agent-service runtime integration is not configured; refusing to fake success")
        return _start_real_worker(rec, config)

    async def _open_worker(rec, config, op, *, client_context=None):
        async with worker_lifecycle_lock:
            await _reap_workers()
        params = _worker_session_params(rec, config)
        if client_context is not None:
            params['clientContext'] = client_context
        sid = rec.session_id
        with workers_lock:
            worker = workers.get(sid)
        spawned = worker is None

        def assert_config_current():
            epoch = (config or {}).get('_workerConfigEpoch')
            if epoch is not None:
                scope, generation = epoch
                if generation != (worker_config_epochs['all', None], worker_config_epochs[scope]):
                    raise Conflict('worker configuration changed during startup; retry with the current configuration')

        def open_and_call():
            nonlocal worker
            if spawned:
                with workers_lock:
                    assert_config_current()
                worker = _start_worker(rec, config)
                with workers_lock:
                    assert_config_current()
            return worker.call(op, params)

        try:
            try:
                result = await _finish_thread(worker_breaker.call, open_and_call)
            except (OSError, TimeoutError, subprocess.TimeoutExpired) as exc:
                raise UpstreamFailed('worker transport failed') from exc
            with workers_lock:
                assert_config_current()
                manager.mark_worker_started(sid, worker.pid or 0, worker.ready_info)
                workers[sid] = worker
            return result
        except BaseException:
            if spawned and worker is not None:
                await _finish_thread(worker.kill)
            raise

    def _call_worker(sid: str, op: str, params: dict) -> dict:
        try:
            return worker_breaker.call(lambda: _worker_for(sid).call(op, params))
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise UpstreamFailed('worker transport failed') from exc

    def _worker_for(sid: str) -> ControlWorker:
        with workers_lock:
            worker = workers.get(sid)
        if worker is None or not worker.is_alive():
            manager.sync_worker_state(sid, worker_alive=False)
            raise UpstreamFailed(f"worker for {sid} is not running; call resume to restart it")

        return worker

    def _business_token(request: Request, *, allow_bearer: bool = False) -> str:
        token = (request.headers.get("x-studypilot-business-token") or "").strip()
        if not token and (allow_bearer or require_business_auth):
            auth_header = (request.headers.get("authorization") or "").strip()
            if auth_header.lower().startswith("bearer "):
                token = auth_header[7:].strip()
        return token

    def _business_identity(request: Request, *, allow_bearer: bool = False) -> dict:
        token = _business_token(request, allow_bearer=allow_bearer)
        if not token:
            raise HTTPException(401, "请先登录 StudyPilot 账号后再访问 AI 助手与模型配置")
        try:
            identity = business_client.identity(token)
        except BusinessAuthError as exc:
            raise HTTPException(401, "StudyPilot 登录会话无效或已过期，请重新登录") from exc
        except BusinessAccessError as exc:
            raise HTTPException(403, "StudyPilot 业务权限不足") from exc
        except BusinessClientError as exc:
            raise HTTPException(503, "无法验证 StudyPilot 登录状态，请确认业务后端在线") from exc
        owner_id = identity.get("ownerId")
        if not isinstance(owner_id, str) or not owner_id.strip():
            raise HTTPException(503, "StudyPilot 返回了无效的业务用户 ID")
        return identity

    def _assert_business_session(request: Request) -> str:
        identity = _business_identity(request)
        request.state.business_identity = identity
        return identity["ownerId"]

    def _assert_official_access(request: Request) -> str | None:
        if not access.enabled:
            raise HTTPException(403, "official development trial is disabled")
        peer = request.client.host if request.client else ""
        if not is_loopback_host(peer) and peer not in official_test_client_hosts:
            raise HTTPException(403, "official trial requires a loopback client")
        if request.headers.get("origin") not in access.allowed_origins:
            raise HTTPException(403, "unapproved or missing Origin")
        if request.headers.get("host") not in access.allowed_hosts:
            raise HTTPException(403, "unapproved or missing Host")
        if access.access_mode != "local-direct" and pairing_enabled:
            auth_header = request.headers.get("authorization", "")
            if not auth_header.startswith("Bearer "):
                raise HTTPException(401, "local trial authorization required")
            token = auth_header[7:].strip()
            origin = request.headers.get("origin", "")
            host = request.headers.get("host", "")
            if not (pairing_manager and pairing_manager.validate_bearer(token, origin, host, peer)):
                raise HTTPException(401, "local trial authorization required")
        elif access.access_mode != "local-direct":
            expected = "Bearer " + access.access_token
            if authorization_revoked or not secrets.compare_digest(request.headers.get("authorization", "").encode(), expected.encode()):
                raise HTTPException(401, "local trial authorization required")

        if require_business_auth or _business_token(request):
            return _assert_business_session(request)
        return None

    def _assert_owner(request: Request, body: dict | None = None) -> None:
        body = body or {}
        claimed = [request.query_params.get("owner"), body.get("owner"),
                   (body.get("requester") or {}).get("owner"),
                   (body.get("identity") or {}).get("subjectRef")]
        if any(value is not None and value != access.owner for value in claimed):
            raise HTTPException(403, "owner is fixed by server configuration")

    def _bind_business_session(rec, token: str, expected_owner: str | None) -> None:
        try:
            binding = business_binding_manager.bind(
                session_id=rec.session_id, token=token, expected_owner=expected_owner,
            )
        except (BusinessBindingOwnerMismatch, BusinessAccessError) as exc:
            raise HTTPException(403, "业务身份与原会话不匹配或权限不足") from exc
        except BusinessAuthError as exc:
            raise HTTPException(401, "StudyPilot 登录会话无效或已过期，请重新登录") from exc
        except CircuitOpen:
            raise
        except Exception as exc:
            raise HTTPException(502, "Java 业务身份核验失败") from exc
        if not rec.extra.get("businessOwner"):
            with manager._lock:
                rec.extra["businessOwner"] = binding.owner_id
                manager._write_state(rec)

    def _authorize_session(
        sid: str, request: Request, body: dict | None = None, require_key: bool = False,
    ) -> dict | None:
        rec = manager.get(sid)
        official = rec is not None and rec.extra.get("mode") == "deepseek-official"
        if official_only and rec is not None and not official:
            raise HTTPException(403, "official trial service cannot access an offline session")
        business_owner_id = None
        if official:
            business_owner_id = _assert_official_access(request)
            _assert_owner(request, body)
            if rec.owner != access.owner:
                raise HTTPException(403, "session belongs to another server owner")
        elif require_business_auth:
            business_owner_id = _assert_business_session(request)
        if rec is None:
            return None

        expected_owner = rec.extra.get("businessOwner")
        token = _business_token(request)
        if expected_owner and not token:
            raise HTTPException(401, "缺少业务登录凭据 X-StudyPilot-Business-Token")
        if require_business_auth and expected_owner != business_owner_id:
            raise HTTPException(403, "业务身份与原会话不匹配")
        if token:
            _bind_business_session(rec, token, expected_owner or business_owner_id)
        if official and require_key:
            config = _resolve_effective_model_config(rec.extra.get("businessOwner"))
            if not config.get("configured") or not config.get("apiKey"):
                raise HTTPException(401, "official API key is not configured or was revoked")
            return config
        return None

    @app.get("/agent/v1/settings/key")
    async def get_key_status(request: Request) -> dict:
        business_owner_id = _assert_official_access(request)
        _assert_owner(request)
        config = await asyncio.to_thread(_resolve_effective_model_config, business_owner_id)
        status = {
            "configured": config["configured"],
            "provider": "deepseek-official",
            "source": config.get("source", "USER" if config["configured"] else "NONE"),
            "providerName": config.get("provider"),
        }
        assert budget_manager is not None
        bstate = budget_manager.get_state()
        rt_source = _runtime_source(config=config)
        out = {
            **status,
            "owner": access.owner,
            "accessMode": access.access_mode,
            "runtimeSource": rt_source,
            "budget": {
                "batchId": bstate.batch_id,
                "totalBudgetCny": float(bstate.total_budget_cny),
                "spentCny": float(bstate.spent_cny),
                "reservedCny": float(bstate.reserved_cny),
                "remainingCny": float(bstate.remaining_cny),
                "dispatches": bstate.dispatches,
            },
        }
        out["model"] = config.get("model") if java_model_resolution else rt_source.get("model")
        return out

    @app.post("/agent/v1/settings/key")
    async def set_key(request: Request) -> JSONResponse:
        _assert_official_access(request)
        body = await request.json()
        _assert_owner(request, body)
        key = str(body.get("key", ""))
        try:
            # Replacing a key must also discard workers holding the previous credential.
            if secret_store.get_key(access.owner):
                secret_store.clear_key(access.owner)
            secret_store.set_key(access.owner, key)
        except InvalidKeyError as exc:
            return JSONResponse({"status": "REJECTED", "error": {"code": exc.code, "message": str(exc)}}, status_code=400)
        return JSONResponse({"status": "ACCEPTED", "configured": True, "runtimeSource": _runtime_source()})

    @app.delete("/agent/v1/settings/key")
    @app.post("/agent/v1/settings/key/clear")
    async def clear_key(request: Request) -> JSONResponse:
        business_owner_id = _assert_official_access(request)
        raw = await request.body()
        body = json.loads(raw) if raw else {}
        _assert_owner(request, body)
        if business_owner_id and java_model_resolution:
            raise HTTPException(409, "请通过 StudyPilot 业务后端管理模型配置")
        if pairing_enabled and pairing_manager:
            pairing_manager.revoke_all()
        secret_store.clear_key(access.owner)
        business_binding_manager.clear_all()
        return JSONResponse({"status": "ACCEPTED", "configured": False, "runtimeSource": _runtime_source()})

    @app.post("/agent/v1/settings/logout")
    async def logout(request: Request) -> JSONResponse:
        nonlocal authorization_revoked
        business_owner_id = _assert_official_access(request)
        raw = await request.body()
        _assert_owner(request, json.loads(raw) if raw else {})
        if business_owner_id and java_model_resolution:
            business_binding_manager.unbind_owner(business_owner_id)
            return JSONResponse({"status": "ACCEPTED", "configured": False, "runtimeSource": _runtime_source()})
        if access.access_mode == "local-direct":
            # 直连模式：清空内存 Key 并清理 worker，不设置永久锁死，允许用户在当前实例重新录 Key
            pass
        elif pairing_enabled:
            if pairing_manager:
                pairing_manager.revoke_all()
        else:
            authorization_revoked = True
        secret_store.clear_key(access.owner)
        business_binding_manager.clear_all()
        return JSONResponse({"status": "ACCEPTED", "configured": False, "runtimeSource": _runtime_source()})

    def _recycle_owner_workers(owner: str) -> None:
        with workers_lock:
            worker_config_epochs['local', owner] += 1
            for sid, w in list(workers.items()):
                rec = manager.get(sid)
                if rec and not rec.extra.get("javaModelConfig") and rec.owner == owner and rec.extra.get("mode") == "deepseek-official":
                    workers.pop(sid, None)
                    try:
                        w.kill()
                    except Exception:
                        pass
                    manager.sync_worker_state(sid, worker_alive=False)

    @app.post("/agent/v1/settings/recycle", dependencies=[Depends(_serialize_worker_lifecycle)])
    async def recycle_workers(request: Request, body: dict | None = None) -> dict:
        business_owner_id = _assert_official_access(request)
        identity = getattr(request.state, "business_identity", None)
        if identity is None:
            identity = _business_identity(request, allow_bearer=True)
            business_owner_id = identity["ownerId"]
        recycle_all = False
        if body and body.get("all") is True:
            role = identity.get("role")
            if role is None:
                try:
                    user = business_client.current_user(_business_token(request, allow_bearer=True))
                except BusinessAuthError as exc:
                    raise HTTPException(401, "StudyPilot 登录会话无效或已过期，请重新登录") from exc
                except BusinessClientError as exc:
                    raise HTTPException(503, "无法验证 StudyPilot 管理员身份") from exc
                if user.get("id") == business_owner_id:
                    role = user.get("role")
            recycle_all = role == "ADMIN"
        recycled = 0
        with workers_lock:
            scope = ('all', None) if recycle_all else ('java', business_owner_id)
            worker_config_epochs[scope] += 1
            for sid, worker in list(workers.items()):
                rec = manager.get(sid)
                if not recycle_all and (rec is None or rec.extra.get("businessOwner") != business_owner_id):
                    continue
                if worker.is_alive():
                    worker.kill()
                    recycled += 1
                workers.pop(sid)
                if rec is not None:
                    manager.sync_worker_state(sid, worker_alive=False)
        return {"status": "ACCEPTED", "recycled": recycled}

    @app.get("/agent/v1/settings/providers")
    async def list_providers(request: Request) -> JSONResponse:
        _assert_official_access(request)
        owner = access.owner
        data = provider_store.list_profiles(owner)
        return JSONResponse({
            **data,
            "accessMode": "local-direct" if local_direct_enabled else ("pairing" if pairing_enabled else "token"),
        }, headers={"Cache-Control": "no-store"})

    @app.post("/agent/v1/settings/providers/fetch-models")
    async def fetch_models_direct(request: Request) -> JSONResponse:
        _assert_official_access(request)
        owner = access.owner
        try:
            body = await request.json()
        except Exception:
            body = {}
        if not isinstance(body, dict):
            body = {}
        try:
            res = await asyncio.to_thread(
                provider_store.fetch_remote_models_direct,
                owner,
                base_url=body.get("baseUrl") if isinstance(body.get("baseUrl"), str) else None,
                api_key=body.get("apiKey") if isinstance(body.get("apiKey"), str) else None,
                provider_id=body.get("providerId") if isinstance(body.get("providerId"), str) else None,
            )
            return JSONResponse(res, headers={"Cache-Control": "no-store"})
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/agent/v1/settings/providers")
    async def upsert_provider(request: Request) -> JSONResponse:
        _assert_official_access(request)
        owner = access.owner
        try:
            body = await request.json()
        except Exception:
            raise HTTPException(400, "请求体必须是合法 JSON")
        if not isinstance(body, dict):
            raise HTTPException(400, "请求体必须是 JSON 对象")
        try:
            res = provider_store.upsert_profile(
                owner,
                profile_id=body.get("id"),
                name=str(body.get("name", "")),
                base_url=str(body.get("baseUrl", "")),
                active_model=str(body.get("activeModel", "")),
                models=body.get("models") if isinstance(body.get("models"), list) else None,
                api_key=body.get("apiKey") if isinstance(body.get("apiKey"), str) else None,
                clear_key=bool(body.get("clearKey", False)),
                activate=bool(body.get("activate", False)),
            )
            if res.get("activeProviderId") == res.get("provider", {}).get("id"):
                _recycle_owner_workers(owner)
            return JSONResponse(res, headers={"Cache-Control": "no-store"})
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/agent/v1/settings/providers/{provider_id}/activate")
    async def activate_provider(provider_id: str, request: Request) -> JSONResponse:
        _assert_official_access(request)
        owner = access.owner
        try:
            res = provider_store.activate_profile(owner, provider_id)
            _recycle_owner_workers(owner)
            return JSONResponse(res, headers={"Cache-Control": "no-store"})
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.delete("/agent/v1/settings/providers/{provider_id}")
    async def delete_provider(provider_id: str, request: Request) -> JSONResponse:
        _assert_official_access(request)
        owner = access.owner
        try:
            res = provider_store.delete_profile(owner, provider_id)
            _recycle_owner_workers(owner)
            return JSONResponse(res, headers={"Cache-Control": "no-store"})
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/internal/runtime/active-model-config")
    async def internal_active_model_config(request: Request) -> JSONResponse:
        if not resolved_internal_token:
            raise HTTPException(404, "internal runtime bridge not enabled")
        peer = request.client.host if request.client else ""
        if not is_loopback_host(peer) and peer not in official_test_client_hosts:
            raise HTTPException(403, "loopback client required")
        provided = (request.headers.get("x-internal-service-token") or "").strip()
        if not provided or not secrets.compare_digest(resolved_internal_token, provided):
            raise HTTPException(401, "内部服务令牌无效")
        cfg = await asyncio.to_thread(_resolve_effective_model_config, request.query_params.get("ownerId"))
        fields = ("providerId", "provider", "baseUrl", "model", "reasoningEffort", "contextWindow", "maxTokens")
        configured = cfg["configured"] and (java_model_resolution or bool(cfg.get("providerId")))
        payload = {field: cfg.get(field) for field in fields}
        payload.update(configured=configured, apiKey=cfg.get("apiKey") if configured else None)
        if java_model_resolution:
            payload["source"] = cfg.get("source", "NONE")
        return JSONResponse(
            payload,
            headers={"Cache-Control": "no-store"},
        )

    @app.post("/agent/v1/pairing/start")
    async def pairing_start(request: Request) -> JSONResponse:
        if not (access.enabled and pairing_enabled and pairing_manager):
            raise HTTPException(404, "pairing is not enabled")
        peer = request.client.host if request.client else ""
        if not is_loopback_host(peer) and peer not in official_test_client_hosts:
            raise HTTPException(403, "loopback client required")
        origin = request.headers.get("origin", "")
        if origin not in access.allowed_origins:
            raise HTTPException(403, "unapproved or missing Origin")
        host = request.headers.get("host", "")
        if host not in access.allowed_hosts:
            raise HTTPException(403, "unapproved or missing Host")

        try:
            body = await request.json()
        except Exception:
            raise HTTPException(400, "invalid JSON payload")

        if not isinstance(body, dict):
            raise HTTPException(400, "payload must be a JSON object")

        if set(body.keys()) - {"publicKey", "nonce"}:
            raise HTTPException(400, "unknown fields in pairing start request")
        if "publicKey" not in body or "nonce" not in body:
            raise HTTPException(400, "missing publicKey or nonce")

        try:
            res = pairing_manager.start_pairing(
                client_public_key_b64=body["publicKey"],
                nonce_b64=body["nonce"],
                origin=origin,
                host=host,
                peer=peer,
            )
            return JSONResponse(res, headers={"Cache-Control": "no-store"})
        except PairingConflict as exc:
            return JSONResponse({"error": {"code": exc.code, "message": str(exc)}}, status_code=409, headers={"Cache-Control": "no-store"})
        except PairingRateLimited as exc:
            return JSONResponse({"error": {"code": exc.code, "message": str(exc)}}, status_code=429, headers={"Cache-Control": "no-store"})
        except PairingForbidden as exc:
            return JSONResponse({"error": {"code": exc.code, "message": str(exc)}}, status_code=403, headers={"Cache-Control": "no-store"})
        except PairingInvalidRequest as exc:
            return JSONResponse({"error": {"code": exc.code, "message": str(exc)}}, status_code=400, headers={"Cache-Control": "no-store"})

    @app.post("/agent/v1/pairing/poll")
    async def pairing_poll(request: Request) -> JSONResponse:
        if not (access.enabled and pairing_enabled and pairing_manager):
            raise HTTPException(404, "pairing is not enabled")
        peer = request.client.host if request.client else ""
        if not is_loopback_host(peer) and peer not in official_test_client_hosts:
            raise HTTPException(403, "loopback client required")
        origin = request.headers.get("origin", "")
        if origin not in access.allowed_origins:
            raise HTTPException(403, "unapproved or missing Origin")
        host = request.headers.get("host", "")
        if host not in access.allowed_hosts:
            raise HTTPException(403, "unapproved or missing Host")

        try:
            body = await request.json()
        except Exception:
            raise HTTPException(400, "invalid JSON payload")

        if not isinstance(body, dict):
            raise HTTPException(400, "payload must be a JSON object")

        if set(body.keys()) - {"pairId", "counter", "proof"}:
            raise HTTPException(400, "unknown fields in pairing poll request")
        if not all(k in body for k in ("pairId", "counter", "proof")):
            raise HTTPException(400, "missing required fields")

        try:
            res = pairing_manager.poll_pairing(
                pair_id=body["pairId"],
                counter=body["counter"],
                proof=body["proof"],
                origin=origin,
                host=host,
                peer=peer,
            )
            return JSONResponse(res, headers={"Cache-Control": "no-store"})
        except PairingNotFound as exc:
            return JSONResponse({"error": {"code": exc.code, "message": str(exc)}}, status_code=404, headers={"Cache-Control": "no-store"})
        except PairingExpired as exc:
            return JSONResponse({"error": {"code": exc.code, "message": str(exc)}}, status_code=410, headers={"Cache-Control": "no-store"})
        except (PairingRejected, PairingForbidden) as exc:
            return JSONResponse({"error": {"code": exc.code, "message": str(exc)}}, status_code=403, headers={"Cache-Control": "no-store"})
        except PairingRateLimited as exc:
            return JSONResponse({"error": {"code": exc.code, "message": str(exc)}}, status_code=429, headers={"Cache-Control": "no-store"})
        except PairingInvalidRequest as exc:
            return JSONResponse({"error": {"code": exc.code, "message": str(exc)}}, status_code=400, headers={"Cache-Control": "no-store"})

    @app.post("/agent/v1/pairing/cancel")
    async def pairing_cancel(request: Request) -> JSONResponse:
        if not (access.enabled and pairing_enabled and pairing_manager):
            raise HTTPException(404, "pairing is not enabled")
        peer = request.client.host if request.client else ""
        if not is_loopback_host(peer) and peer not in official_test_client_hosts:
            raise HTTPException(403, "loopback client required")
        origin = request.headers.get("origin", "")
        if origin not in access.allowed_origins:
            raise HTTPException(403, "unapproved or missing Origin")
        host = request.headers.get("host", "")
        if host not in access.allowed_hosts:
            raise HTTPException(403, "unapproved or missing Host")

        try:
            body = await request.json()
        except Exception:
            raise HTTPException(400, "invalid JSON payload")

        if not isinstance(body, dict):
            raise HTTPException(400, "payload must be a JSON object")

        if set(body.keys()) - {"pairId", "counter", "proof"}:
            raise HTTPException(400, "unknown fields in pairing cancel request")
        if not all(k in body for k in ("pairId", "counter", "proof")):
            raise HTTPException(400, "missing required fields")

        try:
            res = pairing_manager.cancel_pairing(
                pair_id=body["pairId"],
                counter=body["counter"],
                proof=body["proof"],
                origin=origin,
                host=host,
                peer=peer,
            )
            return JSONResponse(res, headers={"Cache-Control": "no-store"})
        except PairingNotFound as exc:
            return JSONResponse({"error": {"code": exc.code, "message": str(exc)}}, status_code=404, headers={"Cache-Control": "no-store"})
        except (PairingRejected, PairingForbidden) as exc:
            return JSONResponse({"error": {"code": exc.code, "message": str(exc)}}, status_code=403, headers={"Cache-Control": "no-store"})
        except PairingInvalidRequest as exc:
            return JSONResponse({"error": {"code": exc.code, "message": str(exc)}}, status_code=400, headers={"Cache-Control": "no-store"})

    @app.get("/agent/v1/health")
    async def health() -> dict:
        return {
            "protocolVersion": PROTOCOL_VERSION,
            "status": "OK",
            "offline": True,
            "integration": bool(integration or worker_factory),
            "capacity": {**manager.capacity_snapshot(), "waiters": admission.waiters,
                         "backpressureRejectedTotal": admission.rejected_total},
            "sse": sse_capacity.snapshot(),
            "circuitBreakers": breakers.snapshot(),
        }

    @app.get('/agent/v1/metrics')
    async def metrics() -> PlainTextResponse:
        capacity = manager.capacity_snapshot()
        rows = [
            ('workers_active', 'gauge', capacity['activeWorkers']),
            ('workers_limit', 'gauge', capacity['workerLimit']),
            ('sessions_suspended_total', 'counter', capacity['suspendedTotal']),
            ('backpressure_rejected_total', 'counter', admission.rejected_total),
            ('sse_connections_active', 'gauge', sse_capacity.snapshot()['activeConnections']),
        ]
        lines = []
        for metric, kind, value in rows:
            name = f'studypilot_agent_{metric}'
            lines.extend([f'# TYPE {name} {kind}', f'{name} {value}'])
        prefix = 'studypilot_agent_circuit_breaker'
        snapshot = breakers.snapshot()
        lines.append(f'# TYPE {prefix}_state gauge')
        for dependency, breaker in snapshot.items():
            for state in ('CLOSED', 'OPEN', 'HALF_OPEN'):
                lines.append(f'{prefix}_state{{dependency="{dependency}",state="{state}"}} '
                             f'{int(breaker["state"] == state)}')
        lines.append(f'# TYPE {prefix}_trips_total counter')
        for dependency, breaker in snapshot.items():
            lines.append(f'{prefix}_trips_total{{dependency="{dependency}"}} {breaker["tripsTotal"]}')
        return PlainTextResponse('\n'.join(lines) + '\n', media_type='text/plain; version=0.0.4')

    @app.get("/agent/v1/sessions")
    async def list_sessions(request: Request) -> JSONResponse:
        if official_only:
            business_owner_id = _assert_official_access(request)
        else:
            business_owner_id = (
                _assert_business_session(request) if require_business_auth or _business_token(request) else None
            )
        if business_owner_id:
            return JSONResponse({"sessions": manager.list_sessions(business_owner=business_owner_id)})
        if official_only:
            return JSONResponse({"sessions": manager.list_sessions(owner=access.owner)})
        owner_q = request.query_params.get("owner") or request.headers.get("x-studypilot-owner")
        return JSONResponse({"sessions": manager.list_sessions(owner=owner_q)})

    def _create_binding_error(rid: str, exc: HTTPException) -> JSONResponse:
        status = 502 if exc.status_code == 503 else exc.status_code
        code, message = {
            401: ('UNAUTHENTICATED', 'Java 业务凭据无效'),
            403: ('FORBIDDEN', 'Java 业务权限不足'),
            502: ('UPSTREAM_FAILED', 'Java 服务异常'),
        }[status]
        return JSONResponse(_envelope(rid, 'REJECTED', error={'code': code, 'message': message}),
                            status_code=status)

    @app.post("/agent/v1/sessions")
    async def create_session(request: Request) -> JSONResponse:
        body = await request.json()
        rid = str(body.get("requestId") or _new_rid())
        try:
            clean_context = _sanitize_client_context(body.get("clientContext"))
        except ValueError as exc:
            return JSONResponse(_envelope(rid, "REJECTED", error={"code": "INVALID_REQUEST", "message": str(exc)}), status_code=400)
        mode = str(body.get("mode") or "offline-mock")
        if official_only and mode != "deepseek-official":
            raise HTTPException(403, "this official trial service only accepts deepseek-official sessions")
        if mode not in ("offline-mock", "deepseek-official"):
            raise HTTPException(400, "unsupported runtime mode")
        identity = body.get("identity") or {}
        business_token = _business_token(request)
        if mode == "deepseek-official":
            business_owner_id = await asyncio.to_thread(_assert_official_access, request)
            _assert_owner(request, body)
            owner = access.owner
        else:
            business_owner_id = (await asyncio.to_thread(_assert_business_session, request)
                                 if require_business_auth else None)
            if not identity or identity.get("issuer") != "studypilot-java":
                return JSONResponse(_envelope(rid, "REJECTED", error={"code": "UNAUTHENTICATED", "message": "missing or invalid identity assertion"}), status_code=401)
            owner = str((body.get("requester") or {}).get("owner") or identity.get("subjectRef") or "anonymous")
        config_version = str(body.get("configVersion") or ("cfg-m1-official-01" if mode == "deepseek-official" else "cfg-m1-offline-01"))
        config = None
        if mode == "deepseek-official":
            config = await asyncio.to_thread(_resolve_effective_model_config, business_owner_id)
            if not config.get("configured") or not config.get("apiKey"):
                return JSONResponse(_envelope(
                    rid, "REJECTED",
                    error={"code": "UNAUTHENTICATED", "message": "missing API key; configure a model before official trial"}
                ), status_code=401)
            assert budget_manager is not None
            bstate = budget_manager.get_state()
            if bstate.remaining_cny <= Decimal("0.000000"):
                return JSONResponse(_envelope(
                    rid, "REJECTED",
                    error={"code": "BUDGET_EXHAUSTED", "message": f"trial budget of 5 CNY is exhausted (spent: {bstate.spent_cny} CNY)"}
                ), status_code=409)

        requested_source = body.get("businessSource")
        if requested_source is not None:
            if requested_source not in ("java-real", "synthetic-fixture"):
                return JSONResponse(_envelope(
                    rid, "REJECTED",
                    error={"code": "INVALID_REQUEST", "message": f"unknown businessSource: {requested_source}"}
                ), status_code=400)
            if requested_source == "java-real" and not business_token:
                return JSONResponse(_envelope(
                    rid, "REJECTED",
                    error={"code": "UNAUTHENTICATED", "message": "java-real 模式必须提供有效的业务登录身份"}
                ), status_code=401)
            business_source = requested_source
        else:
            business_source = "java-real" if business_token else "synthetic-fixture"

        if business_token and business_owner_id is None:
            try:
                business_owner_id = (await asyncio.to_thread(_business_identity, request))['ownerId']
            except HTTPException as exc:
                return _create_binding_error(rid, exc)

        def reserve_create():
            worker_breaker.check_available()
            rec = manager.create(owner, config_version, business_owner=business_owner_id)
            manager.pin(rec.session_id)
            return rec

        try:
            rec = await admission.reserve(reserve_create)
        except (WorkerCapacityConflict, CapacityExhausted, CircuitOpen) as exc:
            return _err_response(rid, exc)

        try:
            if business_token:
                await _finish_thread(_bind_business_session, rec, business_token, business_owner_id)
            rec.extra['businessSource'] = business_source
            if clean_context is not None:
                rec.extra['clientContext'] = clean_context
            if java_model_resolution and mode == 'deepseek-official':
                rec.extra['javaModelConfig'] = True
            _bind_runtime(rec, mode, config if config and config.get('model') else None)
            result = await _open_worker(rec, config, 'create', client_context=clean_context)
        except HTTPException as exc:
            manager.close(rec.session_id)
            return _create_binding_error(rid, exc)
        except (UpstreamFailed, Conflict, CircuitOpen) as exc:
            manager.record_worker_lost(rec.session_id, detail=str(exc))
            return _err_response(rid, _worker_op_error(exc) if isinstance(exc, WorkerOpError) else exc)
        except BaseException:
            manager.record_worker_lost(rec.session_id, detail='create interrupted')
            business_binding_manager.unbind(rec.session_id)
            raise
        finally:
            manager.unpin(rec.session_id)
        return JSONResponse(_envelope(
            rid, 'ACCEPTED',
            session={'sessionId': rec.session_id, 'configVersion': config_version,
                     'runtimeSource': _runtime_source(manager.get(rec.session_id))},
            turn=result.get('turn'),
        ))

    async def _restore_session(sid, owner, existing, config):
        managed_model = java_model_resolution and config is not None

        async with worker_lifecycle_lock:
            await _reap_workers()

        if existing is not None and not managed_model:
            _assert_runtime_binding(existing)
        def reserve_resume():
            worker_breaker.check_available()
            return manager.open_for_resume(sid, owner=owner, pin=True)

        rec = await admission.reserve(reserve_resume)

        with workers_lock:
            had_worker = rec.worker_pid is not None and sid in workers
        try:
            if managed_model and not had_worker:
                rec.extra['javaModelConfig'] = True
                _bind_runtime(rec, 'deepseek-official', config)
            await _open_worker(rec, config, 'resume')
        except (UpstreamFailed, Conflict, NotFound, CircuitOpen) as exc:
            mapped = _worker_op_error(exc) if isinstance(exc, WorkerOpError) else exc
            if isinstance(exc, WorkerOpError) and isinstance(mapped, Conflict):
                manager.close(sid)
            elif not had_worker:
                manager.record_worker_lost(sid, detail=str(exc))
            if mapped is exc:
                raise
            raise mapped from exc
        except BaseException:
            if not had_worker:
                manager.record_worker_lost(sid, detail='resume interrupted')
            raise
        finally:
            manager.unpin(sid)
        return rec

    @app.post("/agent/v1/sessions/{sid}/resume")
    async def resume_session(sid: str, request: Request) -> JSONResponse:
        body = await request.json()
        rid = str(body.get("requestId") or _new_rid())
        config = await asyncio.to_thread(_authorize_session, sid, request, body, True)
        existing = manager.get(sid)
        owner = access.owner if existing and existing.extra.get("mode") == "deepseek-official" else str((body.get("requester") or {}).get("owner") or (body.get("identity") or {}).get("subjectRef") or "anonymous")
        try:
            rec = await _restore_session(sid, owner, existing, config)
        except (NotFound, UpstreamFailed, Conflict, CapacityExhausted, CircuitOpen) as exc:
            return _err_response(rid, exc)
        return JSONResponse(_envelope(
            rid, 'ACCEPTED', session={'sessionId': sid, 'configVersion': rec.config_version,
                                      'runtimeSource': _runtime_source(manager.get(sid))},
        ))

    MAX_ATTACHMENT_BYTES = 100 * 1024 * 1024
    ATTACHMENTS_ROOT = Path(
        os.environ.get("STUDYPILOT_AGENT_ATTACHMENTS_DIR")
        or (Path(__file__).resolve().parents[2] / ".runtime" / "attachments")
    )
    SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
    IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
    TEXT_EXTS = {
        ".txt", ".md", ".markdown", ".java", ".py", ".ts", ".tsx", ".js", ".jsx",
        ".vue", ".json", ".xml", ".yml", ".yaml", ".sql", ".csv", ".log", ".html",
        ".css", ".sh", ".properties", ".conf", ".ini", ".toml", ".c", ".cpp", ".h",
        ".hpp", ".go", ".rs", ".kt", ".gradle",
    }

    def _safe_id(value: str, label: str) -> str:
        if not SAFE_ID_RE.match(value or ""):
            raise HTTPException(status_code=400, detail=f"invalid {label}")
        return value

    def _sanitize_filename(raw_name: str) -> str:
        decoded = urllib.parse.unquote(raw_name or "").strip()
        base = Path(decoded.replace("\\", "/")).name
        cleaned = re.sub(r"[\x00-\x1f/\\<>:\"|?*]", "_", base).strip(" .")
        return (cleaned or "attachment")[:180]

    def _format_bytes(size: int) -> str:
        if size < 1024:
            return f"{size} B"
        if size < 1024 * 1024:
            return f"{size / 1024:.1f} KB"
        return f"{size / (1024 * 1024):.1f} MB"

    def _build_llm_image_sidecar(raw_path: Path, content_type: str, sidecar_path: Path) -> None:
        max_raw_bytes = 4 * 1024 * 1024
        mime = content_type if content_type.startswith("image/") else "image/png"
        data: bytes | None = None
        if raw_path.stat().st_size <= max_raw_bytes and mime in {"image/png", "image/jpeg", "image/webp", "image/gif"}:
            data = raw_path.read_bytes()
        elif Path("/usr/bin/sips").exists():
            with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tmp:
                tmp_path = Path(tmp.name)
            try:
                proc = subprocess.run(
                    ["/usr/bin/sips", "-Z", "1600", "-s", "format", "jpeg", "-s", "formatOptions", "82", str(raw_path), "--out", str(tmp_path)],
                    capture_output=True,
                    timeout=20,
                    check=False,
                )
                if proc.returncode == 0 and tmp_path.exists() and tmp_path.stat().st_size > 0:
                    data = tmp_path.read_bytes()
                    mime = "image/jpeg"
            finally:
                tmp_path.unlink(missing_ok=True)
        if data is None and raw_path.stat().st_size <= 15 * 1024 * 1024:
            data = raw_path.read_bytes()
        if data is None:
            return
        b64 = base64.b64encode(data).decode("ascii")
        sidecar_path.write_text(
            json.dumps({"dataUrl": f"data:{mime};base64,{b64}", "contentType": mime}, ensure_ascii=False),
            encoding="utf-8",
        )

    def _extract_text_preview(raw_path: Path, content_type: str, ext: str) -> str | None:
        if not (content_type.startswith("text/") or ext in TEXT_EXTS):
            return None
        try:
            with raw_path.open("rb") as fh:
                chunk = fh.read(256 * 1024)
            text = chunk.decode("utf-8", errors="replace").strip()
            if not text:
                return None
            if len(text) > 16000:
                return text[:16000] + "\n... (内容过长已截断)"
            return text
        except OSError:
            return None

    @app.post("/agent/v1/sessions/{sid}/attachments")
    async def upload_attachment(sid: str, request: Request) -> JSONResponse:
        rid = _new_rid()
        await asyncio.to_thread(_authorize_session, sid, request, {})
        safe_sid = _safe_id(sid, "sessionId")
        rec = manager.get(sid)
        if rec is None:
            return _err_response(rid, NotFound(f"unknown session {sid}"))

        content_length_raw = request.headers.get("content-length")
        if content_length_raw:
            try:
                if int(content_length_raw) > MAX_ATTACHMENT_BYTES:
                    return JSONResponse(
                        _envelope(rid, "REJECTED", error={"code": "PAYLOAD_TOO_LARGE", "message": "单个文件不能超过 100MB"}),
                        status_code=413,
                    )
            except ValueError:
                pass

        raw_name = request.query_params.get("filename") or request.headers.get("x-attachment-filename") or "attachment"
        filename = _sanitize_filename(raw_name)
        ext = Path(filename).suffix.lower()
        raw_ct = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
        guessed_ct, _ = mimetypes.guess_type(filename)
        content_type = raw_ct if raw_ct and raw_ct != "application/octet-stream" else (guessed_ct or "application/octet-stream")
        is_image = content_type.startswith("image/") or ext in IMAGE_EXTS
        if is_image and not content_type.startswith("image/"):
            content_type = guessed_ct or "image/png"

        attachment_id = f"att_{secrets.token_hex(12)}"
        session_dir = ATTACHMENTS_ROOT / safe_sid
        session_dir.mkdir(parents=True, exist_ok=True)
        stored_name = f"{attachment_id}__{filename}"
        file_path = session_dir / stored_name

        total_bytes = 0
        try:
            with file_path.open("wb") as out_fh:
                async for chunk in request.stream():
                    if not chunk:
                        continue
                    total_bytes += len(chunk)
                    if total_bytes > MAX_ATTACHMENT_BYTES:
                        raise ValueError("PAYLOAD_TOO_LARGE")
                    out_fh.write(chunk)
        except ValueError as exc:
            file_path.unlink(missing_ok=True)
            if str(exc) == "PAYLOAD_TOO_LARGE":
                return JSONResponse(
                    _envelope(rid, "REJECTED", error={"code": "PAYLOAD_TOO_LARGE", "message": "单个文件不能超过 100MB"}),
                    status_code=413,
                )
            raise

        if total_bytes == 0:
            file_path.unlink(missing_ok=True)
            return JSONResponse(
                _envelope(rid, "REJECTED", error={"code": "INVALID_REQUEST", "message": "不能上传空文件"}),
                status_code=400,
            )

        extracted_text = None
        if is_image:
            _build_llm_image_sidecar(file_path, content_type, session_dir / f"{attachment_id}.llm.json")
        else:
            extracted_text = _extract_text_preview(file_path, content_type, ext)

        meta = {
            "attachmentId": attachment_id,
            "filename": filename,
            "contentType": content_type,
            "sizeBytes": total_bytes,
            "isImage": is_image,
            "storedName": stored_name,
            "extractedText": extracted_text,
        }
        (session_dir / f"{attachment_id}.meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")

        return JSONResponse({
            **_envelope(rid, "ACCEPTED"),
            "attachment": {
                "attachmentId": attachment_id,
                "filename": filename,
                "contentType": content_type,
                "sizeBytes": total_bytes,
                "isImage": is_image,
                "previewUrl": f"/agent/v1/sessions/{safe_sid}/attachments/{attachment_id}",
            },
        })

    @app.get("/agent/v1/sessions/{sid}/attachments/{attachment_id}")
    async def get_attachment(sid: str, attachment_id: str, request: Request) -> FileResponse:
        await asyncio.to_thread(_authorize_session, sid, request)
        safe_sid = _safe_id(sid, "sessionId")
        safe_att = _safe_id(attachment_id, "attachmentId")
        session_dir = ATTACHMENTS_ROOT / safe_sid
        meta_path = session_dir / f"{safe_att}.meta.json"
        if not meta_path.exists():
            raise HTTPException(status_code=404, detail="attachment not found")
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        file_path = session_dir / str(meta["storedName"])
        if not file_path.exists():
            raise HTTPException(status_code=404, detail="attachment file missing")
        return FileResponse(path=file_path, media_type=meta.get("contentType") or "application/octet-stream", filename=meta.get("filename"))

    @app.post("/agent/v1/sessions/{sid}/prompt")
    async def prompt(sid: str, request: Request) -> JSONResponse:
        body = await request.json()
        rid = str(body.get("requestId") or _new_rid())
        config = await asyncio.to_thread(_authorize_session, sid, request, body, True)
        prompt_payload = body.get("prompt") or {}
        message_id = str(prompt_payload.get("messageId") or "")
        content = str(prompt_payload.get("content") or "")
        raw_attachments = prompt_payload.get("attachments") or []
        if not message_id or (not content.strip() and not raw_attachments):
            return JSONResponse(_envelope(rid, "REJECTED", error={"code": "INVALID_REQUEST", "message": "prompt.messageId and prompt.content or attachments are required"}), status_code=400)

        display_content = content.strip() if content.strip() else "请查看我上传的附件。"
        worker_parts = [display_content]
        if isinstance(raw_attachments, list) and raw_attachments:
            safe_sid = _safe_id(sid, "sessionId")
            session_dir = ATTACHMENTS_ROOT / safe_sid
            for item in raw_attachments:
                if not isinstance(item, dict):
                    continue
                att_id = str(item.get("attachmentId") or "")
                if not SAFE_ID_RE.match(att_id):
                    continue
                meta_path = session_dir / f"{att_id}.meta.json"
                if not meta_path.exists():
                    continue
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                fname = meta.get("filename") or "attachment"
                fsize = _format_bytes(int(meta.get("sizeBytes") or 0))
                if meta.get("isImage"):
                    worker_parts.append(f"[图片附件: {fname} ({fsize})] [[SP_IMG:{safe_sid}/{att_id}]]")
                elif meta.get("extractedText"):
                    worker_parts.append(f"[文件附件: {fname} ({fsize})]\n```\n{meta['extractedText']}\n```")
                else:
                    worker_parts.append(f"[文件附件: {fname} ({fsize}, {meta.get('contentType', 'binary')})，二进制文件已保存]")
        worker_content = "\n\n".join(worker_parts)
        try:
            clean_context = _sanitize_client_context(
                body.get("clientContext") if "clientContext" in body else prompt_payload.get("clientContext")
            )
        except ValueError as exc:
            return JSONResponse(_envelope(rid, "REJECTED", error={"code": "INVALID_REQUEST", "message": str(exc)}), status_code=400)
        rec = manager.get(sid)
        if rec is None:
            return _err_response(rid, NotFound(f"unknown session {sid}"))
        if rec.status == "LOST":
            if not rec.extra.get('suspendedReason') or rec.stopped:
                return _err_response(rid, UpstreamFailed(f"session {sid} worker is not running; call resume to restart it"))
            try:
                rec = await _restore_session(sid, rec.owner, rec, config)
            except (NotFound, UpstreamFailed, Conflict, CapacityExhausted, CircuitOpen) as exc:
                return _err_response(rid, exc)
        if rec.stopped or rec.status in ("CANCELLING", "CLOSED"):
            return _err_response(rid, CancelBlocked(f"session {sid} is stopped; new prompts rejected (call resume to continue)"))

        anchor_sequence = manager.snapshot(sid)["lastSequence"]
        manager.protect(sid)
        with workers_lock:
            inflight_prompts[sid] = inflight_prompts.get(sid, 0) + 1
        try:
            result = await _finish_thread(_call_worker, sid, "prompt", {
                "sessionId": sid,
                "messageId": message_id,
                "content": worker_content,
                **({"clientContext": clean_context} if clean_context is not None else {}),
            })
        except WorkerOpError as exc:
            if exc.op_code == "INVALID_REQUEST":
                return JSONResponse(_envelope(rid, "REJECTED", error={"code": "INVALID_REQUEST", "message": str(exc)}), status_code=400)
            mapped = _worker_op_error(exc)
            if isinstance(mapped, WorkerOpError):
                return _err_response(rid, exc)
            return _err_response(rid, mapped)
        except (UpstreamFailed, NotFound) as exc:
            return _err_response(rid, exc)
        finally:
            manager.unpin(sid)
            with workers_lock:
                remaining = inflight_prompts.get(sid, 1) - 1
                if remaining:
                    inflight_prompts[sid] = remaining
                else:
                    inflight_prompts.pop(sid, None)
        status = str(result.get("status") or "ACCEPTED")
        turn = result.get("turn")
        if status == "NO_OP":
            return JSONResponse(_envelope(rid, "NO_OP", session={"sessionId": sid}))
        turn_id = (turn or {}).get("turnId") if isinstance(turn, dict) else None
        manager.record_user_message(
            sid,
            message_id=message_id,
            content=display_content,
            turn_id=turn_id,
            kind="prompt",
            client_context=clean_context,
            after_sequence=anchor_sequence,
        )
        manager.mark_running(sid, turn_id=turn_id)
        return JSONResponse(_envelope(rid, "ACCEPTED", session={"sessionId": sid}, turn=turn))

    @app.post("/agent/v1/sessions/{sid}/steer")
    async def steer(sid: str, request: Request) -> JSONResponse:
        body = await request.json()
        rid = str(body.get("requestId") or _new_rid())
        await asyncio.to_thread(_authorize_session, sid, request, body, True)
        steer_payload = body.get("steer") if isinstance(body.get("steer"), dict) else body
        content = str(steer_payload.get("content") or "").strip()
        if not content:
            return JSONResponse(_envelope(rid, "REJECTED", error={"code": "INVALID_REQUEST", "message": "steer.content is required"}), status_code=400)
        try:
            clean_context = _sanitize_client_context(
                body.get("clientContext") if "clientContext" in body else steer_payload.get("clientContext")
            )
        except ValueError as exc:
            return JSONResponse(_envelope(rid, "REJECTED", error={"code": "INVALID_REQUEST", "message": str(exc)}), status_code=400)
        rec = manager.get(sid)
        if rec is None:
            return _err_response(rid, NotFound(f"unknown session {sid}"))
        if rec.status == "LOST":
            return _err_response(rid, UpstreamFailed(f"session {sid} worker is not running; call resume to restart it"))
        if rec.stopped or rec.status in ("CANCELLING", "CLOSED"):
            return _err_response(rid, CancelBlocked(f"session {sid} is stopped or closed; steer rejected"))
        anchor_sequence = manager.snapshot(sid)["lastSequence"]
        try:
            result = await _finish_thread(_call_worker, sid, "steer", {
                "sessionId": sid,
                "content": content,
                **({"clientContext": clean_context} if clean_context is not None else {}),
            })
        except WorkerOpError as exc:
            if exc.op_code == "INVALID_REQUEST":
                return JSONResponse(_envelope(rid, "REJECTED", error={"code": "INVALID_REQUEST", "message": str(exc)}), status_code=400)
            mapped = _worker_op_error(exc)
            if isinstance(mapped, WorkerOpError):
                return _err_response(rid, exc)
            return _err_response(rid, mapped)
        except (UpstreamFailed, NotFound) as exc:
            return _err_response(rid, exc)
        turn = result.get("turn")
        turn_id = (turn or {}).get("turnId") if isinstance(turn, dict) else rec.active_turn_id
        msg_id = str(steer_payload.get("messageId") or f"steer-{secrets.token_hex(6)}")
        manager.record_user_message(
            sid,
            message_id=msg_id,
            content=content,
            turn_id=turn_id,
            kind="steer",
            client_context=clean_context,
            after_sequence=anchor_sequence,
        )
        return JSONResponse(_envelope(rid, "ACCEPTED", session={"sessionId": sid}, turn=turn))

    @app.post("/agent/v1/sessions/{sid}/respond")
    async def respond(sid: str, request: Request) -> JSONResponse:
        body = await request.json()
        rid = str(body.get("requestId") or _new_rid())
        await asyncio.to_thread(_authorize_session, sid, request, body, True)
        resp_payload = body.get("respondTo") if isinstance(body.get("respondTo"), dict) else body
        rec = manager.get(sid)
        if rec is None:
            return _err_response(rid, NotFound(f"unknown session {sid}"))
        if rec.status == "LOST":
            return _err_response(rid, UpstreamFailed(f"session {sid} worker is not running; call resume to restart it"))
        anchor_sequence = manager.snapshot(sid)["lastSequence"]
        try:
            params: dict[str, Any] = {"sessionId": sid}
            for key in ("interactionId", "kind", "questionId", "answer", "actionId", "expectedVersion", "decision", "confirmed"):
                if key in resp_payload:
                    params[key] = resp_payload[key]
            result = await _finish_thread(_call_worker, sid, "respond", params)
        except WorkerOpError as exc:
            if exc.op_code == "ALREADY_SETTLED":
                return JSONResponse(_envelope(rid, "REJECTED", error={"code": "ALREADY_SETTLED", "message": str(exc)}), status_code=409)
            if exc.op_code == "CAPABILITY_DENIED":
                return JSONResponse(_envelope(rid, "REJECTED", error={"code": "CAPABILITY_DENIED", "message": str(exc)}), status_code=403)
            if exc.op_code == "INVALID_REQUEST":
                return JSONResponse(_envelope(rid, "REJECTED", error={"code": "INVALID_REQUEST", "message": str(exc)}), status_code=400)
            if exc.op_code == "NOT_FOUND":
                return JSONResponse(_envelope(rid, "REJECTED", error={"code": "NOT_FOUND", "message": str(exc)}), status_code=404)
            return _err_response(rid, exc)
        except (UpstreamFailed, NotFound) as exc:
            return _err_response(rid, exc)
        if resp_payload.get("kind") == "question":
            answer = resp_payload.get("answer")
            content = ", ".join(answer) if isinstance(answer, list) else str(answer or "")
            manager.record_user_message(
                sid, message_id=f"answer-{resp_payload['interactionId']}", content=content,
                turn_id=rec.active_turn_id, kind="answer", after_sequence=anchor_sequence,
            )
        with manager._lock:
            current = manager.get(sid)
            if current:
                current.extra["pendingInteraction"] = None
                current.updated_at = _now_iso()
                manager._write_state(current)
        return JSONResponse(_envelope(rid, "ACCEPTED", session={"sessionId": sid}, turn=result.get("turn")))

    @app.post("/agent/v1/sessions/{sid}/stop")
    async def stop(sid: str, request: Request) -> JSONResponse:
        body = await request.json()
        await asyncio.to_thread(_authorize_session, sid, request, body)
        rid = str(body.get("requestId") or _new_rid())
        rec = manager.get(sid)
        if rec is None:
            return _err_response(rid, NotFound(f"unknown session {sid}"))
        if rec.status == "CLOSED":
            return JSONResponse(_envelope(rid, "NO_OP", session={"sessionId": sid}))
        # 真实 Stop：必须验证 worker 存活并由控制插件确认 cancel；若 worker 已死，拒绝假成功
        with workers_lock:
            prompt_was_inflight = inflight_prompts.get(sid, 0) > 0
        try:
            before_sequence = manager.snapshot(sid)["lastSequence"]
            cancelled = await _finish_thread(_call_worker, sid, "cancel", {"sessionId": sid})
        except WorkerOpError as exc:
            mapped = _worker_op_error(exc)
            if isinstance(mapped, WorkerOpError):
                return _err_response(rid, exc)
            return _err_response(rid, mapped)
        except (UpstreamFailed, NotFound) as exc:
            return _err_response(rid, exc)
        with manager._lock:
            current = manager.get(sid)
            terminal_observed = any(row["type"] == "TURN_FINISHED"
                                    for row in manager.read_events(sid, before_sequence + 1))
            if current and (current.status == "RUNNING" or (
                    current.status == "READY" and prompt_was_inflight
                    and cancelled.get("status") != "NO_OP"
                    and not terminal_observed)):
                # A prompt RPC can still be awaiting its ACK while state is READY.
                # Fence that late ACK, but let an observed terminal win the race.
                manager.stop(sid, reason=str(body.get("reason") or "user"))
        snapshot = manager.snapshot(sid)
        return JSONResponse(_envelope(rid, "ACCEPTED", session={"sessionId": sid, "status": snapshot["status"]}))

    @app.post("/agent/v1/sessions/{sid}/close")
    async def close(sid: str, request: Request) -> JSONResponse:
        body = await request.json()
        await asyncio.to_thread(_authorize_session, sid, request, body)
        rid = str(body.get("requestId") or _new_rid())
        rec = manager.get(sid)
        if rec is None:
            return JSONResponse(_envelope(rid, "ACCEPTED"))  # 幂等：未知会话视为已关
        if rec.status == "CLOSED":
            return JSONResponse(_envelope(rid, "NO_OP", session={"sessionId": sid}))
        try:
            manager.pin(sid)
        except Conflict as exc:
            return _err_response(rid, exc)
        try:
            with workers_lock:
                worker = workers.pop(sid, None)
            status = 'ACCEPTED'
            if worker is not None and worker.is_alive():
                try:
                    result = await _finish_thread(worker.call, 'close', {'sessionId': sid})
                    if result.get('status') == 'NO_OP':
                        status = 'NO_OP'
                finally:
                    await _finish_thread(worker.shutdown)
            return JSONResponse(_envelope(rid, status, session={'sessionId': sid}))
        except (UpstreamFailed, NotFound) as exc:
            return _err_response(rid, exc)
        finally:
            manager.close(sid)
            business_binding_manager.unbind(sid)
            manager.unpin(sid)

    def _action_binding(sid: str, action_id: str, request: Request):
        rec = manager.get(sid)
        if (task_actions is None or rec is None or rec.extra.get("mode") != action_mode
                or rec.extra.get("businessSource") != "java-real"
                or not rec.extra.get("businessOwner") or not ACTION_ID.fullmatch(action_id)):
            raise HTTPException(404, "任务操作不存在")
        _authorize_session(sid, request)
        if not any(row.get("type") == "PROGRESS" and row.get("payload", {}).get("stage") == "task-action"
                   and row.get("eventId") == "m4-preview:" + action_id
                   for row in manager.read_events(sid, 1)):
            raise HTTPException(404, "任务操作不存在")
        binding = business_binding_manager.get(sid)
        if binding is None or binding.owner_id != rec.extra["businessOwner"]:
            raise HTTPException(401, "缺少有效业务身份")
        return binding

    def _persist_task_action_status(sid: str, action_id: str, action: dict) -> None:
        _on_worker_event(sid, {
            "eventId": f"m4-status:{action_id}:{action['status']}",
            "type": "PROGRESS",
            "payload": {"stage": "task-action", "action": action},
        })

    @app.get("/agent/v1/sessions/{sid}/task-actions/{action_id}")
    async def task_action_status(sid: str, action_id: str, request: Request):
        binding = await asyncio.to_thread(_action_binding, sid, action_id, request)
        try:
            action = await asyncio.to_thread(task_actions.read, binding.token, action_id)
            if action["status"] != "WAITING_CONFIRMATION":
                _persist_task_action_status(sid, action_id, action)
            return action
        except BusinessClientError as exc:
            raise HTTPException(502, "暂时无法查询操作结果") from exc

    @app.post("/agent/v1/sessions/{sid}/task-actions/{action_id}/{decision}")
    async def task_action_decision(sid: str, action_id: str, decision: str, request: Request):
        if decision not in ("confirm", "reject"):
            raise HTTPException(404, "操作不存在")
        binding = await asyncio.to_thread(_action_binding, sid, action_id, request)
        try:
            action = await asyncio.to_thread(task_actions.decide, binding.token, action_id, decision)
            _persist_task_action_status(sid, action_id, action)
            return action
        except BusinessClientError as exc:
            raise HTTPException(502, "决定结果待核对，请查询操作状态") from exc

    @app.get("/agent/v1/sessions/{sid}/snapshot")
    async def snapshot(sid: str, request: Request) -> JSONResponse:
        await asyncio.to_thread(_authorize_session, sid, request)
        with workers_lock:
            worker = workers.get(sid)
        if worker is not None:
            manager.sync_worker_state(sid, worker.is_alive())
        try:
            snap = manager.snapshot(sid)
        except NotFound as exc:
            raise HTTPException(404, str(exc)) from exc
        snap["runtimeSource"] = _runtime_source(manager.get(sid))
        return JSONResponse(snap)

    @app.get("/agent/v1/sessions/{sid}/events/range")
    async def events_range(sid: str, request: Request, frm: int = 1, to: int | None = None) -> JSONResponse:
        """REST 事件区间（证据/快照恢复用）；from=1 表示首条。"""
        await asyncio.to_thread(_authorize_session, sid, request)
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
    async def events(sid: str, request: Request, subscribeFrom: int = 0) -> StreamingResponse:
        await asyncio.to_thread(_authorize_session, sid, request)
        sse_token = ""
        sse_peer = request.client.host if request.client else ""
        sse_origin = request.headers.get("origin", "")
        sse_host = request.headers.get("host", "")
        if pairing_enabled:
            auth_header = request.headers.get("authorization", "")
            if auth_header.startswith("Bearer "):
                sse_token = auth_header[7:].strip()
        try:
            initial = manager.read_events(sid, subscribe_from=subscribeFrom, wait_for_future=True, limit=manager.queue_limit)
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
            for tick in range(1800):  # ~3 分钟 SSE 存活窗口
                await asyncio.sleep(0.1)
                rec = manager.get(sid)
                if rec and rec.extra.get("businessOwner") and tick % 100 == 0:
                    try:
                        identity = await asyncio.to_thread(_business_identity, request)
                    except (HTTPException, CircuitOpen):
                        return
                    if identity["ownerId"] != rec.extra["businessOwner"]:
                        return
                if rec and rec.extra.get("mode") == "deepseek-official":
                    if not rec.extra.get("javaModelConfig") and not _resolve_effective_model_config(None)["configured"]:
                        return
                    if access.access_mode == "local-direct":
                        pass
                    elif pairing_enabled:
                        if not pairing_manager or not pairing_manager.validate_bearer(sse_token, sse_origin, sse_host, sse_peer):
                            return
                    elif authorization_revoked:
                        return
                try:
                    tail = manager.read_events(sid, subscribe_from=last_seq + 1, limit=manager.queue_limit)
                except (SequenceExpired, NotFound):
                    tail = []
                for e in tail:
                    last_seq = e["sequence"]
                    yield f"data: {json.dumps(e, ensure_ascii=False)}\n\n".encode()
            yield f'data: {json.dumps({"type": "keepalive"}, ensure_ascii=False)}\n\n'.encode()

        try:
            sse_capacity.acquire(sid)
        except CapacityExhausted as exc:
            return _err_response(_new_rid(), exc)
        return LimitedEventStream(gen(), sse_capacity, sid)

    return app
