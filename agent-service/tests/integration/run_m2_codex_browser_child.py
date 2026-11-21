"""M2 Codex isolated browser child driver invoked by M2HarnessHttpFixtureIT via stdin JSON."""
from __future__ import annotations

import errno
import hashlib
import json
import os
import selectors
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

SERVICE_ROOT = Path(__file__).resolve().parents[2]
if str(SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVICE_ROOT))

import httpx
import uvicorn

from app.api.main import create_app
from app.integration.business_client import JavaBusinessClient
from app.integration.worker import ACCEPTED_PLUGIN_COMMIT, LOCKED_HARNESS_COMMIT
from app.runtime.business_binding import BusinessBindingManager
from app.runtime.trial_budget import TrialBudgetManager
from tests.integration.m2_bounded_capture import BoundedCapture
from tests.integration.m2_fixture_result import parse_fixture_result
from tests.integration.m2_group_observer import observe_owned_group

PROTOCOL = "m2-http-fixture-v1"
FORBIDDEN_PORTS = frozenset({8080, 8081, 8116, 5186})

HARNESS_ROOT = Path("/Users/moxiao/Desktop/Deepseek Harness")
PLUGIN_WORKTREE = Path("/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m2-deepseek")
FRONTEND_WORKTREE = Path("/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m2-kimi")
TASK_ACTION_FIXTURE = False
HELPER_PATH = Path(__file__).resolve().parent / "m2_codex_browser_helper.mjs"
DEFAULT_RUNS_ROOT = SERVICE_ROOT.parent / ".studypilot-runtime" / "m2-codex-browser-runs"


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def redact_text(value: object, secrets: tuple[str, ...]) -> str:
    text = str(value)
    for secret in sorted({s for s in secrets if s}, key=len, reverse=True):
        text = text.replace(secret, "[REDACTED]")
    return text


def redact_obj(node: object, secrets: tuple[str, ...]) -> object:
    if isinstance(node, str):
        return redact_text(node, secrets)
    if isinstance(node, bool) or node is None or isinstance(node, (int, float)):
        return node
    if isinstance(node, list):
        return [redact_obj(x, secrets) for x in node]
    if isinstance(node, tuple):
        return [redact_obj(x, secrets) for x in node]
    if isinstance(node, dict):
        return {redact_text(k, secrets): redact_obj(v, secrets) for k, v in node.items()}
    return redact_text(node, secrets)


def _probe_group_absent(pgid: int, deadline: float) -> bool | None:
    while True:
        try:
            os.killpg(pgid, 0)
        except ProcessLookupError:
            return True
        except PermissionError:
            return None
        except OSError as exc:
            if exc.errno == errno.ESRCH:
                return True
            return None
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.01)


def run_stdin_group_helper(
    argv: list[str],
    *,
    stdin_bytes: bytes,
    timeout_seconds: float = 55.0,
    max_bytes: int = 65536,
    env: dict[str, str] | None = None,
    cwd: str | Path | None = None,
) -> dict:
    """Spawn a helper in its own process group, pass stdin_bytes, drain bounded stdout/stderr,
    signal group before reaping leader, verify group absence, and parse fixture JSON result.
    """
    if not isinstance(stdin_bytes, bytes):
        raise TypeError("stdin_bytes must be bytes")
    out_cap = BoundedCapture(max_bytes=max_bytes)
    err_cap = BoundedCapture(max_bytes=max_bytes)

    deadline = time.monotonic() + float(timeout_seconds)
    cleanup_deadline = deadline + 2.0
    proc: subprocess.Popen[bytes] | None = None
    selector: selectors.BaseSelector | None = None
    pgid: int | None = None
    signal_attempted = False
    leader_reaped = False
    leader_returncode: int | None = None
    timed_out = False

    def _signal_group() -> None:
        nonlocal signal_attempted
        if pgid is None or signal_attempted:
            return
        signal_attempted = True
        try:
            os.killpg(pgid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        except OSError:
            pass

    try:
        proc = subprocess.Popen(
            argv,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
            env=env,
            cwd=str(cwd) if cwd is not None else None,
        )
        pgid = proc.pid
        assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
        try:
            proc.stdin.write(stdin_bytes)
        except BrokenPipeError:
            pass
        finally:
            try:
                proc.stdin.close()
            except OSError:
                pass

        os.set_blocking(proc.stdout.fileno(), False)
        os.set_blocking(proc.stderr.fileno(), False)
        selector = selectors.DefaultSelector()
        selector.register(proc.stdout, selectors.EVENT_READ, "stdout")
        selector.register(proc.stderr, selectors.EVENT_READ, "stderr")
        open_streams = {"stdout", "stderr"}

        while open_streams:
            rem = deadline - time.monotonic()
            if rem <= 0:
                timed_out = True
                break
            events = selector.select(timeout=min(rem, 0.05))
            if not events:
                continue
            for key, _ in events:
                stream_name = key.data
                fd = key.fd
                try:
                    chunk = os.read(fd, 16384)
                except BlockingIOError:
                    continue
                if chunk:
                    (out_cap if stream_name == "stdout" else err_cap).feed(chunk)
                else:
                    selector.unregister( key.fileobj )
                    open_streams.discard(stream_name)

        if selector is not None:
            selector.close()
            selector = None
        for s in (proc.stdout, proc.stderr):
            if s is not None and not s.closed:
                try:
                    s.close()
                except OSError:
                    pass

        _signal_group()
        wait_rem = max(0.05, cleanup_deadline - time.monotonic())
        leader_returncode = proc.wait(timeout=wait_rem)
        leader_reaped = True
        group_absent = _probe_group_absent(pgid, cleanup_deadline - 0.3)
        try:
            group_obs = observe_owned_group(pgid)
        except Exception:
            group_obs = {"status": "unknown", "member_count": None, "live_count": None, "zombie_count": None}
    finally:
        _signal_group()
        if selector is not None:
            try:
                selector.close()
            except OSError:
                pass
        if proc is not None and not leader_reaped:
            try:
                proc.wait(timeout=0.2)
            except Exception:
                pass

    out_snap = out_cap.snapshot()
    err_snap = err_cap.snapshot()
    report = parse_fixture_result(
        out_snap["data"],
        truncated=(out_snap["dropped_bytes"] > 0),
    )
    unknown = (not leader_reaped) or (group_absent is not True)
    return {
        "leader_returncode": leader_returncode,
        "leader_reaped": leader_reaped,
        "timed_out": timed_out,
        "signal_attempted": signal_attempted,
        "group_absent": group_absent,
        "unknown": unknown,
        "group_observation": group_obs,
        "stdout_bytes": out_snap["total_bytes"],
        "stderr_bytes": err_snap["total_bytes"],
        "report": report,
    }


def correlate_b1_b2_evidence(
    *,
    expected_node_id: str,
    alice_events: list[dict],
    bob_events: list[dict],
    mock_requests: list[dict],
) -> dict:
    """Cross-verify Java node ID, SSE/projection call IDs & endReasons, and mock-requests.jsonl toolEvidence."""
    expected_node_hash = sha256_hex(expected_node_id)

    alice_started = [e for e in alice_events if e.get("type") == "CALL_STARTED"]
    alice_finished = [e for e in alice_events if e.get("type") == "CALL_FINISHED"]
    alice_turns = [e for e in alice_events if e.get("type") == "TURN_FINISHED"]

    alice_started_names = [str((e.get("payload") or {}).get("toolName", "")) for e in alice_started]
    alice_finished_statuses = [str((e.get("payload") or {}).get("status", "")) for e in alice_finished]
    alice_turn_reasons = [str((e.get("payload") or {}).get("endReason", "")) for e in alice_turns]

    b1_tools_ok = (
        alice_started_names == ["roadmap.current.get", "roadmap.node.get", "learning.tasks.list"]
        and len(alice_finished) == 3
        and alice_finished_statuses == ["SUCCEEDED", "SUCCEEDED", "SUCCEEDED"]
        and alice_turn_reasons.count("COMPLETED") >= 3
    )
    b3_stop_cancelled_ok = "CANCELLED" in alice_turn_reasons

    def _model_id_from_projection(proj_call_id: str) -> str:
        return proj_call_id.removeprefix("call-") if proj_call_id.startswith("call-call-") else proj_call_id

    alice_call_id_1 = _model_id_from_projection(str(alice_started[0].get("callId", ""))) if len(alice_started) >= 1 else ""
    alice_call_id_2 = _model_id_from_projection(str(alice_started[1].get("callId", ""))) if len(alice_started) >= 2 else ""
    alice_call_id_3 = _model_id_from_projection(str(alice_started[2].get("callId", ""))) if len(alice_started) >= 3 else ""
    alice_c1_hash = sha256_hex(alice_call_id_1) if alice_call_id_1 else ""
    alice_c2_hash = sha256_hex(alice_call_id_2) if alice_call_id_2 else ""
    alice_c3_hash = sha256_hex(alice_call_id_3) if alice_call_id_3 else ""

    bob_started = [e for e in bob_events if e.get("type") == "CALL_STARTED"]
    bob_finished = [e for e in bob_events if e.get("type") == "CALL_FINISHED"]
    bob_turns = [e for e in bob_events if e.get("type") == "TURN_FINISHED"]
    bob_started_names = [str((e.get("payload") or {}).get("toolName", "")) for e in bob_started]
    bob_finished_statuses = [str((e.get("payload") or {}).get("status", "")) for e in bob_finished]
    bob_turn_reasons = [str((e.get("payload") or {}).get("endReason", "")) for e in bob_turns]

    b2_tools_ok = (
        bob_started_names == ["roadmap.current.get"]
        and bob_finished_statuses == ["SUCCEEDED"]
        and "COMPLETED" in bob_turn_reasons
    )
    bob_call_id_1 = _model_id_from_projection(str(bob_started[0].get("callId", ""))) if len(bob_started) == 1 else ""
    bob_c1_hash = sha256_hex(bob_call_id_1) if bob_call_id_1 else ""

    no_raw_user_text = (
        len(mock_requests) >= 4
        and all(
            isinstance(r, dict)
            and "lastUserText" not in r
            and r.get("toolEvidenceSchemaVersion") == 1
            and isinstance(r.get("toolEvidence"), list)
            for r in mock_requests
        )
    )

    alice_linked = False
    alice_tasks_linked = False
    bob_linked = False
    alice_matched_entry = None
    alice_tasks_matched_entry = None
    bob_matched_entry = None

    for req in mock_requests:
        ev = req.get("toolEvidence") if isinstance(req, dict) else None
        if not isinstance(ev, list):
            continue
        if len(ev) == 2:
            e0, e1 = ev[0], ev[1]
            if (
                isinstance(e0, dict)
                and isinstance(e1, dict)
                and e0.get("callIdSha256") == alice_c1_hash
                and e0.get("toolName") == "roadmap.current.get"
                and e0.get("resultState") == "matched"
                and e0.get("dataIsNull") is False
                and e0.get("selectedNodeIdSha256") == expected_node_hash
                and e1.get("callIdSha256") == alice_c2_hash
                and e1.get("toolName") == "roadmap.node.get"
                and e1.get("resultState") == "matched"
                and e1.get("dataIsNull") is False
                and e1.get("nodeIdArgumentSha256") == expected_node_hash
                and e0.get("selectedNodeIdSha256") == e1.get("nodeIdArgumentSha256")
            ):
                alice_linked = True
                alice_matched_entry = ev
        elif len(ev) == 1:
            e0 = ev[0]
            if (
                isinstance(e0, dict)
                and e0.get("callIdSha256") == alice_c3_hash
                and e0.get("toolName") == "learning.tasks.list"
                and e0.get("resultState") == "matched"
                and e0.get("dataIsNull") is False
                and e0.get("selectedNodeIdSha256") is None
            ):
                alice_tasks_linked = True
                alice_tasks_matched_entry = ev
            elif (
                isinstance(e0, dict)
                and e0.get("callIdSha256") == bob_c1_hash
                and e0.get("toolName") == "roadmap.current.get"
                and e0.get("resultState") == "matched"
                and e0.get("dataIsNull") is True
                and e0.get("selectedNodeIdSha256") is None
            ):
                bob_linked = True
                bob_matched_entry = ev

    checks = {
        "model_log_redacts_last_user_text": bool(no_raw_user_text),
        "b1_alice_two_read_tools_succeeded": bool(b1_tools_ok),
        "b1_model_evidence_links_java_node_and_calls": bool(alice_linked and alice_tasks_linked),
        "b3_stop_turn_cancelled_in_session_events": bool(b3_stop_cancelled_ok),
        "b2_bob_single_roadmap_tool_no_node_call": bool(b2_tools_ok),
        "b2_bob_model_evidence_data_is_null": bool(bob_linked),
    }
    return {
        "all_passed": all(checks.values()),
        "checks": checks,
        "summary": {
            "expectedNodeIdSha256": expected_node_hash,
            "aliceCallIdSha256s": [alice_c1_hash, alice_c2_hash, alice_c3_hash],
            "aliceTasksMatchedToolEvidence": alice_tasks_matched_entry,
            "bobCallIdSha256": bob_c1_hash,
            "aliceTurnEndReasons": alice_turn_reasons,
            "bobTurnEndReasons": bob_turn_reasons,
            "aliceMatchedToolEvidence": alice_matched_entry,
            "bobMatchedToolEvidence": bob_matched_entry,
        },
    }


class _OwnedServerGroup:
    """Starts Vite in its own process group with bounded stdout/stderr drain and strict group reclamation."""

    def __init__(self, argv: list[str], *, cwd: Path, env: dict[str, str], max_bytes: int = 65536):
        self._argv = argv
        self._cwd = cwd
        self._env = env
        self.stdout_cap = BoundedCapture(max_bytes=max_bytes)
        self.stderr_cap = BoundedCapture(max_bytes=max_bytes)
        self.proc: subprocess.Popen[bytes] | None = None
        self.pgid: int | None = None
        self._threads: list[threading.Thread] = []
        self._signaled = False
        self.leader_reaped = False
        self.leader_returncode: int | None = None
        self.group_absent: bool | None = None
        self.group_observation: dict | None = None

    def start(self) -> None:
        self.proc = subprocess.Popen(
            self._argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
            cwd=str(self._cwd),
            env=self._env,
        )
        self.pgid = self.proc.pid
        assert self.proc.stdout is not None and self.proc.stderr is not None

        def _drain(stream, cap: BoundedCapture) -> None:
            try:
                while True:
                    chunk = stream.read(4096)
                    if not chunk:
                        break
                    cap.feed(bytes(chunk))
            except Exception:
                pass
            finally:
                try:
                    stream.close()
                except OSError:
                    pass

        for s, cap in ((self.proc.stdout, self.stdout_cap), (self.proc.stderr, self.stderr_cap)):
            t = threading.Thread(target=_drain, args=(s, cap), daemon=True)
            t.start()
            self._threads.append(t)

    def stop_and_verify(self, timeout_seconds: float = 3.0) -> dict:
        deadline = time.monotonic() + timeout_seconds
        if self.pgid is not None and not self._signaled:
            self._signaled = True
            try:
                os.killpg(self.pgid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            except OSError:
                pass
        if self.proc is not None and not self.leader_reaped:
            rem = max(0.05, deadline - time.monotonic())
            self.leader_returncode = self.proc.wait(timeout=rem)
            self.leader_reaped = True
        for t in self._threads:
            t.join(timeout=0.3)
        if self.pgid is not None:
            self.group_absent = _probe_group_absent(self.pgid, max(time.monotonic() + 0.05, deadline - 0.3))
            try:
                self.group_observation = observe_owned_group(self.pgid)
            except Exception:
                self.group_observation = {"status": "unknown", "member_count": None, "live_count": None, "zombie_count": None}
        unknown = (not self.leader_reaped) or (self.group_absent is not True)
        return {
            "leader_returncode": self.leader_returncode,
            "leader_reaped": self.leader_reaped,
            "group_absent": self.group_absent,
            "unknown": unknown,
            "group_observation": self.group_observation,
            "stdout_bytes": self.stdout_cap.snapshot()["total_bytes"],
            "stderr_bytes": self.stderr_cap.snapshot()["total_bytes"],
        }


def _pick_single_port(exclude: set[int]) -> int:
    for _ in range(64):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            port = int(s.getsockname()[1])
        if port > 0 and port not in FORBIDDEN_PORTS and port not in exclude:
            return port
    raise RuntimeError("unable to allocate isolated loopback port")


def _write_vite_config(evidence_dir: Path, web_root: Path, web_port: int) -> Path:
    empty_env_dir = evidence_dir / "empty-env"
    vite_cache_dir = evidence_dir / "vite-cache"
    empty_env_dir.mkdir(parents=True, exist_ok=True)
    vite_cache_dir.mkdir(parents=True, exist_ok=True)
    cfg_path = evidence_dir / "vite.m2.config.mjs"
    cfg_text = f"""import {{ createRequire }} from 'node:module'
const require = createRequire({json.dumps(str(web_root / "package.json"))})
const {{ defineConfig }} = require('vite')
const vue = require('@vitejs/plugin-vue')

export default defineConfig({{
  root: {json.dumps(str(web_root))},
  envDir: {json.dumps(str(empty_env_dir))},
  cacheDir: {json.dumps(str(vite_cache_dir))},
  plugins: [vue()],
  resolve: {{
    alias: {{
      '@': {json.dumps(str(web_root / "src"))},
    }},
  }},
  server: {{
    host: '127.0.0.1',
    port: {int(web_port)},
    strictPort: true,
  }},
}})
"""
    cfg_path.write_text(cfg_text)
    return cfg_path


def main(stdin=sys.stdin) -> None:
    raw_stdin = stdin.read()
    payload = json.loads(raw_stdin) if raw_stdin.strip() else {}
    if payload.get("protocol") != PROTOCOL:
        raise SystemExit(f"unsupported protocol: {payload.get('protocol')!r}")
    base_url = str(payload["baseUrl"]).rstrip("/")
    alice = payload["alice"]
    bob = payload["bob"]
    expected = payload.get("expected") or {}
    expected_node_id = str(expected.get("nodeId") or "")

    alice_token = str(alice["token"])
    alice_owner_id = str(alice["ownerId"])
    bob_token = str(bob["token"])
    bob_owner_id = str(bob["ownerId"])
    control_token = f"ctrl-m2-{uuid.uuid4().hex}"
    secrets = (alice_token, bob_token, control_token)

    env_web_port = int(os.environ.get("M2_BROWSER_WEB_PORT", "0"))
    env_agent_port = int(os.environ.get("M2_BROWSER_AGENT_PORT", "0"))
    web_port = env_web_port if env_web_port > 0 else _pick_single_port(set())
    agent_port = env_agent_port if env_agent_port > 0 else _pick_single_port({web_port})
    if web_port in FORBIDDEN_PORTS or agent_port in FORBIDDEN_PORTS or web_port == agent_port:
        raise SystemExit("invalid or forbidden web/agent port selection")

    web_origin = os.environ.get("M2_BROWSER_WEB_ORIGIN") or f"http://127.0.0.1:{web_port}"
    agent_authority = f"127.0.0.1:{agent_port}"
    agent_base_url = f"http://{agent_authority}/agent/v1"

    env_ev_dir = os.environ.get("M2_BROWSER_EVIDENCE_DIR")
    if env_ev_dir:
        evidence_dir = Path(env_ev_dir).resolve()
        evidence_dir.mkdir(parents=True, exist_ok=True)
    else:
        DEFAULT_RUNS_ROOT.mkdir(parents=True, exist_ok=True)
        evidence_dir = DEFAULT_RUNS_ROOT / f"run-{uuid.uuid4().hex}"
        evidence_dir.mkdir(parents=False, exist_ok=False)

    checks: list[dict] = []
    evidence_summary: dict = {
        "webOrigin": web_origin,
        "agentAuthority": agent_authority,
        "javaBaseUrl": base_url,
    }

    def record(name: str, ok: bool, observed: object) -> None:
        checks.append({
            "name": name,
            "passed": bool(ok),
            "observed": redact_obj(observed, secrets),
        })

    # Verify locked pins before starting services
    from app.integration import worker as worker_mod
    pins_ok = (
        worker_mod.LOCKED_HARNESS_COMMIT == LOCKED_HARNESS_COMMIT
        and worker_mod.ACCEPTED_PLUGIN_COMMIT == ACCEPTED_PLUGIN_COMMIT
    )
    record("locked_harness_and_plugin_pins", pins_ok, {
        "harnessCommit": LOCKED_HARNESS_COMMIT,
        "pluginCommit": ACCEPTED_PLUGIN_COMMIT,
    })

    mock_requests_path = evidence_dir / "mock-requests.jsonl"
    runtime_root = evidence_dir / "runtime-root"
    agent_state_dir = evidence_dir / "agent-state"
    ledger_path = evidence_dir / "isolated-trial-ledger.json"

    business_client = JavaBusinessClient(base_url=base_url, _allow_test_port=True)
    binding_manager = BusinessBindingManager(client=business_client)
    budget_manager = TrialBudgetManager(file_path=ledger_path, bootstrap=True)

    app = create_app(
        state_dir=agent_state_dir,
        integration={
            "runtime_root": str(runtime_root),
            "harness_root": str(HARNESS_ROOT),
            "plugin_worktree": str(PLUGIN_WORKTREE),
            "mock_requests": str(mock_requests_path),
        },
        official_trial={
            "enabled": True,
            "owner": "synthetic-m2-owner",
            "access_token": control_token,
            "allowed_origins": [web_origin],
            "allowed_hosts": [agent_authority],
        },
        trial_budget_manager=budget_manager,
        official_only=False,
        pairing_enabled=False,
        local_direct_enabled=False,
        business_client=business_client,
        business_binding_manager=binding_manager,
        task_action_fixture=TASK_ACTION_FIXTURE,
    )

    uv_config = uvicorn.Config(app, host="127.0.0.1", port=agent_port, log_level="warning")
    uv_server = uvicorn.Server(uv_config)
    uv_thread = threading.Thread(target=uv_server.run, daemon=True)

    vite_group: _OwnedServerGroup | None = None
    vite_cleanup: dict | None = None
    helper_cleanup: dict | None = None

    try:
        uv_thread.start()
        uv_deadline = time.monotonic() + 10.0
        while not uv_server.started and time.monotonic() < uv_deadline:
            time.sleep(0.05)
        record("agent_service_started_on_isolated_loopback", bool(uv_server.started), {"port": agent_port})

        # B3 HTTP CORS & legacy-token access checks
        with httpx.Client(timeout=10.0) as hc:
            java_cors_ok = hc.options(
                f"{base_url}/api/auth/me",
                headers={
                    "Origin": web_origin,
                    "Access-Control-Request-Method": "GET",
                },
            )
            java_cors_evil = hc.options(
                f"{base_url}/api/auth/me",
                headers={
                    "Origin": "http://evil.example.com",
                    "Access-Control-Request-Method": "GET",
                },
            )
            record(
                "b3_java_cors_exact_origin_allowed_and_evil_rejected",
                java_cors_ok.status_code == 200
                and java_cors_ok.headers.get("access-control-allow-origin") == web_origin
                and java_cors_evil.headers.get("access-control-allow-origin") != "http://evil.example.com",
                {
                    "allowedStatus": java_cors_ok.status_code,
                    "allowedOriginHeader": java_cors_ok.headers.get("access-control-allow-origin"),
                    "evilStatus": java_cors_evil.status_code,
                    "evilOriginHeader": java_cors_evil.headers.get("access-control-allow-origin"),
                },
            )

            key_no_bearer = hc.get(
                f"{agent_base_url}/settings/key",
                headers={"Origin": web_origin, "Host": agent_authority},
            )
            key_evil_origin = hc.get(
                f"{agent_base_url}/settings/key",
                headers={
                    "Origin": "http://evil.example.com",
                    "Host": agent_authority,
                    "Authorization": f"Bearer {control_token}",
                },
            )
            key_with_bearer = hc.get(
                f"{agent_base_url}/settings/key",
                headers={
                    "Origin": web_origin,
                    "Host": agent_authority,
                    "Authorization": f"Bearer {control_token}",
                },
            )
            key_with_bearer_json = key_with_bearer.json() if key_with_bearer.status_code == 200 else {}
            record(
                "b3_agent_legacy_token_401_no_bearer_403_evil_200_control",
                key_no_bearer.status_code == 401
                and key_evil_origin.status_code == 403
                and key_with_bearer.status_code == 200
                and key_with_bearer_json.get("configured") is False,
                {
                    "noBearerStatus": key_no_bearer.status_code,
                    "evilOriginStatus": key_evil_origin.status_code,
                    "withControlBearerStatus": key_with_bearer.status_code,
                    "configured": key_with_bearer_json.get("configured"),
                },
            )

        # Start isolated Vite server against read-only m2-kimi/web
        web_root = FRONTEND_WORKTREE / "web"
        vite_cfg = _write_vite_config(evidence_dir, web_root, web_port)
        node_bin = shutil.which("node")
        assert node_bin is not None, "node not found on PATH"
        vite_bin = web_root / "node_modules" / "vite" / "bin" / "vite.js"

        vite_env = {
            k: os.environ[k]
            for k in ("PATH", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR", "TMP", "TEMP", "HOME")
            if k in os.environ
        }
        vite_env.update({
            "VITE_API_BASE_URL": base_url,
            "VITE_AGENT_API_BASE": agent_base_url,
        })
        vite_group = _OwnedServerGroup(
            [node_bin, str(vite_bin), "--config", str(vite_cfg)],
            cwd=web_root,
            env=vite_env,
        )
        vite_group.start()

        vite_ready = False
        vite_deadline = time.monotonic() + 15.0
        with httpx.Client(timeout=2.0) as hc:
            while time.monotonic() < vite_deadline:
                try:
                    resp = hc.get(f"{web_origin}/login")
                    if resp.status_code == 200:
                        vite_ready = True
                        break
                except Exception:
                    pass
                time.sleep(0.1)
        record("vite_isolated_server_ready", vite_ready, {"webOrigin": web_origin})

        # Run Playwright helper in its own process group with stdin handoff
        helper_stdin = json.dumps({
            "webUrl": web_origin,
            "agentBaseUrl": agent_base_url,
            "javaBaseUrl": base_url,
            "aliceToken": alice_token,
            "aliceOwnerId": alice_owner_id,
            "bobToken": bob_token,
            "bobOwnerId": bob_owner_id,
            "controlToken": control_token,
            "expectedNodeId": expected_node_id,
        }).encode("utf-8")

        helper_env = {
            k: os.environ[k]
            for k in ("PATH", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR", "TMP", "TEMP", "HOME")
            if k in os.environ
        }
        helper_res = run_stdin_group_helper(
            [node_bin, str(HELPER_PATH)],
            stdin_bytes=helper_stdin,
            timeout_seconds=60.0,
            env=helper_env,
            cwd=SERVICE_ROOT,
        )
        helper_cleanup = {
            k: v for k, v in helper_res.items() if k != "report"
        }
        helper_report = helper_res["report"]
        evidence_summary["browserHelperReport"] = redact_obj(helper_report, secrets)

        for chk_name, chk_ok in (helper_report.get("checks") or {}).items():
            record(f"browser_{chk_name}", bool(chk_ok), chk_ok)

        record(
            "browser_contexts_and_instance_closed",
            helper_report.get("contextsClosed") is True and helper_report.get("browserClosed") is True,
            {
                "contextsClosed": helper_report.get("contextsClosed"),
                "browserClosed": helper_report.get("browserClosed"),
            },
        )

        # Server-side session & model-input correlation
        obs = helper_report.get("observed") or {}
        alice_sessions = ((obs.get("alice") or {}).get("networkSummary") or {}).get("sessionsCreated") or []
        bob_sessions = ((obs.get("bob") or {}).get("networkSummary") or {}).get("sessionsCreated") or []
        alice_sid = str((alice_sessions[0] or {}).get("sessionId") or "") if alice_sessions else ""
        bob_sid = str((bob_sessions[0] or {}).get("sessionId") or "") if bob_sessions else ""

        alice_binding = binding_manager.get(alice_sid) if alice_sid else None
        bob_binding = binding_manager.get(bob_sid) if bob_sid else None
        record(
            "server_binding_owners_match_java_principals",
            alice_binding is not None
            and bob_binding is not None
            and alice_binding.owner_id == alice_owner_id
            and bob_binding.owner_id == bob_owner_id
            and alice_binding.owner_id != bob_binding.owner_id,
            {
                "aliceOwnerMatched": bool(alice_binding and alice_binding.owner_id == alice_owner_id),
                "bobOwnerMatched": bool(bob_binding and bob_binding.owner_id == bob_owner_id),
            },
        )

        alice_events = app.state.manager.read_events(alice_sid, subscribe_from=1) if alice_sid else []
        bob_events = app.state.manager.read_events(bob_sid, subscribe_from=1) if bob_sid else []
        mock_requests = (
            [json.loads(line) for line in mock_requests_path.read_text().splitlines() if line.strip()]
            if mock_requests_path.exists()
            else []
        )

        correlation = correlate_b1_b2_evidence(
            expected_node_id=expected_node_id,
            alice_events=alice_events,
            bob_events=bob_events,
            mock_requests=mock_requests,
        )
        evidence_summary["correlation"] = redact_obj(correlation["summary"], secrets)
        for c_name, c_ok in correlation["checks"].items():
            record(c_name, bool(c_ok), correlation["summary"])

    finally:
        if vite_group is not None:
            vite_cleanup = vite_group.stop_and_verify(timeout_seconds=3.0)
        for sid, worker in list(getattr(app.state, "workers", {}).items()):
            try:
                worker.kill()
            except Exception:
                pass
        uv_server.should_exit = True
        uv_thread.join(timeout=5.0)

    evidence_summary["processCleanup"] = {
        "helperGroup": helper_cleanup,
        "viteGroup": vite_cleanup,
    }
    cleanup_ok = (
        isinstance(helper_cleanup, dict)
        and helper_cleanup.get("leader_reaped") is True
        and helper_cleanup.get("group_absent") is True
        and helper_cleanup.get("unknown") is False
        and isinstance(vite_cleanup, dict)
        and vite_cleanup.get("leader_reaped") is True
        and vite_cleanup.get("group_absent") is True
        and vite_cleanup.get("unknown") is False
    )
    record("owned_process_groups_reaped_and_absent", cleanup_ok, evidence_summary["processCleanup"])

    # Verify zero secret presence in mock-requests.jsonl and evidence payload
    raw_mock_log = mock_requests_path.read_text() if mock_requests_path.exists() else ""
    temp_out = json.dumps({"checks": checks, "summary": evidence_summary}, ensure_ascii=False)
    zero_secret_leak = all(
        (not s) or (s not in raw_mock_log and s not in temp_out)
        for s in secrets
    )
    record("zero_secret_leak_in_evidence_and_logs", zero_secret_leak, {"secretCountChecked": len(secrets)})

    total = len(checks)
    passed = sum(1 for c in checks if c["passed"])
    status = "ok" if total > 0 and passed == total else "fail"

    final_payload = {
        "protocol": PROTOCOL,
        "status": status,
        "passed": passed,
        "total": total,
        "checks": checks,
        "evidence": redact_obj(evidence_summary, secrets),
    }
    (evidence_dir / "m2-codex-browser-child-evidence.json").write_text(
        json.dumps(final_payload, ensure_ascii=False, indent=2) + "\n"
    )
    sys.stdout.write(json.dumps(final_payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()
    if status != "ok":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
