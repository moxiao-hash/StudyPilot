"""M1-Z1 Python → TS 控制插件的真实 worker 通道（R-Z1 整改）。

每个业务 session 一个隔离的真实 dsh 进程（完整 sdk 派生 profile：
@deepseek-ai/dsh-base + @deepseek-ai/dsh-sdk-app + @studypilot/m1-control
+ DeepSeek 固定 mock provider），通过本目录的 worker_driver.mjs 以
NDJSON stdio 协议转发 H01 操作。Python 不创建第二个 AgentHandle；
唯一控制路径是被接受的控制插件 `ctx.studyPilotControl`。

启动与失败可观察：
- 派生前校验锁定 Harness HEAD 与插件工作树 HEAD（不匹配 → UpstreamFailed）；
- worker `ready` 消息携带版本信息，超时未就绪 → UpstreamFailed；
- 操作超时 / 进程死亡 / 错误响应都显式失败，绝不伪成功。
"""
from __future__ import annotations

import json
import secrets
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable

from app.runtime.errors import CircuitOpen, UpstreamFailed

LOCKED_HARNESS_COMMIT = "ddefc45fbc7f8e46dd73185e68295696d1297887"
# M3 candidate assembly: exact plugin pin; acceptance evidence must be collected for this version.
ACCEPTED_PLUGIN_COMMIT = "edc94ffa3f1d6a4b3357d25f764320a956dfe11f"
DRIVER_RELATIVE = "app/integration/worker_driver.mjs"


def _git_head(repo: str) -> str:
    repo_path = Path(repo)
    manifest = repo_path / ".studypilot-release-commit"
    if not (repo_path / ".git").exists() and manifest.is_file():
        return manifest.read_text(encoding="utf-8").strip()
    try:
        out = subprocess.run(
            ["git", "-C", repo, "rev-parse", "HEAD"],
            capture_output=True, text=True, timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise UpstreamFailed(f"cannot read git HEAD of {repo}: {exc}") from exc
    if out.returncode != 0:
        raise UpstreamFailed(f"git rev-parse failed for {repo}: {out.stderr.strip()}")
    return out.stdout.strip()


def verify_upstream(harness_root: str, plugin_worktree: str) -> dict:
    """派生前校验两个固定上游提交；失败显式报告，不启动 worker。"""
    harness_head = _git_head(harness_root)
    if harness_head != LOCKED_HARNESS_COMMIT:
        raise UpstreamFailed(
            f"harness HEAD {harness_head} != locked {LOCKED_HARNESS_COMMIT} at {harness_root}"
        )
    plugin_head = _git_head(plugin_worktree)
    if plugin_head != ACCEPTED_PLUGIN_COMMIT:
        raise UpstreamFailed(
            f"control plugin HEAD {plugin_head} != accepted {ACCEPTED_PLUGIN_COMMIT} at {plugin_worktree}"
        )
    return {"harnessCommit": harness_head, "pluginCommit": plugin_head}


def build_worker_command(
    session_id: str,
    runtime_root: Path,
    harness_root: str,
    plugin_worktree: str,
    mock_requests: str,
    api_key: str | None = None,
    mode: str = "offline-mock",
    base_url: str | None = None,
    business_source: str = "synthetic-fixture",
    task_action_fixture: bool = False,
    official_task_preview: bool = False,
    provider_config: dict | None = None,
) -> tuple[list[str], dict[str, str]]:
    """组装真实 dsh CLI 启动命令与环境（环境白名单清洗，杜绝宿主机密钥泄漏）。"""
    import os

    if official_task_preview and (mode != "deepseek-official" or business_source != "java-real"):
        raise UpstreamFailed("official task preview requires an official Java-bound session")
    verify_upstream(harness_root, plugin_worktree)
    if business_source not in ("java-real", "synthetic-fixture"):
        raise UpstreamFailed(f"untrusted businessSource: {business_source}")

    plugin_dir = Path(plugin_worktree) / "agent-plugins" / "studypilot"
    if not (plugin_dir / "package.json").exists():
        raise UpstreamFailed(f"control plugin package missing at {plugin_dir}")
    if not (plugin_dir / "cordis.patch.yml").exists():
        raise UpstreamFailed(f"reviewed sdk-derived plugin bundle patch missing at {plugin_dir}")
    if mode != "deepseek-official" and not (plugin_dir / "tests" / "fixtures" / "mock-provider.ts").exists():
        raise UpstreamFailed(f"fixed mock provider fixture missing at {plugin_dir}")
    driver = Path(__file__).resolve().parent / "worker_driver.mjs"
    if not driver.exists():
        raise UpstreamFailed(f"worker driver missing at {driver}")
    cli = Path(harness_root) / "apps" / "cli" / "lib" / "bin.js"
    if not cli.exists():
        raise UpstreamFailed(f"locked harness CLI missing at {cli}")

    rt = runtime_root / session_id
    home = rt / "home"
    profile_dir = home / "profiles" / "m1z1"
    workspace = rt / "workspace"
    projections = rt / "projections"
    for d in (profile_dir, workspace, projections):
        d.mkdir(parents=True, exist_ok=True)

    (profile_dir / "package.json").write_text(json.dumps({
        "name": "dsh-profile-m1z1",
        "private": True,
        "dsh": {"profile": {"bundles": [
            "@deepseek-ai/dsh-base",
            "@deepseek-ai/dsh-sdk-app",
            "@studypilot/m1-control",
        ]}},
    }, indent=1) + "\n")

    link_dir = profile_dir / "node_modules" / "@studypilot"
    link_dir.mkdir(parents=True, exist_ok=True)
    link = link_dir / "m1-control"
    if link.is_symlink() or link.exists():
        link.unlink()
    link.symlink_to(plugin_dir, target_is_directory=True)

    endpoint = "https://api.deepseek.com"
    official_model = "deepseek-flash"
    official_max_tokens = 2048
    official_context_window = 128000
    official_reasoning = "off"
    official_thinking = "disabled"
    custom_provider = False
    if mode == "deepseek-official":
        from urllib.parse import urlsplit
        if provider_config and base_url is None:
            custom_provider = True
            endpoint = str(provider_config.get("baseUrl") or "https://api.deepseek.com").strip().rstrip("/")
            if endpoint.endswith("/chat/completions"):
                endpoint = endpoint[:-len("/chat/completions")].rstrip("/")
            official_model = str(provider_config.get("model") or "deepseek-chat").strip()
            official_max_tokens = int(provider_config.get("maxTokens") or 4096)
            official_context_window = int(provider_config.get("contextWindow") or 128000)
            official_reasoning = str(provider_config.get("reasoningEffort") or "off").strip()
            if official_reasoning == "medium":
                official_reasoning = "high"
            official_thinking = "enabled" if official_reasoning != "off" else "disabled"
        else:
            endpoint = base_url or "https://api.deepseek.com"
        parsed = urlsplit(endpoint)
        is_https = parsed.scheme == "https" and bool(parsed.netloc) and not parsed.query and not parsed.fragment and not parsed.username and not parsed.password
        is_loopback_wire = (
            parsed.scheme == "http" and parsed.hostname in ("127.0.0.1", "::1")
            and parsed.port and parsed.path in ("", "/") and not parsed.query
            and not parsed.fragment and not parsed.username and not parsed.password
        )
        if not ((is_https and (custom_provider or endpoint == "https://api.deepseek.com")) or is_loopback_wire):
            raise UpstreamFailed("official target must be fixed official URL or explicit offline loopback wire")
        endpoint = endpoint.rstrip("/")

    def _trusted_profile_patch() -> str:
        """M2-Z3: sdk-derived bundle overlay.

        The accepted M2-D1 plugin ships its own layered cordis.patch.yml (base →
        sdk-app → @studypilot/m1-control). The Python-generated profile patch is a
        LATER overlay: it whole-row replaces `studypilot-control` with the trusted
        businessSource and inserts evidence-only mock provider + real worker driver.
        Both the control plugin config and the driver's late-bound service must
        carry the SAME explicit source; the plugin fails closed on conflict.
        """
        header = "# M2-Z3 trusted generated profile overlay (reviewed sdk-derived M2-D1 bundle).\n"
        control = (
            "- id: studypilot-control\n"
            "  config:\n"
            f"    provider: {'deepseek-official' if mode == 'deepseek-official' else 'mock'}\n"
            f"    model: {official_model if mode == 'deepseek-official' else 'mock-m1'}\n"
            f"    maxTokens: {official_max_tokens if mode == 'deepseek-official' else 4096}\n"
            f"    businessSource: {business_source}\n"
        )
        rows = ["- insert:\n"]
        if mode == "deepseek-official":
            rows.append("    - id: studypilot-worker-driver\n"
                        f"      name: '{driver}'\n"
                        "      config:\n"
                        f"        transport: {'fake-wire' if base_url is not None else 'official'}\n"
                        "        provider: deepseek-official\n"
                        f"        model: '{official_model}'\n"
                        f"        businessSource: {business_source}\n"
                        + (f"        customProvider: true\n        endpoint: '{endpoint}'\n" if custom_provider else "")
                        + ("        officialTaskPreview: true\n" if official_task_preview else ""))
        else:
            base_mock = plugin_dir / "tests/fixtures/mock-provider.ts"
            fixture_mock = driver.parents[2] / "tests/integration/m4_fixture_provider.mjs"
            rows.append("    - id: studypilot-mock-provider\n"
                        f"      name: '{fixture_mock if task_action_fixture else base_mock}'\n"
                        "      config:\n"
                        "        provider: mock\n"
                        "        model: mock-m1\n"
                        f"        requestLog: '{mock_requests}'\n"
                        + (f"        baseMock: '{base_mock}'\n" if task_action_fixture else ""))
            rows.append("    - id: studypilot-worker-driver\n"
                        f"      name: '{driver}'\n"
                        "      config:\n"
                        "        transport: offline-mock\n"
                        "        provider: mock\n"
                        "        model: mock-m1\n"
                        f"        businessSource: {business_source}\n"
                        + ("        taskActionFixture: true\n" if task_action_fixture else ""))
        llm_overlay = ""
        if mode == "deepseek-official":
            # Plugin bundle disables llm-deepseek for its offline evidence profile;
            # the trusted official overlay re-enables the fixed official transport.
            llm_overlay = (
                "- id: llm-deepseek\n  disabled: false\n  config:\n"
                "    protocol: chat-completions\n"
                f"    baseURL: '{endpoint}'\n"
                "    apiKeyEnv: STUDYPILOT_DEEPSEEK_KEY\n"
                f"    thinking: {official_thinking}\n"
                f"    reasoningEffort: {official_reasoning}\n"
                f"    maxTokens: {official_max_tokens}\n"
                + (f"    defaultContextWindow: {official_context_window}\n" if custom_provider else "")
                + "    retryPolicy:\n      mode: normal\n      maxRetries: 0\n\n"
                "- id: agent-default-model\n  config:\n"
                f"    provider: deepseek-official\n    model: '{official_model}'\n\n"
            )
        compaction_overlay = (
            "- id: compaction-basic\n  config:\n"
            f"    maxTokens: {min(official_max_tokens, 4096)}\n    compactionRetries: 0\n    maxOverflowRetries: 1\n"
        ) if mode == "deepseek-official" else ""
        persona_overlay = ""
        if official_task_preview:
            persona = driver.with_name("m5_system_prompt.txt").read_text(encoding="utf-8").strip()
            persona_overlay = (
                "- id: system-prompt\n  config:\n"
                f"    personaPrefix: {json.dumps(persona, ensure_ascii=False)}\n"
            )
        return header + llm_overlay + compaction_overlay + persona_overlay + control + "".join(rows)

    (profile_dir / "cordis.patch.yml").write_text(_trusted_profile_patch())

    node = shutil.which("node")
    if node is None:
        raise UpstreamFailed("node executable not found on PATH")

    # 最小白名单环境变量，绝不展开 **os.environ
    whitelist_vars = [
        "PATH", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR", "TMP", "TEMP",
        "SYSTEMROOT", "WINDIR"
    ]
    env = {k: os.environ[k] for k in whitelist_vars if k in os.environ}
    env.update({
        "DSH_HOME": str(home),
        "DSH_STUDYPILOT_PROJECTION_DIR": str(projections),
        "DSH_TELEMETRY_DISABLED": "1",
        "DEEPSEEK_API_KEY": "",  # 显式空字符串，屏蔽宿主机全局 Key 回退
        "STUDYPILOT_DEEPSEEK_KEY": api_key or "",
        "STUDYPILOT_BUSINESS_SOURCE": business_source,
        "HOME": str(home),
    })
    command = [node]
    if mode == "deepseek-official":
        env.update({
            "STUDYPILOT_OFFICIAL_TRANSPORT": "1",
            "STUDYPILOT_OFFICIAL_SESSION": session_id,
            "STUDYPILOT_OFFICIAL_TASK_PREVIEW": "1" if official_task_preview else "0",
            "STUDYPILOT_OFFICIAL_MODEL": official_model,
            "STUDYPILOT_OFFICIAL_MAX_TOKENS": str(official_max_tokens),
            "STUDYPILOT_OFFICIAL_REASONING_EFFORT": official_reasoning,
        })
        if custom_provider:
            chat_target = endpoint if endpoint.endswith("/chat/completions") else endpoint + "/chat/completions"
            env["STUDYPILOT_OFFICIAL_ENDPOINT"] = chat_target
            env["STUDYPILOT_OFFICIAL_CUSTOM_PROVIDER"] = "1"
        if (base_url is not None and mode == "deepseek-official"):
            env["STUDYPILOT_OFFICIAL_TEST_TARGET"] = endpoint + "/chat/completions"
        command += ["--import", str(driver.parent / "official_transport.mjs")]
    command += [str(cli), "--profile", "m1z1"]
    return command, env


class WorkerOpError(UpstreamFailed):
    """控制插件返回的错误响应；保留插件原始错误码供 API 映射 HTTP 语义。"""

    def __init__(self, op: str, code: str, message: str) -> None:
        super().__init__(f"worker op {op} failed: {code}: {message}")
        self.op_code = code


class ControlWorker:
    """一个业务 session 对应的一个真实 dsh worker 进程（NDJSON stdio 桥）。"""

    def __init__(
        self,
        session_id: str,
        command: list[str],
        env: dict[str, str] | None = None,
        runtime_root: Path | None = None,
        on_event: Callable[[str, dict], None] | None = None,
        op_timeout_seconds: float = 120.0,
        ready_timeout_seconds: float = 120.0,
        budget_manager=None,
        on_request: Callable[[str, dict], None] | None = None,
        business_client=None,
        business_binding_manager=None,
        task_actions=None,
    ) -> None:
        self.session_id = session_id
        self.command = command
        self.env = env
        self.runtime_root = Path(runtime_root) if runtime_root else None
        self.on_event = on_event
        self.op_timeout_seconds = op_timeout_seconds
        self.ready_timeout_seconds = ready_timeout_seconds
        self.budget_manager = budget_manager
        self.on_request = on_request
        self.business_client = business_client
        self.business_binding_manager = business_binding_manager
        self.task_actions = task_actions
        self._task_action_turn = None
        self._request_evidence: dict[str, dict] = {}
        self._budget_reservations: set[str] = set()
        self._stdin_lock = threading.Lock()
        self._business_cache: dict[str, tuple[bool, dict | None, dict | None]] = {}
        self._business_inflight: dict[str, threading.Event] = {}
        self._business_lock = threading.Lock()

        self._proc: subprocess.Popen | None = None
        self._pending: dict[str, threading.Event] = {}
        self._results: dict[str, dict] = {}
        self._lock = threading.Lock()
        self._reader: threading.Thread | None = None
        self._ready = threading.Event()
        self.ready_info: dict = {}
        self._last_error: str = ""

    # ------------------------------------------------------------------ start
    def start(self) -> dict:
        if self._proc is not None and self._proc.poll() is None:
            return self.ready_info
        try:
            self._proc = subprocess.Popen(
                self.command,
                env=self.env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
            )
        except OSError as exc:
            raise UpstreamFailed(f"cannot spawn worker: {exc}") from exc
        self._reader = threading.Thread(target=self._read_stdout, daemon=True)
        self._reader.start()
        # stderr 收集线程：启动失败可观察
        threading.Thread(target=self._drain_stderr, daemon=True).start()

        if not self._ready.wait(timeout=self.ready_timeout_seconds):
            detail = self._last_error or "worker did not become ready"
            self.kill()
            raise UpstreamFailed(f"worker not ready after {self.ready_timeout_seconds}s: {detail}")
        return self.ready_info

    # ------------------------------------------------------------------- io
    def _read_stdout(self) -> None:
        assert self._proc is not None and self._proc.stdout is not None
        for line in self._proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            kind = msg.get("type")
            if kind == "request":
                self._handle_request(msg)
            elif kind == "budget":
                self._handle_budget(msg)
            elif kind == "business_request":
                self._handle_business_request(msg)
            elif kind == "ready":
                self.ready_info = msg
                self._ready.set()
            elif kind == "event":
                projected = msg.get("event") or {}
                if projected.get("type") == "TURN_STARTED":
                    self._task_action_turn = projected.get("turnId")
                elif projected.get("type") == "TURN_FINISHED" and projected.get("turnId") == self._task_action_turn:
                    self._task_action_turn = None
                if self.on_event is not None:
                    try:
                        self.on_event(msg.get("sessionId", ""), msg.get("event") or {})
                    except Exception as exc:
                        # 回调异常不中断读循环，但必须可观察，不得静默丢失
                        self._last_error = f"event callback failed: {exc}"
                        print(f"worker-driver: event callback failed: {exc}", file=sys.stderr)
            elif kind == "response":
                rid = msg.get("requestId")
                with self._lock:
                    self._results[rid] = msg
                    ev = self._pending.pop(rid, None)
                if ev is not None:
                    ev.set()
        # EOF：进程退出
        self._ready.set()

    def _sanitize_error(self, message: str, token: str = "") -> str:
        clean = str(message or "")
        if token and token in clean:
            clean = clean.replace(token, "[REDACTED]")
        return clean[:500]

    def _handle_business_request(self, msg: dict) -> None:
        rid = msg.get("requestId")
        if not rid or not isinstance(rid, str):
            return
        tool_name = msg.get("toolName")
        arguments = msg.get("arguments", {})
        action_turn = self._task_action_turn

        # 首先核验当前会话绑定！若已解绑，严禁返回任何旧缓存或发起调用
        current_binding = (
            self.business_binding_manager.get(self.session_id)
            if self.business_binding_manager
            else None
        )
        if not current_binding:
            self._send_business_response(
                rid,
                ok=False,
                error={"code": "UNAUTHORIZED", "message": "会话未绑定有效的业务登录身份"},
            )
            return

        # 重复 requestId 幂等去重与有界并发
        with self._business_lock:
            if rid in self._business_cache:
                cached_gen, cached_token, cached_payload, (ok, res, err) = self._business_cache[rid]
                if cached_gen == current_binding.generation and cached_token == current_binding.token:
                    if cached_payload != (tool_name, arguments):
                        self._send_business_response(
                            rid,
                            ok=False,
                            error={"code": "INVALID_ARGUMENT", "message": "Conflicting payload for identical requestId"},
                        )
                        return
                    self._send_business_response(rid, ok=ok, result=res, error=err)
                    return
                # 旧 generation 缓存失效（经过了 unbind/rebind 轮换）：立即拒绝，绝不复用旧成功结果
                del self._business_cache[rid]
                self._send_business_response(
                    rid,
                    ok=False,
                    error={"code": "STALE_REQUEST", "message": "请求 ID 属于已解绑的历史生命周期，已失效"},
                )
                return

            if rid in self._business_inflight:
                if len(self._business_inflight[rid]) < 16:
                    self._business_inflight[rid].append(rid)
                return

            if len(self._business_inflight) >= 16:
                self._send_business_response(
                    rid,
                    ok=False,
                    error={"code": "QUEUE_FULL", "message": "Too many concurrent business requests"},
                )
                return

            self._business_inflight[rid] = []

        def _execute():
            from app.integration.business_client import (
                ALLOWED_BUSINESS_TOOLS,
                BusinessClientError,
                DIRECT_CREATE_TOOLS,
                GOVERNED_CRUD_TOOLS,
            )

            token = current_binding.token
            bound_gen = current_binding.generation
            is_governed_preview = bool(self.task_actions is not None and tool_name in GOVERNED_CRUD_TOOLS)
            action = None
            try:
                if not self.business_client:
                    raise BusinessClientError("Java 业务客户端未配置", code="UNAVAILABLE")

                if is_governed_preview:
                    if not isinstance(arguments, dict) or not action_turn:
                        raise BusinessClientError("操作参数无效", code="INVALID_ARGUMENT")
                    try:
                        action = self.task_actions.preview(
                            token, self.session_id, action_turn, arguments, tool_name=tool_name
                        )
                    except TypeError:
                        action = self.task_actions.preview(token, self.session_id, action_turn, arguments)
                    res = {"action": action}
                elif tool_name in ALLOWED_BUSINESS_TOOLS:
                    res = self.business_client.invoke(token=token, tool_name=tool_name, arguments=arguments)
                elif hasattr(self.business_client, "invoke_crud_direct"):
                    res = self.business_client.invoke_crud_direct(
                        token=token, tool_name=tool_name, arguments=arguments
                    )
                else:
                    res = self.business_client.invoke(token=token, tool_name=tool_name, arguments=arguments)

                # 发布前再次核验绑定与 generation！如果在执行期间会话被 unbind 或重绑轮换，拒绝以 ok=true 发布旧结果
                active_binding = (
                    self.business_binding_manager.get(self.session_id)
                    if self.business_binding_manager
                    else None
                )
                if (
                    not active_binding
                    or active_binding.token != token
                    or active_binding.generation != bound_gen
                ):
                    raise BusinessClientError("会话在执行期间已被解除绑定或生命周期已轮换", code="UNAUTHORIZED")

                if is_governed_preview and action is not None and self.on_event is not None:
                    # Persist provenance before acknowledging a preview to the model.
                    self.on_event(self.session_id, {
                        "eventId": "m4-preview:" + action["actionId"], "type": "PROGRESS",
                        "payload": {"stage": "task-action", "action": action},
                    })
                elif (tool_name in DIRECT_CREATE_TOOLS or tool_name == "navigation.resolve") and self.on_event is not None:
                    self.on_event(self.session_id, {
                        "eventId": f"m5-direct:{rid}",
                        "type": "PROGRESS",
                        "payload": {
                            "stage": "business-mutation",
                            "toolName": tool_name,
                            "data": res.get("data") if isinstance(res, dict) else None,
                        },
                    })
                response = (True, res, None)
            except CircuitOpen as exc:
                response = (False, None, {"code": exc.code, "message": str(exc),
                                          "retryAfter": exc.retry_after})
            except BusinessClientError as exc:
                clean = self._sanitize_error(str(exc), token)
                response = (False, None, {"code": exc.code, "message": clean})
            except Exception as exc:
                clean = self._sanitize_error(str(exc), token)
                response = (False, None, {"code": "UPSTREAM_FAILED", "message": clean})

            with self._business_lock:
                if len(self._business_cache) >= 256:
                    self._business_cache.pop(next(iter(self._business_cache)))
                self._business_cache[rid] = (bound_gen, token, (tool_name, arguments), response)
                duplicates = self._business_inflight.pop(rid, [])

            ok, res, err = response
            self._send_business_response(rid, ok=ok, result=res, error=err)
            for dup_rid in duplicates:
                self._send_business_response(dup_rid, ok=ok, result=res, error=err)

        # 异步线程执行，绝不阻塞 stdout 读循环，防止死锁
        threading.Thread(target=_execute, daemon=True).start()

    def _send_business_response(
        self,
        request_id: str,
        ok: bool,
        result: dict | None = None,
        error: dict | None = None,
    ) -> None:
        if self._proc is None or self._proc.stdin is None:
            return
        payload = {"type": "business_response", "requestId": request_id, "ok": ok}
        if ok:
            payload["result"] = result
        else:
            payload["error"] = error
        line = json.dumps(payload, ensure_ascii=False) + "\n"
        with self._stdin_lock:
            try:
                self._proc.stdin.write(line)
                self._proc.stdin.flush()
            except (BrokenPipeError, OSError):
                pass

    def _handle_budget(self, msg: dict) -> None:
        from decimal import Decimal

        response = {"type": "budgetResponse", "requestId": msg.get("requestId"), "ok": False}
        try:
            if self.budget_manager is None:
                raise UpstreamFailed("official budget controller unavailable")
            action = msg.get("action")
            if action == "reserve":
                reservation = self.budget_manager.reserve(Decimal("0.25"), self.session_id)
                self._budget_reservations.add(reservation)
                result = {"reservationId": reservation}
            else:
                reservation = msg.get("reservationId")
                if reservation not in self._budget_reservations:
                    raise UpstreamFailed("reservation not bound to this worker")
                if action == "settle":
                    settled = self.budget_manager.settle_wire_usage(reservation, msg.get("usage"))
                    result = {"settled": settled}
                    if settled:
                        self._request_evidence.setdefault(reservation, {})["settled"] = True
                elif action == "notSent":
                    self.budget_manager.release_not_sent(reservation, proven_not_sent=True)
                    self._budget_reservations.remove(reservation)
                    result = {}
                else:
                    raise UpstreamFailed("invalid budget operation")
            response.update(ok=True, result=result)
        except Exception:
            # Never echo provider credentials, body, or file contents through the bridge.
            response["error"] = "official budget rejected request"
        if self._proc and self._proc.stdin:
            try:
                with self._stdin_lock:
                    self._proc.stdin.write(json.dumps(response) + "\n")
                    self._proc.stdin.flush()
            except (OSError, ValueError):
                pass

    def _handle_request(self, msg: dict) -> None:
        """Guard evidence is bound to one reserved dispatch, separate from H01 events."""
        response = {"type": "requestResponse", "requestId": msg.get("requestId"), "ok": False}
        try:
            reservation = msg.get("reservationId")
            if reservation not in self._budget_reservations:
                raise UpstreamFailed("request reservation not bound to worker")
            state = self._request_evidence.setdefault(reservation, {})
            action = msg.get("action")
            evidence = {"action": action}
            if action == "attempt":
                if state.get("attempted"):
                    raise UpstreamFailed("duplicate HTTP attempt")
                state["attempted"] = True
            elif action == "response":
                status = msg.get("httpStatus")
                if not state.get("attempted") or "httpStatus" in state or type(status) is not int or not 100 <= status <= 599:
                    raise UpstreamFailed("invalid HTTP response evidence")
                state["httpStatus"] = status
                evidence["httpStatus"] = status
            elif action == "complete":
                if not state.get("settled") or not 200 <= state.get("httpStatus", 0) < 300 or state.get("finished"):
                    raise UpstreamFailed("unverified HTTP completion")
                state["finished"] = True
            elif action == "failed":
                if not state.get("attempted") or state.get("finished"):
                    raise UpstreamFailed("invalid HTTP failure evidence")
                state["finished"] = True
            else:
                raise UpstreamFailed("invalid request evidence action")
            if self.on_request:
                self.on_request(self.session_id, evidence)
            response.update(ok=True, result={})
        except Exception:
            response["error"] = "official request evidence rejected"
        if self._proc and self._proc.stdin:
            try:
                with self._stdin_lock:
                    self._proc.stdin.write(json.dumps(response) + "\n")
                    self._proc.stdin.flush()
            except (OSError, ValueError):
                pass

    def _drain_stderr(self) -> None:
        assert self._proc is not None and self._proc.stderr is not None
        chunks: list[str] = []
        secret = (self.env or {}).get("STUDYPILOT_DEEPSEEK_KEY", "")
        for line in self._proc.stderr:
            chunks.append(line)
            if len(chunks) > 200:
                chunks.pop(0)
            if line.startswith("[official_transport]"):
                clean_line = self._sanitize_error(line.rstrip("\r\n"), secret)
                print(clean_line, file=sys.stderr, flush=True)
        if chunks:
            self._last_error = "".join(chunks)[-4000:]

    # ------------------------------------------------------------------ call
    def call(self, op: str, params: dict, timeout_seconds: float | None = None) -> dict:
        if not self.is_alive():
            raise UpstreamFailed(
                f"worker for {self.session_id} is not running; resume required"
            )
        rid = f"req-{secrets.token_hex(8)}"
        ev = threading.Event()
        with self._lock:
            self._pending[rid] = ev
        assert self._proc is not None and self._proc.stdin is not None
        payload = json.dumps(
            {"type": "op", "requestId": rid, "op": op, "params": params},
            ensure_ascii=False,
        )
        try:
            with self._stdin_lock:
                self._proc.stdin.write(payload + "\n")
                self._proc.stdin.flush()
        except (OSError, ValueError) as exc:
            with self._lock:
                self._pending.pop(rid, None)
            raise UpstreamFailed(f"worker stdin write failed: {exc}") from exc

        timeout = timeout_seconds if timeout_seconds is not None else self.op_timeout_seconds
        if not ev.wait(timeout=timeout):
            with self._lock:
                self._pending.pop(rid, None)
            raise UpstreamFailed(f"worker op {op} timeout after {timeout}s")
        msg = self._results.pop(rid)
        if not msg.get("ok"):
            err = msg.get("error") or {}
            raise WorkerOpError(
                op,
                str(err.get("code", "UNKNOWN")),
                str(err.get("message", "")),
            )
        return msg.get("result") or {}

    # ----------------------------------------------------------------- state
    def is_alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    @property
    def pid(self) -> int | None:
        return self._proc.pid if self._proc is not None else None

    def kill(self) -> None:
        if self._proc is not None and self._proc.poll() is None:
            self._proc.kill()
            try:
                self._proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                pass

    def shutdown(self, grace_seconds: float = 5.0) -> None:
        """优雅关闭：发送 shutdown op，超时则 SIGKILL。"""
        if self._proc is None or self._proc.poll() is not None:
            return
        try:
            self.call("shutdown", {}, timeout_seconds=grace_seconds)
        except UpstreamFailed:
            pass
        try:
            self._proc.wait(timeout=grace_seconds)
        except subprocess.TimeoutExpired:
            self.kill()
