# M2-K6 纯内存 helper JSON 结果解析组件 — 验证证据（Kimi Code）

- task_id: `m2-k6-fixture-result-kimi-20261112`
- Owner: Kimi Code（唯一写树，单 Owner）
- 写树 cwd: `/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m2-k6-parser-kimi`
- 分支: `codex/harness-m2-k6-result-parser`
- 基线 HEAD: `7b877342e47cccf13cb338e8ebe4733c86e193b3`
- 任务卡: `../../../../m1-integration/docs/dispatch/m2-k6-fixture-result-kimi-20261112.md`
- 共享契约: `../../../../m1-integration/docs/dispatch/m2-fixture-result-contract-20261112.md`
- pytest 解释器: `/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m1-zcode/.venv/bin/python`（Python 3.12.13, pytest 9.1.1）
- 日期/时区: 2026-11-12 (Asia/Taipei)

## 新增文件（仅本卡 3 文件，唯一写集）
1. `agent-service/tests/integration/m2_fixture_result.py` — 纯标准库组件，`parse_fixture_result(data: bytes, *, truncated: bool=False) -> dict`
2. `agent-service/tests/integration/test_m2_k6_fixture_result.py` — RED/GREEN 测试（双 cwd 可跑）
3. `docs/verification/harness/m2-k6-kimi-fixture-result-20261112.md` — 本报告

未修改任何已有代码/契约/配置/锁/模型；未接入 runner、未修 JS/Z10、未启服务/浏览器/子孙进程。
（写树内预先存在 `backend/mvnw.cmd` 修改，属历史差异，本提交按卡要求不包含。）

## 组件行为（照契约）
- `data` 须为精确 `bytes`；`truncated` 须为精确 `bool`，否则 `TypeError`（固定安全消息）。
- `truncated=True` → `ValueError`（有界 tail 不当完整结果）。
- 原始输入 > 65536 字节 → `ValueError`。
- 严格 UTF-8（无 BOM）；整文档 JSON 解析，允许前后空白/pretty 多行；不容忍前缀日志/尾部垃圾/第二文档。
- 拒绝 NaN/Infinity 与任意层重复键。
- 解析/校验失败固定 `ValueError` 消息，不回显原始输入或 `JSONDecodeError`，`from None` 抑制底层链。
- 顶层须 dict；`checks` 须非空 dict、非空 str 键、精确 bool 值。
- `passed`/`total` 须精确 int（拒 bool）；`total == len(checks)`，`passed == True 个数`。
- `status` 须 `'ok'`（全真）或 `'fail'`（任一假）且一致；合法 `fail` 原样返回，绝不升级为 ok。
- 额外字段（observed、contextsClosed 等）保留，不把 contextsClosed 当清理证明。
- 合成数据仅驻测试内存；异常 str 与 `format_exception` 含合成秘密标记断言为否。

## RED（实现前）
组件文件缺失，收集期 `ModuleNotFoundError: No module named 'm2_fixture_result'`，EXIT=2。

## GREEN（双 cwd）
- cwd A（integration 目录）: `python -m pytest test_m2_k6_fixture_result.py -q` → **31 passed**, EXIT=0
- cwd B（agent-service 根）: `python -m pytest tests/integration/test_m2_k6_fixture_result.py -q` → **31 passed**, EXIT=0

测试覆盖（共 31）：
- 合法 pretty 多行 / 单行前后空白 / 合法 fail 原样返回 / 额外字段保留
- `data` 非 bytes（str/bytearray）→ TypeError；`truncated` 非 bool / True → TypeError / ValueError
- 超限 (>65536) → ValueError；精确 65536 → 接受
- 非法 UTF-8 / 前缀日志 / 第二文档 / 尾部垃圾 / 顶层数组 / 顶层标量 → ValueError
- 缺 checks / 空 checks / 空 str 键 / 非 bool 值 / bool 计数 / total 或 passed 为 bool / 计数不符 / 状态不符 → ValueError
- 重复键 / NaN / Infinity → ValueError
- 合成秘密标记不出现在异常 str 与 `format_exception`

> 说明：原设想的“非 str check 键拒绝”经核对不可由合法 JSON 表达（JSON 对象键恒为 str，`{1:true}` 序列化后键为 `"1"` 字符串，组件正确接受）。该情形改为 `test_numeric_looking_key_is_accepted_as_str`，非-str 守卫保留为纯防御。

## 限制与终态
- 仅组件门禁：不代表 B1/B2/B3、浏览器或 M2 整体完成，未接入任何 runner/JS/生命周期。
- 纯内存 pytest；无 I/O、线程、网络、子进程、副作用；未访问任何端口或 .env/秘密。
- 仅本卡新增 Owner 文件本地提交，不 push/merge/deploy。
- 结果保存即停止，等待 Codex 独立验收；不自发后续任务。
