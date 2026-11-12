# M2-J6 R1 返工报告 — MiniMax Code

task_id: m2-j6-leaf-capture-minimax-20261112（返工R1，消息ID m2-j6-r1-dispatch-20261112-01）
Owner: MiniMax Code
日期: 2026-11-12
基线不变: af1462cddf754dc9ec532520dfcf53c15307c163
分支不变: codex/harness-m2-j6-leaf-capture（树 .worktrees/m2-j6-leaf-minimax）
R1交付SHA: 8dba8b7（原报告3a376df保留；仅改原模块/测试 + 本R1报告）

## 审查问题 → 修复对照

1. **close(1)/close(2)后sleep5、timeout0.1 → 1.52秒RuntimeError而非超时结果**
   修复：统一 deadline 体系（results deadline = start+timeout；总 cleanup 界 = deadline+0.5s）。EOF 双流关毕后不再阻塞等进程，wait 阶段若已到 deadline 直接 kill+实际有界 wait，产出 timed_out=True 真实结果。
   证据（真实反例）：`os.close(1); os.close(2); sleep(5)`，timeout=0.1 → **elapsed=0.168s，timed_out=True，rc=-9，waited=True**，界内（≤timeout+2s）。
2. **spawn错误回显argv**
   修复：`_spawn()` 捕获后 `raise RuntimeError("m2_leaf_capture: spawn failed; no result") from None`；read/wait 失败同理 from None。
   证据：喂入 `/no/such/python-secret-path -c pass` → 异常消息 `m2_leaf_capture: spawn failed; no result`，不含路径/命令（echo_safe=True）。新增测试 test_r1_ambient_argv_not_echoed 锁定。
3. **源码未显式 set_blocking(False)**
   修复：两 fd 在 selector 注册前显式 `os.set_blocking(fd, False)`，不再依赖隐式行为。
4. **硬read错当EOF**
   修复：仅 EAGAIN/EWOULDBLOCK/EINTR 视为暂态 continue；其他 OSError 抛固定 RuntimeError from None，不再伪装 EOF。
5. **harvest/finally重复等待可超总界**
   修复：单一 harvest 点；finally 仅在从未收获 returncode 时做一次有界（≤0.2s，受 hard_deadline 封顶）best-effort reap，不再有第二次无界 wait。

## RED/GREEN（cwd=.worktrees/m2-j6-leaf-minimax/agent-service，解释器 m1-zcode/.venv/bin/python）

- 新增真实反例测试：test_r1_close_fds_then_sleep_is_timeout_result、test_r1_ambient_argv_not_echoed、test_r1_exit_before_deadline_not_marked_timeout（v1 下 close-fd 反例即审查复现路径：超 deadline 抛 RuntimeError；v2 转 GREEN）
- GREEN：`pytest tests/integration/test_m2_j6_leaf_capture.py -q` → **20 passed, exit 0**（双cwd可运行：m2-j6 与 m1-zcode 亦验证通过）
- 回归：J5/K6 合跑 → **77 passed, exit 0**

## 边界

- 仍仅合成Python叶子（-c脚本），无子孙/服务/浏览器/JS/旧runner/网络/秘密/安装/配置改动。
- 总界实现为 timeout+0.5s cleanup budget（含kill+实际wait），严于契约 timeout+2s 上限。
- 不证明孙进程/重挂/根SIGKILL/整树回收；无 wholeTreeReclaimed 字段。
