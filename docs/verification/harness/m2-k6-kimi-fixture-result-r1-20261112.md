# M2-K6 R1 返工 — 验证证据（Kimi Code）

- task_id: `m2-k6-fixture-result-kimi-20261112`
- 返工: R1（消息ID `m2-k6-r1-dispatch-20261112-01`）
- Owner: Kimi Code（原唯一写树/分支不变）
- 写树 cwd: `/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m2-k6-parser-kimi`
- 分支: `codex/harness-m2-k6-result-parser`
- 前候选 HEAD: `9a342a9d3f158042c311236c534109279900ad02`（未验收）
- R1 完成 HEAD: `待提交`
- pytest 解释器: `/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m1-zcode/.venv/bin/python`（Python 3.12.13, pytest 9.1.1）
- 日期/时区: 2026-11-12 (Asia/Taipei)

## 返工范围（对照 Codex 反馈）
原候选 9a342a9 未验收，独立双 cwd 31 pass、service 联合 52 pass、40 报告对照通过，但发现两类缺陷：
1. **容量内深嵌套触发 RecursionError**：容量内 10000 层数组（20001 bytes）触发 C 级 JSON 递归上限，原实现未捕获，裸 `RecursionError` 外泄。需固定安全 `ValueError` / `from None`。
2. **溢出非有限浮点被保留为 inf**：`observed: 1e999 / -1e999` 经标准库静默解析为 `inf` 并被保留。需拒绝解析溢出的非有限数，有限浮点仍保留。

契约 R1 已明确：**不改全局递归限制，仅组件内修复**。

## 新增/修改文件（仅组件 + 原测试 + 新 R1 报告；保留原报告）
1. `agent-service/tests/integration/m2_fixture_result.py`（修改）— 捕获 `RecursionError`→固定 `ValueError`；新增 `_reject_non_finite` 递归遍历拒绝 inf/-inf，有限浮点保留
2. `agent-service/tests/integration/test_m2_k6_fixture_result.py`（修改）— 新增 4 个 R1 用例
3. `docs/verification/harness/m2-k6-kimi-fixture-result-r1-20261112.md`（新增）— 本报告
- 原报告 `docs/verification/harness/m2-k6-kimi-fixture-result-20261112.md` 保留不动。

## 探针（真实行为，先于 RED）
- `json.loads("["*10000 + "0" + "]"*10000)`（20001 bytes，容量内）→ `RecursionError`
- `json.loads("1e999")` → `inf`（finite=False）；`json.loads("-1e999")` → `-inf`；`json.loads("1e308")` → `1e+308`（有限，保留）
- 标准库不识别 `NaN`/`Infinity` 字面量（由 `parse_constant` 已拒）。

## RED（R1 实现前）
新 4 用例在 9a342a9 上：3 失败（深嵌套未转 ValueError、溢出 float 未拒），32 通过。

## GREEN（双 cwd + 受影响 J5）
- cwd A（integration 目录）: `python -m pytest test_m2_k6_fixture_result.py -q` → **35 passed**, EXIT=0
- cwd B（agent-service 根）: `python -m pytest tests/integration/test_m2_k6_fixture_result.py -q` → **35 passed**, EXIT=0
- 受影响 J5: `python -m pytest tests/integration/test_m2_j5_bounded_capture.py -q` → **21 passed**, EXIT=0（无回归）

R1 新增用例：
- `test_deep_array_within_cap_rejected_as_value_error` — 容量内 10000 层数组 → `ValueError`（不再裸 RecursionError）
- `test_overflow_float_rejected` — `1e999` → `ValueError`
- `test_negative_overflow_float_rejected` — `-1e999` → `ValueError`
- `test_finite_float_preserved` — `1.5` / `-3.25` 等有限浮点保留

## 修复要点
- 在 `json.loads` 外层新增 `except RecursionError: raise ValueError(_MSG_INVALID) from None`，与既有 `ValueError`/`JSONDecodeError` 一并抑制底层链，不在异常串回显输入。
- 解析后递归 `_reject_non_finite(doc)`：遇 `float` 且 `not math.isfinite` 即拒；`dict`/`list` 递归；`int`/有限 `float`/str 等原样保留（含任意层嵌套的 overflow 字段）。
- 未引入 `sys.setrecursionlimit` 或任何全局递归限制改动；纯标准库、无副作用。

## 限制与终态
- 仅组件门禁修复；不代表 B1/B2/B3、浏览器或 M2 完成，未接入 runner/JS/生命周期。
- 纯内存 pytest；无 I/O/线程/网络/子进程/服务/浏览器；未访问端口或 .env/秘密。
- 仅本返工受影响文件本地提交，不 push/merge/deploy。结果保存即停止，交 Codex 独立验收，不自发后续任务。
