# M1 原 Harness 运行时接入准备核查（2026-10-21）

状态：只读源码核查完成。H02 已通过离线技术验收，用户审阅仍待完成；M1 未派发，本文不表示 H03 已实现。当前 Harness 源仓为 `/Users/moxiao/Desktop/Deepseek Harness`，HEAD `ddefc45fbc7f8e46dd73185e68295696d1297887`，版本 `0.1.6-alpha.2`。本轮未启动服务、调用模型或修改该仓库。

## 已选接入路径

[正式设计](../../superpowers/specs/2026-10-08-studypilot-harness-integration-design.md)已规定：TypeScript 控制插件持有唯一的 `AgentHandle` 注册表；Python Agent Service 保存业务会话到 worker 的映射并转发控制请求；Harness 原运行时保留推理循环。一个活跃根会话对应隔离的 worker、home 和 workspace。不能让自定义插件与原 SDK server 同时创建同一会话。

运行时必须从完整的 `sdk` profile 派生。Harness `docs/architecture.md` 第 19～29 行及 `packages/boot/app-boot/src/profile.ts` 的 profile 组合表明，`sdk` 使用完整 base 与 sdk-app；`sdk-minimal` 不含完整 base。profile patch 会替换目标行的整个配置，不能把缺字段当作深度合并。最终插件树和 persona 要以实际生成配置核对，不能只凭 patch 文件推断。

## 当前 API 与缺口

| H01 所需控制 | 当前 Harness 源码事实 | M1 待实现或验证 |
| --- | --- | --- |
| create / prompt | `packages/sdk/protocol/src/types.ts` 仅声明 `initialize`、`session/prompt`、`shutdown`；`packages/sdk/server/src/server.ts` 自持 sessions Map 并按未知 ID 创建 | 自定义控制插件必须独占创建和后续操作；不能叠加原 server 的私有 Map |
| resume | `packages/core/agent/src/index.ts` 有底层 `ctx.agents.resume`；原 SDK wire 无 `resume` 请求 | 用同一 session ID、持久日志和真实进程验证恢复，不把重复 prompt 叫作 resume |
| cancel / steer | `packages/core/agent-loop/src/agent.ts` 有 `agent.cancel` 与 `agent.steer`；原 SDK wire 无对应请求，SDK 客户端 README 明示不支持 mid-turn cancel | 控制插件映射到原生命周期，Stop 后不能再派发新模型或工具；在飞状态须如实返回 |
| respond | `packages/interaction/user-questions/src/index.ts` 有 answerer 扩展点；原 SDK wire 无 `respond` 请求 | 对 `requestId` 配对和超时做明确处理，普通澄清仍走自然对话 |
| dispose / shutdown | 底层 `AgentHandle.dispose` 可用；SDK 只提供整个进程 `shutdown` | 证明单会话回收与 worker 退出，无重复 handle 或孤儿进程 |

`DeepSeekHarness.session(id).run()` 在 `packages/sdk/client/src/api.ts` 中只是向指定 ID 发消息并等待下一次整体 idle。它不是跨进程持久恢复；`prompt()` 的回执也不代表模型完成。现成 SDK 因此不能直接满足 H01 的 `create/resume/prompt/cancel/steer/respond/close` 契约。

## 下一段可执行验证

1. 固定 Harness HEAD、Node/pnpm 版本、完整 `sdk` profile 以及 mock provider。使用隔离的 Harness home 和项目内工作目录；关闭个人插件、非必要网络出口与真实业务工具。
2. 原 Owner 在独立工作树实现控制插件与薄 worker 管理面。先验证单一注册表、会话创建、prompt 回执、事件落盘再发布，再补 cancel、steer、respond、持久 resume 和回收。公共 H01 契约若确需修改，先单列原因与受影响消费者，不在实现中顺手改动。
3. 用真实 Harness 进程和固定 mock 证明第一轮调用工具、读取结果后再次推理；第二轮理解前文。注入停止、断线、worker 重启和重复事件，核对源日志、checkpoint、事件 ID 与进程终态。构建或模拟 SDK client 测试不能替代这一步。
4. M1 的网页悬浮入口成型后，请用户在真实业务页面试用交互。此前的运行时工作不使用真实 Key、用户数据、付费模型或正式写工具。

当前没有需要重新选择的架构方向。若在原进程验证中发现 host-plane persona 或工具无法按既定 profile 继承，再带配置树和运行日志提出 preset 方案供用户决策；不能先换路径再补理由。

M1 的实施和用户试用标准见[当前实施计划](../../superpowers/plans/2026-10-08-studypilot-pluggable-harness-runtime.md)。H02 的用户审阅材料见[最终技术验收](h02-codex-final-technical-acceptance-20261021.md)。
