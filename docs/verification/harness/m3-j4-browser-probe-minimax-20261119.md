# M3-J4 实际浏览器场景探针库（MiniMax Code 交付）

- task_id：`m3-j4-browser-probe-minimax-20261119`
- Owner：MiniMax Code｜派发：Codex（消息ID `m3-j4-dispatch-20261119-01`）
- 工作树：`/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m3-j4-browser-probe`
- 分支：`codex/harness-m3-j4-browser-probe`
- 基线：`7d27ea76176be15e0b3b9d2b67207a391dbdf92e`
- 状态：**待 Codex 验收**（本包未跑真实 E2E）

## 一、交付范围

仅新增 3 个文件，未改其他文件或集成树：

| 文件 | 说明 |
| --- | --- |
| `agent-service/tests/integration/m3_browser_probe.mjs` | 探针库（唯一实现） |
| `agent-service/tests/integration/test_m3_browser_probe.mjs` | Node 单测（纯 Node，不启动浏览器） |
| `docs/verification/harness/m3-j4-browser-probe-minimax-20261119.md` | 本报告 |

本包**只含库实现**：不启动浏览器 / 服务 / 模型 / 网络，不创建 BrowserContext，不登录，不调用 API，不设置 Pinia 或 storage。真实 E2E 由 Codex 随后执行。

## 二、冻结接口

```js
import { runM3Scenario } from './agent-service/tests/integration/m3_browser_probe.mjs'

const { checks, observed } = await runM3Scenario({ page, redact })
```

- `page`：调用方实际 Playwright Page（真实 Java H2 登录、Python Runtime/mock 已接通，Alice 已完成 M2 三轮与 Stop 演示，浮窗展开在 `/roadmap`）。
- `redact`：调用方统一凭据脱敏函数。**所有**文字与异常输出都经由它；库内不持有任何独立凭据表（单测以源码断言守护）。
- 返回：`checks` 为 `Record<string, boolean>`（冻结的 34 个 check 键，**全部先置 false**，只有真实观测到才置 true）；`observed` 为可 JSON 序列化的脱敏观察对象。

`page` 或 `redact` 缺失时抛 `TypeError`，在触碰任何页面前失败。

## 三、场景与 check 映射

场景顺序严格按卡执行；每步有限超时，整体预算 40 秒（`TOTAL_BUDGET_MS`）。

| 场景 | 内容 | check 键 |
| --- | --- | --- |
| 1 | 发送「请结构化提问」→ 原生卡中文题干可见 → 点「复盘活跃错题」→ respond 200 → 答复含选择 → 卡消失 → 无错误 | `step1_prompt_http_200`、`step1_question_card_visible`、`step1_question_text_chinese`、`step1_option_found`、`step1_respond_http_200`、`step1_reply_mentions_choice`、`step1_card_dismissed`、`step1_no_error` |
| 2 | 发送「查看今日日程安排」→ prompt 200 → 助手只读日程答复（允许空或存量，不硬造数据） | `step2_prompt_http_200`、`step2_assistant_reply_present`、`step2_no_error` |
| 3 | 发送「查看错题汇总」→ 真实回答 | `step3_prompt_http_200`、`step3_assistant_reply_present`、`step3_no_error` |
| 4 | 整页 reload 后重新开浮窗（已开则不再点击触发球，避免双击关闭）→ 已保存 prompt / 用户选项 / 助手按序恢复 → 无重复选项气泡 → 旧卡不再被回答（reload 后 `respond` 计数不增且卡片不可见） | `step4_reloaded`、`step4_panel_visible`、`step4_saved_prompts_restored`、`step4_user_choice_restored`、`step4_no_duplicate_option_bubbles`、`step4_assistant_order_preserved`、`step4_no_stale_question_answered` |
| 5 | 历史抽屉至少有当前记录（`is-current`）→ 新建会话 → 从历史返回旧记录 → 恢复无重复 | `step5_history_drawer_opened`、`step5_history_has_current_record`、`step5_new_session_created`、`step5_history_reopened`、`step5_history_returned_to_old`、`step5_history_restored`、`step5_history_restored_no_duplicate` |
| 6（最后） | 发送「插话演示」→ 工作中填「请优先复习错题」→ 点插话 → steer 200 → 最终答复含插话 → 无错误 | `step6_prompt_http_200`、`step6_steer_clicked`、`step6_steer_http_200`、`step6_final_reply_includes_steer`、`step6_no_error` |

场景 6 放在最后：fixture 旧历史插话分支可能覆盖未来查询。

## 四、观测口径

- **DOM**：仅真实 UI 选择器 —— `chat-composer` / `chat-send-btn` / `chat-stop-btn` / `chat-steer-btn`、`agent-question-card` / `agent-question-text` / `question-option-btn`、`floating-history-btn` / `floating-history-list` / `floating-history-item` / `floating-new-session-btn`、`floating-agent-trigger` / `floating-agent-panel`、`chat-error-line`、以及 `.message-bubble.msg-assistant(-not(.streaming))` / `.message-bubble.msg-user`。
- **网络**：只读允许元数据 `method` / `pathname` / `status`，按 `prompt|respond|steer|stop|create|list|snapshot|events|eventsRange|resume` 分类。**不读** header、body、token、HAR、trace、storage。
- **不补造 true**：任一步观测不到即保持 false；步骤异常记入 `observed.errors`（已脱敏）。

## 五、命令与退出码

```
cd /Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m3-j4-browser-probe
node --test agent-service/tests/integration/test_m3_browser_probe.mjs
```

退出码 `0`；`tests 4 / pass 4 / fail 0`。

单测覆盖（严格限于卡允许的三类，不冒充 E2E）：

1. import 零副作用 + 冻结接口导出（`runM3Scenario` 为函数、arity 1、default 同源）；
2. 源码级断言：库内**无** playwright 导入、无 `child_process`/`spawn`/`exec`/`fetch`/`http` 调用、无 `process.env`、无 `Bearer`/`sk-` 形态、无独立凭据表；
3. 独立 redaction 边界：`page`/`redact` 参数校验；失败路径下全部经调用方 `redact` 输出，原始凭据哨兵不出现在 `observed` 中，且**没有任何 check 被置 true**。

## 六、已知限制（未跑 E2E）

- 本包**未**执行真实浏览器 E2E：场景 1–6 的实际通过与否由 Codex 随后用真实 Page 跑出，探针只负责观测与判定。
- 场景 6 依赖「工作窗口」：插话按钮仅在 `working` 且输入框非空时渲染。实现为发送后立即补写插话文本并以 60ms 轮询按钮；若模型回合过快结束，`step6_steer_clicked` 会如实为 false，不做人工兜底。
- `step2` 只断言「助手答复存在且回合推进」，不判定日程内容为空或非空 —— 允许空或存量，禁止硬造数据。
- 场景 4 的「助手按序」以气泡文本前缀顺序近似判定，非严格全序证明。
- 本树 `backend/mvnw.cmd` 存在**历史** CRLF 改动，非本次产生，已排除在提交之外。

## 七、需 Codex 处理

1. 用真实 Page 调用 `runM3Scenario({ page, redact })` 产出实际 `checks`/`observed`，并与压缩预算衔接。
2. 补充 Python/Java 启动器与本库的调用约定（本包未定义 CLI 入口，按卡要求不启动任何进程）。
3. 若实际 UI 与参考实现（`m3-integration/web/src/modules/floating-agent`）选择器不一致，请回传差异，由本 Owner 修正本树实现。
