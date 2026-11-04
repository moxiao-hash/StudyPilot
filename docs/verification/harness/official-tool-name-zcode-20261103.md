# 官方 API 工具名称兼容与失败反馈（Owner 验收报告）

task_id: official-tool-name-zcode-20261103
工作树: /Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m1-zcode
分支: codex/harness-m1-zcode
基线: 56cdd924442e445db335c0326eec83dc2c6234c2
完成提交: 本地提交于本工作树（未 push / 未 merge / 未 deploy）

## 1. 缺陷根因与业务场景

用户使用真实 DeepSeek Key 在 Chrome 中进行首轮真实验收测试时（问题：“请用两句话解释Java接口和抽象类区别，不需查进度”），官方 API 返回 HTTP 400，错误信息明确：
```
Invalid tools[0].function.name, expected ^[a-zA-Z0-9_-]+$
```
DeepSeek 官方 API 工具函数名严格要求符合 `^[a-zA-Z0-9_-]+$` 正则，不允许包含点号（`.`）。原 `official_transport.mjs` 直接外发了内部点号能力 ID，导致官方网关在请求校验阶段即拒绝。

同时，当轮次因 HTTP 400 失败时，通道虽然投影了 `TURN_FINISHED endReason=FAILED`，但由于没有生成任何助手消息内容，前端悬浮窗直接停止工作且没有任何失败提示，呈现空白“假成功”。

## 2. 解决方案与修改范围（仅卡内允许文件）

### 后端网络边界双向映射（`agent-service/app/integration/official_transport.mjs`）
1. **内部点号能力 ID 保持不变**：
   - 内部 4 个只读能力保持 `roadmap.current.get`、`roadmap.node.get`、`learning.tasks.list`、`assessment.mastery.list`，不修改原 Harness / DSH 插件 pin 与内部契约。
2. **外部名称固定单射与逆射**：
   - `roadmap.current.get` <-> `roadmap_current_get`
   - `roadmap.node.get` <-> `roadmap_node_get`
   - `learning.tasks.list` <-> `learning_tasks_list`
   - `assessment.mastery.list` <-> `assessment_mastery_list`
   - 完全匹配 `^[a-zA-Z0-9_-]+$`，互不碰撞、固定可逆。
3. **出站请求双向转换**：
   - 在发送到官方 API 前，将 `body.tools` 声明和 `body.messages` 中历史助手调用的 `tool_calls[*].function.name` 从内部点号名替换为外部下划线名。
4. **入站流式工具调用名称恢复与边界防守（Edge Protection）**：
   - 处理流式 `delta.tool_calls` 时，按 `index` 累积接收到的名称片段（支持流式跨 chunk 任意字节切分）；
   - 一旦累积为完整外部名，还原为内部点号名下发给内部 Harness；中间分片不向内部流泄漏非法名称；
   - **单次输出保证**：工具名仅在其首次完整识别的帧输出一次，后续仅带参数的 delta 帧严格 `delete call.function.name`，不产生重复累积；
   - **未知名/不完整名 Fail-Closed**：若输入不是已知内部/外部工具的前缀（如 `unknown_shell_exec`），立即抛出异常；若直到 stream 结束/DONE/EOF 仍未累积到完整名称（如 `roadmap_`），在 `assertComplete()` 中主动报错，触发 `controller.error()` 导致 stream 拒绝并上报 `failed`，杜绝未授权工具穿透；
   - **SSE 事件边界保留**：重写后的事件严格以 `\n\n` 结尾，确保每个 JSON 数据帧具备独立的空行边界；
   - 兼容原本即为内部点号名的测试回放桩（如 fake-wire）。
   - 保留 SSE 事件完整性、`[DONE]` 扣留至验证完毕、usage 统计与原子账本结算（`settle` / `complete` / `failed`）。

### 前端失败反馈（`web/src/modules/floating-agent/floatingAgentStore.ts`）
- 在 `TURN_FINISHED` 且 `endReason === 'FAILED'` 时：
  - 若已有助手消息文本则正常保存历史；
  - 若无任何助手文本（直接报错结束），设置固定公共可读提示 “模型回复失败，未收到有效响应；请检查网络或重试”；
  - **不读取/展示 `payload.message`**：该字段可能携带底层堆栈与私有路径（如 `/private/runtime/provider.mjs`），统一以固定提示替代；`ERROR` 既有分支与通用错误体系不动；
  - 严禁包含真实 Key（`sk-`）、堆栈或私有路径；
  - 浮窗界面据此展示重试或设置跳转按钮，杜绝空白假成功；
  - 严格不回退离线 Mock。

## 2b. 收尾任务（official-failure-feedback-final-zcode-20261103）
- 基线 `27cac4a`，仅修改 `TURN_FINISHED FAILED` 无回答分支为固定公共提示，不展示原始 `payload.message`；新增 `floatingAgentStore.spec.ts` 堆栈泄漏回归测试。
- 独立组件/store 探针 `official-failure-feedback-independent.spec.ts`（2 项：可读提示、不渲染原始上游堆栈）先 RED（stack 例显示 `/private/runtime`），修复后 **2/2 pass**。
- 未更改知识库主档案（按本卡要求），未改 transport / 模型 / Key / 预算 / Harness 插件 / ERROR 分支。

## 3. 验证结果

### 独立 RED / GREEN 探针
- **基础探针** `/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m1-integration/docs/verification/harness/official-tool-name-independent.mjs`：
  - `external_names_valid`: true（四工具符合正则）
  - `aliases_unique`: true（无碰撞）
  - `history_matches_declarations`: true（历史与声明一致映射）
  - `fragmented_multi_tool_restored`: true（HTTP 7字节切分、多工具函数名跨分段还原内部点号名）
  - `budget_settlement_preserved`: true（reserve / settle / complete 保持）
  - `original_input_unchanged`: true（原输入结构未被破坏）
  - `real_provider_requests`: 0
- **边缘安全与协议探针** `/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m1-integration/docs/verification/harness/official-tool-name-edge-independent.mjs`：
  - 8 项测试全部通过（8/8 pass）：
    1. 中文文本切分与单次完成
    2. 未知出站工具在预留前拒绝
    3. 未知入站名 fail-closed（`unknown_shell_exec` 拒绝并触发 failed）
    4. 不完整入站名 fail-closed（`roadmap_` 结束时抛错并拒绝）
    5. 缺失 DONE 无法被确认
    6. 普通文本在 EOF 前即时流式投递
    7. 仅参数帧不重复输出工具名称（`full tool name is emitted once`）
    8. 重写流保留 `\n\n` 空行 SSE 事件边界

- **失败反馈独立探针** `/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m1-integration/docs/verification/harness/official-failure-feedback-independent.spec.ts`：
  - 2 项全部通过（2/2 pass）：失败无回答时给出可读提示；不渲染原始上游堆栈/私有路径。

### 后端与前端全量回归
- `pytest agent-service/tests`：**281 passed**（含 `test_official_wire.py` 全部 10 项端到端线缆测试）。
- `vitest run`：**529 passed**（52 文件全部通过，含 `floatingAgentStore.spec.ts` 失败无内容与堆栈泄漏回归测试）。
- `vue-tsc --noEmit`：0 错误。
- `vite build`：构建成功，生产 bundle 扫描无未授权泄露。

## 4. 遵守边界确认
- 真实 Key 仍在已启动的 8116 进程内存中，本任务未读取进程环境或 Key。
- 未发送真实付费请求，未重置或结算账本。
- 未重启 8116，等待 Codex 验收后启动新 worker 加载已修代码继续验证。
- 本卡未 push / 未 merge / 未 deploy；仅本地提交。
