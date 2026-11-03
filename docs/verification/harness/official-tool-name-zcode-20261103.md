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
4. **入站流式工具调用名称恢复**：
   - 处理流式 `delta.tool_calls` 时，按 `index` 累积接收到的名称片段（支持流式跨 chunk 任意字节切分）；
   - 一旦累积为完整外部名，还原为内部点号名下发给内部 Harness；中间片段不向内部流泄漏非法名称；
   - 兼容原本即为内部点号名的测试回放桩（如 fake-wire）。
   - 保留 SSE 事件完整性（`data: ...\n\n`）、`[DONE]` 扣留至验证完毕、usage 统计与原子账本结算（`settle` / `complete` / `failed`）。

### 前端失败反馈（`web/src/modules/floating-agent/floatingAgentStore.ts`）
- 在 `TURN_FINISHED` 且 `endReason === 'FAILED'` 时：
  - 若已有助手消息文本则正常保存历史；
  - 若无任何助手文本（直接报错结束），主动设置 `lastError` 为可读失败提示（“模型回复失败，未收到有效响应；请检查网络或重试”）；
  - 严禁包含真实 Key（`sk-`）或堆栈；
  - 浮窗界面据此展示重试或设置跳转按钮，杜绝空白假成功；
  - 严格不回退离线 Mock。

## 3. 验证结果

### 独立 RED / GREEN 探针
- 运行集成树独立探针 `/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m1-integration/docs/verification/harness/official-tool-name-independent.mjs`：
  - `external_names_valid`: true（四工具符合正则）
  - `aliases_unique`: true（无碰撞）
  - `history_matches_declarations`: true（历史与声明一致映射）
  - `fragmented_multi_tool_restored`: true（HTTP 7字节切分、多工具函数名跨分段还原内部点号名）
  - `budget_settlement_preserved`: true（reserve / settle / complete 保持）
  - `original_input_unchanged`: true（原输入结构未被破坏）
  - `real_provider_requests`: 0

### 后端与前端全量回归
- `pytest agent-service/tests`：**281 passed**（含 `test_official_wire.py` 全部 10 项端到端线缆测试）。
- `vitest run`：**528 passed**（含新增 `floatingAgentStore.spec.ts` 失败无内容错误提示测试）。
- `vue-tsc --noEmit`：0 错误。
- `vite build`：构建成功，生产 bundle 扫描无未授权泄露。

## 4. 遵守边界确认
- 真实 Key 仍在已启动的 8116 进程内存中，本任务未读取进程环境或 Key。
- 未发送真实付费请求，未重置或结算账本。
- 未重启 8116，等待 Codex 验收后启动新 worker 加载已修代码继续验证。
