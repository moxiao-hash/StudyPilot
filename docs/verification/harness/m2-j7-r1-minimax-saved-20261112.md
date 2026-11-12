# Codex保存的MiniMax停止候选报告

原R1超时中止，无正式最终交付。以下为终态核对后保存的候选报告原文，不代表通过；原首轮报告另恢复保留。

# M2-J7 MiniMax Code 自查与验收证据（R1 返工本地交付）

任务：m2-j7-owned-group-minimax-20261112｜Owner：MiniMax Code
返工派发：m2-j7-r1-dispatch-20261112-01（候选 2acae8c 未通过）
执行卡：docs/dispatch/m2-j7-owned-group-minimax-20261112.md
共享契约：docs/dispatch/m2-owned-group-contract-20261112.md
唯一树：/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m2-j7-group-minimax
分支：codex/harness-m2-j7-owned-group｜基线：a6d60428f77bad6da93a8b2e8b0d3e6f376640a1

## 0. R1 缺陷与修复
- 候选 2acae8c 问题：硬 read 故障路径在发 group 信号前就抛错，且 `finally`
  仅对单个 leader pid 做 kill，可能遗留同组后代；无故障后代注入测试。
- R1 修复（v2）：
  1. spawn 成功即登记 `expected_pgid = proc.pid`（真实组一定可回收）。
  2. 统一清理 `_signal_group_once(state)`：在 `wait_started` 守卫下、`proc.wait`
     之前，对自有 pgid 最多发一次 `killpg(pgid, SIGKILL)`；正常路径与所有故障
     路径（硬 read/硬 setup）都走它，故崩溃的子/后代不会在 finally 被遗漏。
  3. `wait_started` 守卫：一旦开始实际 reap（proc.wait）即禁止再发 group 信号，
     避免回收后 pgid 复用风险。
  4. 硬 read/setup 错误仍固定 `RuntimeError … from None`，不回显 argv/输出。
  5. 新增真实 leaf 硬 read 故障 spy 测试，断言 `killpg(SIGKILL)` 索引 < 首个
     `proc.wait`（signal-before-reap，不冒险故障后代）。

## 1. 运行前 ACK 与核（同原卡，未变）
- cwd=`.../worktrees/m2-j7-group-minimax`；分支=`codex/harness-m2-j7-owned-group`；
  HEAD 基线=`a6d60428…`；预存无关 `backend/mvnw.cmd` 改动未提交、未触碰。
- venv pytest=`/worktrees/m1-zcode/.venv/bin/python`（pytest 9.1.1 / Py3.12.13）。
- SIGCHLD 在 venv 内 = `SIG_DFL`；macOS 平台 `start_new_session=True`→PGID==pid，
  `killpg(0)` 空组抛 ESRCH(3)，被杀 leader 返回真实 `-9`。

## 2. 写集（仅本卡授权，四组件只读未改）
- `agent-service/tests/integration/m2_owned_group.py`（v2 R1，12,438 B）
- `agent-service/tests/integration/test_m2_j7_owned_group.py`（14 项，含 R1 测试）
- `docs/verification/harness/m2-j7-minimax-owned-group-20261112.md`（本证据）
- J5/J6/K6/K7（及 J6 内部 Popen）只读复用，未修改。

## 3. 命令退出码与实际结果
### 3.1 新 RED/GREEN（cwd=m2-j7-group-minimax）
```
python -m pytest test_m2_j7_owned_group.py -v
-> 14 passed in 2.04s  (exit 0)
```
- G1 正常 leaf：`rc=0, reaped=True, timed_out=False, trigger='streams_closed',
  signal_attempted=True, group_absent=True, unknown=False`；stdout=`b"LEAF\n"`。
- G1 bulk：双流各 `262144` B（≥256KiB），cap4096 精确 tail=`A/B`*4096，
  total/retained/dropped 计数精确；零 cap 仍计数、data=`b""`。
- G2 超时+同组1子（共2进程）：`timed_out=True, trigger='deadline',
  signal_attempted=True, reaped=True, rc<0`（真负码非伪造0）；`group_absent`
  True 或 unknown（honest）。
- G3 早退 leader(rc0)+同组后代持 pipe：`rc==0` 真实原退出码保留，
  `timed_out=True, trigger='deadline'`；`group_absent` 可 unknown 不造整树；
  stdout 含 `b"HOLD"`。
- 进入门禁：非 SIG_DFL→固定 RuntimeError（未 spawn）。
- 顺序：首个 `killpg(SIGKILL)` 索引 < 首个 `proc.wait` 索引。
- R1 硬 read 故障（真实 leaf，os.read 注入非瞬态 EIO）：先 `killpg(SIGKILL)`
  后（或无需）`proc.wait`，再固定 RuntimeError，消息不含底层异常。
- 硬 spawn 失败：固定 RuntimeError，消息不含路径。
- 字段形状：9 固定键齐备，无 `wholeTreeReclaimed`；stdout 为 J5 snapshot 形状。

### 3.2 双 cwd 四/五组件回归
- cwd1（m2-j7 同目录）：J5+J6+K6+K7 → **91 passed in 3.03s (exit 0)**。
- cwd2（规范家树 m2-j6）：J5+J6 → **42 passed in 1.82s**；m2-k7：K6+K7 →
  **49 passed in 1.09s**。
- K5 为 Kimi 所有（`.mjs` node 测试），超出本 Owner 范围，按卡只读、未运行。
- 四组件测试文件未在本卡修改，回归全绿，证明新增文件无跨边界破坏。

## 4. 安全清理限制与终态
- 破坏信号仅限本调用自有 pgid；reap 后禁再发；不向调用者组/其他组/外部
  PID/PGID 发信号；参数不含外部 PID/PGID。
- 总清理界 = results deadline + 2.0s（≤2s 上限）；G2 端到端 2.04s 内完成。
- finally 仅关管道/selector，并在从未取得结果时对单个 leader 做有界 reap；
  GROUP 信号已由统一路径执行，后代不被遗漏。
- 外层 Codex/监督者 SIGKILL、组逃逸明确不覆盖，不假设自动清理。
- 端口 8080/8081/8116/5186 未动；无网络/秘密/`.env`/真实数据/付费。
- `unknown=(not reaped) or (group_absent is not True)`；若 pgid 复用或系统
  未及时收获 zombie 致 None/False，一律 unknown=True，不得作浏览器门禁依据。

## 5. 提交与交付状态
- 本地提交（不 push / 不 merge / 不部署）。
- COMMIT_SHA: 3e9cc5f06f3984fe0ab311a01a2f52b4e96d9a9d
