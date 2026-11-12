# M2-J7 MiniMax Code 自查与验收证据（本地交付）

任务：m2-j7-owned-group-minimax-20261112｜Owner：MiniMax Code
执行卡：docs/dispatch/m2-j7-owned-group-minimax-20261112.md
共享契约：docs/dispatch/m2-owned-group-contract-20261112.md
唯一树：/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m2-j7-group-minimax
分支：codex/harness-m2-j7-owned-group｜基线：a6d60428f77bad6da93a8b2e8b0d3e6f376640a1

## 0. 运行前 ACK 与环境核（首步）
- cwd = `/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m2-j7-group-minimax` ✓
- 分支 = `codex/harness-m2-j7-owned-group` ✓
- HEAD 基线 = `a6d60428f77bad6da93a8b2e8b0d3e6f376640a1` ✓
- 预存在无关修改 `backend/mvnw.cmd`（历史排除，本次未触碰、未提交）✓
- pytest 解释器 `/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m1-zcode/.venv/bin/python`（pytest 9.1.1，Python 3.12.13）✓
- SIGCHLD 处置探针：venv 进程内 `signal.getsignal(SIGCHLD) == SIG_DFL (0)`，满足进入门禁 ✓
- 平台 macOS 25.5 arm64：`start_new_session=True` → 直接 child 的 PGID==pid；`os.killpg(pgid,0)` 在组空时抛 `ProcessLookupError`(errno 3=ESRCH)；被 SIGKILL 的 leader 返回真实 code `-9` ✓

## 1. 新增写集（仅本卡授权文件，未触碰四组件/旧runner/服务/浏览器/网络/秘密）
- `agent-service/tests/integration/m2_owned_group.py`（新模块，11,160 B）
- `agent-service/tests/integration/test_m2_j7_owned_group.py`（RED/GREEN 测试，8,630 B）
- `docs/verification/harness/m2-j7-minimax-owned-group-20261112.md`（本证据）
- 四组件 J5/K6/J6/K7 与 J6 内部 Popen 均为只读复用，未修改。

## 2. 遵守的关键契约约束（自检）
- 进入门禁：仅当 `SIGCHLD==SIG_DFL` 才执行，否则固定安全 `RuntimeError` 拒绝；全程不修改全局 signal 配置。
- 仅一个 `Popen(shell=False, stdin=DEVNULL, stdout/stderr=PIPE, start_new_session=True)` 创建受持有直接 child，PGID==pid，保留活对象，无 `with` 隐式 wait。
- 身份保留：靠新建组且直接 child 未 reap 的生命周期；从不调用 `proc.poll/is_running/waitpid` 于发破坏信号之前；仅本调用使用自有句柄 reap。
- 破坏性 `killpg(pgid, SIGKILL)` 严格在首次对 leader 实际 `proc.wait` 之前执行；之后禁止再向该数字组发破坏信号（避免回收后 pgid 复用风险）。
- ESRCH 单独记录，不把发信号成功当退出、不冒充组不存在。
- EOF 仅触发清理，不承诺 parent 自然退出；leader 关流仍运行可被终止并返回其真实负 code（不伪算 exit0）。
- 实际 wait 后允许只读 `os.killpg(pgid,0)` 轮询至同一 cleanup 绝对界：ESRCH→True，存在→False，权限/未知→None；**未用 ECHILD 代替 group absence**（拒绝 D6 草图）。
- `unknown = (not leader_reaped) or (group_absent is not True)`；无 `wholeTreeReclaimed`/孤儿0 等无证结论字段。
- 参数范围沿用 J6（timeout 0.05–5.0，max_bytes 0–65536）；错误固定 `RuntimeError ... from None`，不回显 argv/输出/底层异常。
- 最多两层/≤3 进程的人工合成同组实验；合成子不 setsid 逃逸、无网络/服务/浏览器；仅操作自建组或自有 Popen 句柄，不按名字/端口/PID 扫描；端口 8080/8081/8116/5186 未动；无真实数据/付费/`.env`。

## 3. 命令退出码与实际结果
### 3.1 新 RED/GREEN（cwd=m2-j7-group-minimax）
```
python -m pytest test_m2_j7_owned_group.py -v
-> 12 passed in 1.87s  (exit 0)
```
各组行为：
- G1 正常 leaf：`leader_returncode=0, leader_reaped=True, timed_out=False, cleanup_trigger='streams_closed', signal_attempted=True, group_absent=True, unknown=False`；stdout=`b"LEAF\n"`。
- G2 超时+同组1子（共2进程）：`timed_out=True, cleanup_trigger='deadline', signal_attempted=True, leader_reaped=True, leader_returncode<0`（被 SIGKILL 负码，非伪造0）；`group_absent` 视系统收获情况为 True 或 unknown（honest）。
- G3 早退 leader（rc0）+同组后代持 pipe：`leader_returncode==0` 真实原退出码保留，`timed_out=True, cleanup_trigger='deadline'`；`group_absent` 可 unknown，未造0/整树通过；stdout 含 `b"HOLD"`。
- 进入门禁：非 `SIG_DFL` → 固定 `RuntimeError`（未 spawn）。
- 顺序断言：首个 `killpg(SIGKILL)` 事件索引 < 首个 `proc.wait` 事件索引（signal-before-reap 验证通过）。
- 硬 spawn 失败：固定 `RuntimeError`，消息不含 `secret-spawn-path`。
- 字段形状：9 固定键齐备，无 `wholeTreeReclaimed`；stdout 为 J5 snapshot 形状。

### 3.2 双 cwd 四组件回归
- cwd1（m2-j7 内同目录）：`test_m2_j5_* + test_m2_j6_* + test_m2_k6_* + test_m2_k7_*` → **91 passed in 2.71s (exit 0)**。
- cwd2（规范家树 m2-j6 / m2-k7）：J5+J6 → **42 passed in 1.82s (exit 0)**；K6+K7 → **49 passed in 0.88s (exit 0)**。
- 四组件测试文件未在本卡修改，回归全绿，证明新增文件未引入跨边界破坏。

## 4. 安全清理限制与终态
- 所有破坏信号仅限本调用自有 pgid；不向调用者组/其他组/外部 PID/PGID 发信号；参数不含外部 PID/PGID。
- 总清理界 = results deadline + 2.0s（≤2s 契约上限）；G2 端到端 1.87s 内完成，满足 `dt<=2.6s` 断言。
- finally 仅关闭管道/selector，并在从未取得结果时对单个 leader（单 pid，非组信号）做有界 best-effort reap。
- 外层 Codex/监督者 SIGKILL、组逃逸明确不在本实验覆盖内，不假设自动清理。
- 端口 8080/8081/8116/5186 均未触碰；无网络/秘密/`.env`/原账本/真实数据/付费操作。
- `group_absent` 若因 pgid 复用或系统未及时收获孤儿 zombie 而呈 None/False，一律以 `unknown=True` 诚实声明，不得作为未来浏览器安全门禁通过依据。

## 5. 提交与交付状态
- 本地提交（不 push / 不 merge / 不部署）：见下方 SHA。
- 本卡仅本地提交即停止，待 Codex 独立验收。
- COMMIT_SHA: 6367d7727d9ae1a28e9e8762a7040bece30fe6a4
