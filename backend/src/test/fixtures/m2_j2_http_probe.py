#!/usr/bin/env python3
"""M2-J2 独立 HTTP 自测探针（MiniMax Owner，仅测试夹具）。

用途：由 M2HarnessHttpFixtureIT 通过 stdin 交接一份 JSON 后运行，独立验证
真实回环 HTTP 下的身份来源、四 READ 工具、路线→节点与双用户隔离。

约束：
- 仅使用 Python 标准库，不依赖第三方包、不调用模型、不访问真实业务库。
- 只从 stdin 读取一次 JSON；绝不回显输入、请求头或凭据。
- stdout 只输出无凭据的证据摘要；stderr 只输出脱敏错误类型。
- 任一检查失败均以非 0 退出，便于 JUnit 真实失败（不 skip、不假成功）。
"""

import json
import sys
import urllib.error
import urllib.request

EXPECTED_TOOLS = {
    "roadmap.current.get",
    "roadmap.node.get",
    "learning.tasks.list",
    "assessment.mastery.list",
}


def request(base_url, path, token=None, method="GET", body=None):
    url = base_url + path
    headers = {}
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8")
        try:
            parsed = json.loads(raw) if raw else None
        except ValueError:
            parsed = None
        return err.code, parsed


def invoke(base_url, tool_name, token, arguments=None):
    return request(
        base_url,
        "/api/harness/business/tools/%s/invoke" % tool_name,
        token=token,
        method="POST",
        body={"arguments": arguments or {}},
    )


def main():
    checks = []

    def record(name, ok, detail=""):
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    try:
        payload = json.load(sys.stdin)
    except ValueError:
        print(json.dumps({"status": "fail", "checks": [
            {"name": "handoff_json", "ok": False, "detail": "invalid stdin json"}
        ]}))
        return 1

    protocol = payload.get("protocol")
    base_url = payload.get("baseUrl") or ""
    alice = payload.get("alice") or {}
    bob = payload.get("bob") or {}
    expected = payload.get("expected") or {}

    alice_token = alice.get("token")
    alice_owner = alice.get("ownerId")
    bob_token = bob.get("token")
    bob_owner = bob.get("ownerId")
    expected_node = expected.get("nodeId")

    if not (protocol and base_url and alice_token and bob_token
            and alice_owner and bob_owner and expected_node):
        print(json.dumps({"status": "fail", "checks": [
            {"name": "handoff_fields", "ok": False, "detail": "missing required field"}
        ]}))
        return 1

    # 1) 未携带 Bearer Token 时三个入口必须 401
    unauth = [
        request(base_url, "/api/harness/business/identity")[0],
        request(base_url, "/api/harness/business/tools")[0],
        invoke(base_url, "roadmap.current.get", None)[0],
    ]
    record("no_token_401", unauth == [401, 401, 401], "statuses=%s" % (unauth,))

    # 2) Alice 身份必须来自真实 principal，并只暴露四个工具
    status, identity = request(base_url, "/api/harness/business/identity", alice_token)
    allowed = (identity or {}).get("allowedTools") or []
    record(
        "alice_identity",
        status == 200
        and (identity or {}).get("ownerId") == alice_owner
        and set(allowed) == EXPECTED_TOOLS,
        "status=%s tools=%s" % (status, len(allowed)),
    )

    # 3) 工具目录恰好四个 READ
    status, catalog = request(base_url, "/api/harness/business/tools", alice_token)
    catalog = catalog or []
    names = {item.get("name") for item in catalog}
    effects = {item.get("effect") for item in catalog}
    record(
        "tools_catalog",
        status == 200 and names == EXPECTED_TOOLS and effects == {"READ"},
        "status=%s count=%s" % (status, len(catalog)),
    )

    # 4) Alice 路线真实可读，且与交接节点一致
    status, roadmap = invoke(base_url, "roadmap.current.get", alice_token)
    data = (roadmap or {}).get("data") or {}
    stages = data.get("stages") or []
    first_node = ""
    if stages and (stages[0].get("nodes") or []):
        first_node = stages[0]["nodes"][0].get("id") or ""
    record(
        "alice_roadmap",
        status == 200 and first_node == expected_node,
        "status=%s stages=%s" % (status, len(stages)),
    )

    # 5) 合法节点真实可读
    status, node = invoke(base_url, "roadmap.node.get", alice_token, {"nodeId": expected_node})
    record(
        "alice_node",
        status == 200 and ((node or {}).get("data") or {}).get("id") == expected_node,
        "status=%s" % status,
    )

    # 6) Bob 身份独立
    status, bob_identity = request(base_url, "/api/harness/business/identity", bob_token)
    record(
        "bob_identity",
        status == 200 and (bob_identity or {}).get("ownerId") == bob_owner
        and bob_owner != alice_owner,
        "status=%s" % status,
    )

    # 7) Bob 看不到 Alice 的路线与节点
    status, bob_roadmap = invoke(base_url, "roadmap.current.get", bob_token)
    bob_data = (bob_roadmap or {}).get("data")
    record(
        "bob_roadmap_isolated",
        status == 200 and bob_data is None,
        "status=%s" % status,
    )
    bob_node_status, _ = invoke(base_url, "roadmap.node.get", bob_token, {"nodeId": expected_node})
    record("bob_node_isolated", bob_node_status == 404, "status=%s" % bob_node_status)

    # 8) 任务隔离：Alice 有合成任务，Bob 为空
    status, alice_tasks = invoke(base_url, "learning.tasks.list", alice_token)
    alice_count = len((alice_tasks or {}).get("data") or [])
    status_b, bob_tasks = invoke(base_url, "learning.tasks.list", bob_token)
    bob_count = len((bob_tasks or {}).get("data") or [])
    record(
        "tasks_isolated",
        status == 200 and status_b == 200 and alice_count >= 1 and bob_count == 0,
        "alice=%s bob=%s" % (alice_count, bob_count),
    )

    # 9) 掌握度工具真实返回数组
    status, mastery = invoke(base_url, "assessment.mastery.list", alice_token)
    record(
        "mastery_read",
        status == 200 and isinstance((mastery or {}).get("data"), list),
        "status=%s" % status,
    )

    ok = all(item["ok"] for item in checks)
    print(json.dumps({
        "status": "ok" if ok else "fail",
        "protocol": protocol,
        "checks": checks,
    }, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # 脱敏：只暴露异常类型，不输出输入或请求头
        print(json.dumps({"status": "fail", "checks": [
            {"name": "probe_exception", "ok": False, "detail": type(exc).__name__}
        ]}))
        sys.exit(1)
