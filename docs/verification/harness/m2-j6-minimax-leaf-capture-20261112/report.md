# M2-J6 有界真实PIPE与直接叶子wait验证 — MiniMax Code 报告

task_id: m2-j6-leaf-capture-minimax-20261112
Owner: MiniMax Code
日期: 2026-11-12

## 终态

- 工作树: /Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m2-j6-leaf-minimax
- 分支: codex/harness-m2-j6-leaf-capture
- 基线: af1462cddf754dc9ec532520dfcf53c15307c163
- 交付SHA: 077e6cb58b3b4957b2fcc7e3f327dcb497564e87（本地提交，未push/merge/deploy）

## 写集（全部新增，未触碰已有文件）

- agent-service/tests/integration/m2_leaf_capture.py
- agent-service/tests/integration/test_m2_j6_leaf_capture.py
- docs/verification/harness/m2-j6-minimax-leaf-capture-20261112/（本报告）

## RED/GREEN 命令与退出码

命令（每命令显式cwd）：

```
cd /Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m2-j6-leaf-minimax/agent-service
/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m1-zcode/.venv/bin/python -m pytest tests/integration/test_m2_j6_leaf_capture.py -x -q
```

- RED（模块未实现时）: ModuleNotFoundError: No module named 'tests.integration.m2_leaf_capture'（收集失败，RED 有效）
- GREEN（实现后）: 17 passed, exit=0
- 回归（J5/K6 只读复用不破坏）: 74 passed, exit=0（test_m2_j6_leaf_capture.py + test_m2_j5_bounded_capture.py + test_m2_k6_fixture_result.py）

## 四类行为组真实证据（合成 Python 叶子，仅叶子进程，无子孙）

解释器: /Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m1-zcode/.venv/bin/python (Python 3.12.13)

1. 双流大量无换行输出（各 ≥512KiB）：
   - stdout total_bytes=524288, retained=4096, dropped=518192, tail 全 'A'
   - stderr total_bytes=524288, retained=4096, dropped=518192, tail 全 'B'
   - 无 PIPE 死锁，max_bytes=0 时 total 仍精确计数且 data 为空；max_bytes=16 时 tail 精确。
2. 超时叶子：先 flush 双流小标记再 sleep(60)，timeout=1.0s：
   - 实测 elapsed=1.033s（<= timeout+2s），timed_out=True, returncode=-9（SIGKILL 后实际 wait 收获）, waited=True
   - stdout/stderr 标记均可见。
3. 正常分类：exit 0 与 exit 7 均正确分类，timed_out=False，waited=True，空输出计数=0。
4. 参数校验（spawn 前拒绝，未启动子进程）：argv 非 list/空/空项/非 str 项、timeout bool/越界（0.01、6.0）、max_bytes bool/-1/float 均 TypeError 或 ValueError。

## 实现要点（对照契约）

- 只 shell=False；stdin=DEVNULL；stdout/stderr=PIPE；monotonic 截止。
- 标准库 selectors（DefaultSelector）+ 非阻塞 os.read 固定 65536 字节 chunk，双流同轮排空，不读一行等换行，不 communicate 无界收集。
- 复用 J5 已验 BoundedCapture（只读 import，源码未改），每流独立实例，内存 tail<=cap，total/dropped 精确。
- 超时路径：kill 后用自建 Popen 句柄实际 wait（grace 1.5s），收获真实 returncode 才返回；wait 失败抛固定 RuntimeError，不返回虚假结果。
- 异常/超时清理只在 finally 内操作自建句柄：关闭自建管道与 selector，kill+wait 自建叶子；不按端口/名字/PID 扫描，不碰其他任务。
- 返回字段固定：returncode, timed_out, waited, stdout, stderr（BoundedCapture.snapshot 字典）。无 wholeTreeReclaimed 字段。
- 无新线程、无第三方依赖、无网络、无秘密读写、未安装任何依赖、未改模型/锁/配置文件。

## 已知边界（本卡不证明）

- backend/mvnw.cmd 出现未提交的 "M" 状态：经字节级对比，工作区内容与 HEAD 完全一致（8481字节 IDENTICAL），差异仅为仓库 text 属性在 checkout 时的 CRLF/LF eol 归一化伪差异，非本卡写入，未纳入任何提交，契约本就不纳入该历史文件。

- 不证明孙进程、重挂（re-parenting）、根 SIGKILL、整树回收。
- 不接入旧 runner / JS / Z10；未启动浏览器、Java、Vite、uvicorn 或任何业务服务；未触碰 8080/8081/8116/5186 端口。
- 合成叶子仅为 Python 解释器 -c 短脚本；不用于真实命令或服务。
- 证据仅含计数与合成结果，未输出 raw stdout/stderr 内容。
