# M2-J5 纯内存有界输出缓存组件 — MiniMax Code 验证报告 / 证据

- 项目: StudyPilot
- 消息ID: m2-j5-dispatch-20261111-01
- task_id: m2-j5-bounded-capture-minimax-20261111
- Owner: MiniMax Code（唯一写树/执行范围）
- 实际 cwd / 写树: /Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m2-j5-capture-minimax
- 分支: codex/harness-m2-j5-capture
- 基线 HEAD: 82e1ec2b19d5a19b7e470b1984a7bdea70bb53af（已核对一致）
- 预算: 独立 10 分钟 / 6000 tokens / bridge 600 秒；到点安全停，未循环续预算。

## 交付文件（全部新增，未触碰任何旧 runner/生产/Java/JS/锁/配置/契约/其他树）
1. agent-service/tests/integration/m2_bounded_capture.py
   - 字节数: 3724 ｜ git blob SHA: b323f423df9a0f29fcfcd339948dd39d7d3295a7
2. agent-service/tests/integration/test_m2_j5_bounded_capture.py
   - 字节数: 6612 ｜ git blob SHA: 6c60047d3f29148e6ee855b2c654e463437e8e0c
3. 本验证报告（docs/verification/harness/m2-j5-minimax-bounded-capture-20261111.md）

## 组件实现要点（对照契约 m2-bounded-capture-contract-20261111.md）
- `BoundedCapture(max_bytes: int = 65536)`，`feed(chunk: bytes) -> None`，`snapshot() -> dict`
  - snapshot 固定键: data:bytes, total_bytes:int, retained_bytes:int, dropped_bytes:int
- 容量按原始 bytes 计；tail 保留最近 max_bytes 字节；total 累计；dropped = total - retained。
- 超大单 chunk: 仅取尾部切片，内部容器从不全量复制该巨块（n>=max_bytes 直接 `chunk[-max_bytes:]`）。
- capacity0 合法（全丢弃仍统计）；负/str/float/bool 容量明确拒绝（bool 不被 int 静默接受）。
- chunk 仅 bytes（str/int/None -> TypeError），不解码/替换/脱敏；UTF8 边界切断仍返回原始 bytes。
- 累计输入总量与常驻缓存容量独立；snapshot 返回 bytes 稳定副本，后续 feed 不改变旧快照；
  实例状态完全隔离，无 global 容器。
- 无线程/时间/读流/文件/日志/进程/网络副作用；无生命周期/wholeTreeReclaimed 字段。
- 未接入任何 runner，未复活 K5/Z10/R1，未触碰 Java/Vite/H2/uvicorn/Chrome/Harness/JS/锁/模型/账本/配置。

## 测试执行证据（venv: /Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m1-zcode/.venv/bin/python，pytest 9.1.1，Python 3.12.13）
### RED（组件缺失时，先有效失败）
- 命令: `.venv/bin/python -m pytest test_m2_j5_bounded_capture.py -q`
- 结果: ModuleNotFoundError: No module named 'm2_bounded_capture'；ERROR 1；EXIT=2 ✅ 有效 RED

### GREEN（组件实现后，全绿）
- 命令: `.venv/bin/python -m pytest test_m2_j5_bounded_capture.py -v`
- 结果: 19 passed in 0.05s；EXIT=0 ✅ 全部 GREEN
- 覆盖用例:
  1. 多 chunk 跨界尾字节精确（2/3 chunk）
  2. 单远超容量无换行 chunk：retained 精确 ≤ cap 且 counts 一致
  3. 超大 chunk 仅保留尾部、内部 buf 从不超 cap
  4. capacity0 全丢弃仍计数 / 空 chunk noop / 负·str·float·bool 容量拒绝 / str·int·None chunk 拒绝
  5. UTF8 多字节边界截断仍 bytes 且按 byte 计数 / 精确容量多字节全留
  6. 实例隔离 / 快照稳定副本（旧快照不受后续 feed 与返回值 mutate 影响）
  7. 默认容量 65536 / 累计 500B 输入常驻 ≤8B

## 状态与边界（按条约诚实区分）
- READY：纯内存有界缓存组件通过 19 项行为测试，证明“输出缓存有界”这一单一缺口已消除。
- 未验证（本包不覆盖，不扩成 M2 完成）：真实 PIPE 排空不阻塞、进程回收、runner 接入、脱敏/编码转换/生命周期。
- 未 push / merge / deploy；仅本地新增并提交本卡文件（按授权可提交）。
- 本包为独立非重叠纯内存组件，不复制未验 WIP，不改动其他树。

## ACK
ACK Codex：已读两短文件并按授权在唯一写树执行；RED(EXIT=2) → GREEN(EXIT=0, 19 passed)；
完整 blob SHA 见上；到点保存报告停止，未循环扩预算。
