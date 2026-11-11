# M2-J5 R1 限返工验证报告 / 证据（MiniMax Code）

- 项目: StudyPilot
- 消息ID: m2-j5-r1-dispatch-20261111-01
- task_id: m2-j5-bounded-capture-minimax-20261111
- Owner: MiniMax Code（唯一写树/执行范围）
- 实际 cwd / 写树: /Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m2-j5-capture-minimax
- 分支: codex/harness-m2-j5-capture
- 复核基线 HEAD: 2e8561c28249433299ec0d73bb9d825bc860dde0（与派发一致，未验收候选）
- 预算: 独立 4 分钟 / 2500 tokens / 240 秒；到点安全停，未循环续预算。
- 本文件为新增 R1 报告，不覆盖原 J5 报告与历史日志。

## 本包改动的 Owner 文件（仅组件 + 原测试，未触碰其他树/runner/Java/JS/锁/配置/契约）
1. agent-service/tests/integration/m2_bounded_capture.py（组件：严格 bytes-only）
2. agent-service/tests/integration/test_m2_j5_bounded_capture.py（测试：cwd 稳健定位 + 回归）
3. 本 R1 报告 docs/verification/harness/m2-j5-r1-minimax-bounded-capture-20261111.md

## Codex R1 复查要点与整改
- 原候选 2e8561c：feed 接受 bytearray(memoryview 同理) 且 bytes(chunk) 整块复制，违反“仅 bytes”契约。
- 整改 1（契约）：feed 仅接受精确 `bytes` 类型（`type(chunk) is not bytes` 即拒绝），bytearray / memoryview / 其他一律 TypeError，且在更新 total/data 之前拒绝（拒绝前 state 不变）。
- 整改 2（定位）：测试在文件顶部按 `__file__` 目录将 integration 目录插入 sys.path，不依赖外部 PYTHONPATH；从 `agent-service` 根与 `integration` 目录均可收集运行，原 ModuleNotFoundError 已消除。

## 测试执行证据（venv: /Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m1-zcode/.venv/bin/python，pytest 9.1.1，Python 3.12.13）
### RED（整改前，从两个 cwd 均有效失败：bytearray 反例）
- integration cwd: `python -m pytest test_m2_j5_bounded_capture.py -q` → 1 failed, 20 passed, EXIT_INT=1（bytearray 未被拒绝：Failed DID NOT RAISE TypeError）✅ 有效 RED
- agent-service 根 cwd: `python -m pytest tests/integration/test_m2_j5_bounded_capture.py -q` → 1 failed, 20 passed, EXIT_ROOT=1 ✅ 有效 RED（且模块定位已可用，无 ModuleNotFoundError）

### GREEN（整改后，两个 cwd 均全绿）
- integration cwd: 21 passed, EXIT_INT=0 ✅
- agent-service 根 cwd: 21 passed, EXIT_ROOT=0 ✅
- 新增回归用例:
  - test_feed_bytearray_rejected_and_state_unchanged：bytearray(b"cd") 抛 TypeError，且 before==after（total_bytes/data 不变）
  - test_feed_memoryview_rejected_and_state_unchanged：memoryview(b"cd") 抛 TypeError，状态不变

## 状态与边界（诚实区分）
- READY（R1 两项整改）：严格 bytes-only 拒绝 bytearray/memoryview 且拒绝前 state 不变；测试从 agent-service 根与 integration 目录均可稳健运行，不依赖 PYTHONPATH。
- 未改变原 J5 已验证的内存有界行为（tail/counts/UTF8/容量/隔离等 19 项仍通过，新增 2 项回归，共 21）。
- 本包仍不验证真实 PIPE 排空不阻塞、进程回收、runner 接入、脱敏/编码转换/生命周期。
- 未 push / merge / deploy；仅本地提交本 Owner 文件（写树内预先存在的 backend/mvnw.cmd 改动非我所为，未纳入）。

## ACK
ACK Codex：已读原卡末 R1 段落，按授权在唯一写树执行；RED(EXIT=1 双 cwd) → GREEN(EXIT=0 双 cwd, 21 passed)；
从 service 根与 integration 目录均验证真实退出码；4 分钟到点保存报告停止，未循环扩预算。
