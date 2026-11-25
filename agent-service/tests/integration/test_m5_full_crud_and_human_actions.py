"""M5 tests for full-CRUD direct execution (查/增) and human-friendly ("说人话") approval cards (改/删)."""
from __future__ import annotations

import json
import time
from unittest.mock import MagicMock

from app.integration.business_client import BusinessNotFoundError, JavaBusinessClient
from app.integration.task_actions import FixtureTaskActions
from app.integration.worker import ControlWorker


def test_direct_create_tool_executes_without_approval_and_emits_mutation_progress():
    business_client = MagicMock()
    business_client.invoke_crud_direct.return_value = {
        "toolName": "learning.goal.create",
        "toolVersion": 1,
        "data": {
            "id": "goal-101",
            "title": "掌握 Spring Cloud 微服务",
            "targetDate": "2026-12-31",
            "weeklyStudyHours": 10,
            "status": "DRAFT",
        },
        "truncated": False,
        "action": None,
    }
    binding_manager = MagicMock()
    binding = MagicMock()
    binding.token = "tok-user"
    binding.owner_id = "user-1"
    binding.generation = 1
    binding_manager.get.return_value = binding

    events: list[dict] = []
    worker = ControlWorker(
        session_id="sess-m5-create",
        command=["node"],
        business_client=business_client,
        business_binding_manager=binding_manager,
        on_event=lambda _sid, ev: events.append(ev),
    )
    written: list[str] = []
    worker._proc = MagicMock()
    worker._proc.stdin = MagicMock()
    worker._proc.stdin.write = lambda data: written.append(data)

    worker._handle_business_request({
        "type": "business_request",
        "requestId": "breq-create-1",
        "toolName": "learning.goal.create",
        "arguments": {"title": "掌握 Spring Cloud 微服务", "weeklyStudyHours": 10},
    })

    deadline = time.monotonic() + 1.0
    while not written and time.monotonic() < deadline:
        time.sleep(0.01)

    business_client.invoke_crud_direct.assert_called_once_with(
        token="tok-user",
        tool_name="learning.goal.create",
        arguments={"title": "掌握 Spring Cloud 微服务", "weeklyStudyHours": 10},
    )
    resp = json.loads(written[0].strip())
    assert resp["ok"] is True
    assert resp["result"]["data"]["title"] == "掌握 Spring Cloud 微服务"
    assert len(events) == 1
    assert events[0]["type"] == "PROGRESS"
    assert events[0]["payload"]["stage"] == "business-mutation"
    assert events[0]["payload"]["toolName"] == "learning.goal.create"


def test_governed_update_and_delete_produce_plain_chinese_preview_cards():
    client = JavaBusinessClient("http://127.0.0.1:18081", _allow_test_port=True)
    action_id = "7f9c2e10-81c4-4c9a-9f12-0a8b3d1e5c21"
    exec_id = "11111111-2222-3333-4444-555555555555"

    def fake_request(method: str, path: str, token: str, body: dict | None = None):
        if path == "/api/harness/business/crud/actions/preview":
            return {
                "actionId": action_id,
                "executionId": exec_id,
                "toolName": body["toolName"],
                "toolVersion": 1,
                "riskLevel": "HIGH",
                "status": "WAITING_CONFIRMATION",
                "actionKind": "DELETE" if body["toolName"].endswith(".delete") else "UPDATE",
                "cardTitle": "删除学习资料" if body["toolName"].endswith(".delete") else "修改学习任务",
                "targetTitle": "Spring 事务传播机制笔记",
                "summary": "删除学习资料《Spring 事务传播机制笔记》",
                "displayChanges": [
                    {"label": "资料标题", "before": "Spring 事务传播机制笔记", "after": "将被永久移除"}
                ],
                "confirmText": "确认删除",
                "rejectText": "取消",
                "arguments": body["arguments"],
                "expiresAt": "2026-12-31T23:59:59Z",
            }
        raise AssertionError(f"Unexpected path {path}")

    client._request = fake_request  # type: ignore[method-assign]
    actions = FixtureTaskActions(client)
    view = actions.preview(
        "tok-user",
        "sess-1",
        "turn-1",
        {"materialId": "mat-1"},
        tool_name="materials.delete",
    )

    assert view["actionId"] == action_id
    assert view["toolName"] == "materials.delete"
    assert view["actionKind"] == "DELETE"
    assert view["cardTitle"] == "删除学习资料"
    assert view["targetTitle"] == "Spring 事务传播机制笔记"
    assert view["summary"] == "删除学习资料《Spring 事务传播机制笔记》"
    assert view["confirmText"] == "确认删除"
    assert view["rejectText"] == "取消"
    assert view["displayChanges"] == [
        {"label": "资料标题", "before": "Spring 事务传播机制笔记", "after": "将被永久移除"}
    ]


def test_task_update_fallback_auto_resolves_version_and_builds_human_chinese_overlay():
    client = JavaBusinessClient("http://127.0.0.1:18081", _allow_test_port=True)
    action_id = "7f9c2e10-81c4-4c9a-9f12-0a8b3d1e5c21"
    exec_id = "11111111-2222-3333-4444-555555555555"

    def fake_request(method: str, path: str, token: str, body: dict | None = None):
        if path.startswith("/api/harness/business/crud/"):
            raise BusinessNotFoundError("not on pre-M5 JVM")
        if method == "GET" and path == "/api/learning-tasks":
            return [
                {
                    "id": "task-1",
                    "title": "复习 Spring Boot 事务与幂等性",
                    "status": "TODO",
                    "scheduledDate": "2026-11-22",
                    "version": 3,
                }
            ]
        if method == "POST" and path == "/api/harness/business/task-actions/preview":
            assert body["arguments"]["expectedVersion"] == 3
            return {
                "actionId": action_id,
                "executionId": exec_id,
                "toolName": "learning.task.update",
                "toolVersion": 1,
                "riskLevel": "HIGH",
                "status": "WAITING_CONFIRMATION",
                "summary": "更新学习任务状态为 DEFERRED",
                "arguments": body["arguments"],
                "expiresAt": "2026-12-31T23:59:59Z",
            }
        raise AssertionError(f"Unexpected call {method} {path}")

    client._request = fake_request  # type: ignore[method-assign]
    actions = FixtureTaskActions(client)
    view = actions.preview(
        "tok-user",
        "sess-1",
        "turn-1",
        {"taskId": "task-1", "status": "DEFERRED", "scheduledDate": "2026-11-25"},
    )

    assert view["cardTitle"] == "修改学习任务"
    assert view["targetTitle"] == "复习 Spring Boot 事务与幂等性"
    assert view["summary"] == "把任务《复习 Spring Boot 事务与幂等性》延期到 2026-11-25"
    assert "DEFERRED" not in view["summary"]
    assert view["displayChanges"][0] == {
        "label": "任务状态",
        "before": "待完成",
        "after": "已延期",
    }
