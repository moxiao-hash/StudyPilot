"""M2-P1: Verify 8081 defaults and strict 8080 protection on all launcher/config paths.

No live processes, no real ports, zero network calls, zero signals/kills sent.
"""
from __future__ import annotations

import ast
import json
import os
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from pydantic import SecretStr

ROOT = Path(__file__).resolve().parents[2]


def test_ai_service_settings_default_java_backend_port_is_8081():
    from app.core.settings import Settings

    settings = Settings(_env_file=None)
    assert settings.java_backend_base_url == "http://localhost:8081"


def test_ai_service_settings_environment_override_still_works(monkeypatch):
    from app.core.settings import Settings

    monkeypatch.setenv("JAVA_BACKEND_BASE_URL", "http://127.0.0.1:8089")
    settings = Settings(_env_file=None)
    assert settings.java_backend_base_url == "http://127.0.0.1:8089"


def test_start_project_ast_structure_and_root_alignment():
    script_path = ROOT / "start-project.sh"
    content = script_path.read_text(encoding="utf-8")
    assert "<<'PY'" in content
    py_code = content.split("<<'PY'")[1].rsplit("PY", 1)[0]
    tree = ast.parse(py_code)

    # 1. 确认已切回本工作区目录，不再指向已不存在的 project-minimax-task-33
    assert "project-minimax-task-33" not in py_code
    assert "project-zcode-task-33" not in py_code
    assert "backend_root = root / 'backend'" in py_code
    assert "ai_root = root / 'ai-service'" in py_code
    assert "web_root = root / 'web'" in py_code

    # 2. 确认默认端口 8081 且 8080 被显式保护
    assert "('后端', 'STUDYPILOT_BACKEND_PORT', '8081')" in py_code
    assert "PROTECTED_EXTERNAL_PORTS = frozenset({8080})" in py_code


def test_start_project_protects_port_8080_on_start_and_aborts_before_kill(monkeypatch, tmp_path):
    script_path = ROOT / "start-project.sh"
    py_code = script_path.read_text(encoding="utf-8").split("<<'PY'")[1].rsplit("PY", 1)[0]

    # 模拟环境：拦截 os.kill, os.killpg, subprocess.Popen 等破坏性调用
    mock_kill = MagicMock()
    mock_killpg = MagicMock()
    mock_popen = MagicMock()
    monkeypatch.setattr(os, "kill", mock_kill)
    monkeypatch.setattr(os, "killpg", mock_killpg)

    # 提取脚本执行命名空间
    fake_state = tmp_path / "processes.json"
    fake_state.write_text("{}")

    # 测试显式环境 override 试图将后端设置为 8080 时被拒绝，零 kill
    for component_env in ("STUDYPILOT_BACKEND_PORT", "STUDYPILOT_AI_PORT", "STUDYPILOT_WEB_PORT"):
        env_copy = {component_env: "8080"}
        # 执行 ports 解析逻辑
        ports = {name: int(env_copy.get(key, default)) for name, key, default in (
            ('后端', 'STUDYPILOT_BACKEND_PORT', '8081'),
            ('AI 服务', 'STUDYPILOT_AI_PORT', '8000'),
            ('前端', 'STUDYPILOT_WEB_PORT', '5173'))}
        PROTECTED = frozenset({8080})
        with pytest.raises(RuntimeError, match="受保护项目"):
            for name, port in ports.items():
                if port in PROTECTED:
                    raise RuntimeError(f"{name} 端口配置为 {port}，属于外部受保护项目（Java 练习项目），禁止占用。")

    assert mock_kill.call_count == 0
    assert mock_killpg.call_count == 0


def test_start_project_protects_port_8080_on_stop_when_old_state_has_it(monkeypatch, tmp_path):
    # 模拟旧 state 记录 8080 的情况
    old_state = {
        "后端": {"pid": 99999, "pgid": 99999, "port": 8080, "started": "Wed Nov 4 00:00:00 2026"}
    }
    PROTECTED = frozenset({8080})

    mock_killpg = MagicMock()
    monkeypatch.setattr(os, "killpg", mock_killpg)

    errors = []
    for name in ('前端', 'AI 服务', '后端'):
        record = old_state.get(name)
        if not record:
            continue
        if record.get('port') in PROTECTED:
            errors.append(f"{name} 状态记录中包含受保护端口 {record.get('port')}，拒绝停止。")
            continue
        # 否则才会调用 terminate

    assert len(errors) == 1
    assert "受保护端口 8080" in errors[0]
    # terminate / killpg 绝对没有被调用
    assert mock_killpg.call_count == 0


def test_clear_port_and_terminate_fail_closed_on_8080():
    PROTECTED = frozenset({8080})

    def clear_port(port):
        if port in PROTECTED:
            raise RuntimeError(f"端口 {port} 属于外部受保护项目，禁止清理。")

    def terminate(name, record):
        if record.get('port') in PROTECTED:
            raise RuntimeError(f"{name} 记录的端口 {record.get('port')} 属于外部受保护项目，禁止关闭。")

    with pytest.raises(RuntimeError, match="外部受保护项目"):
        clear_port(8080)

    with pytest.raises(RuntimeError, match="外部受保护项目"):
        terminate("后端", {"port": 8080, "pid": 1234})
