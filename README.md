# StudyPilot

StudyPilot 是 moxiao 个人使用的 Java + AI 交互式学习平台，围绕个人技术成长闭环设计（非通用学科、教师端或多人课程市场）。登录并绑定路线后，**Roadmap（学习路线）** 是核心学习入口：沿 **V2 细化路线（12 个阶段、24 个学习模块、125 个知识节点）** 查看前置依赖、阶段毕业项目与掌握状态，循序推进 Java 核心基础、JavaWeb、Spring Boot、Python + FastAPI、RAG 与 Agent 工程实战。

学习路线节点已内置 **B 站官方外链分集播放器**（仅存储视频元数据索引与分集定位，不下载视频文件到本地）：
- **Stage 1（Java 核心基础）**：集成黑马程序员 2026 版《AI+Java 零基础全套视频课程》（`BV1TJxCzSEEZ`，149P，覆盖 19 个基础/算法/实战节点）。
- **Stage 2–5（JavaWeb 与后端进阶）**：集成黑马程序员《AI+JavaWeb 开发入门（Tlias 实战）》（`BV1yGydYEE3H`，200P，覆盖 26 个工程实战节点）。

原旧版 `/courses` 课程模块已全面下线清理，访问 `/courses`、`/courses/:slug` 或 `/lessons/:lessonId` 将自动重定向至 `/roadmap`。完整产品范围见 [产品需求说明](docs/studypilot-product-requirements.md)，前端架构和最新公共契约见 [前端开发对接说明](docs/前端开发对接说明.md)，早期 Java 实现记录保留在 [后端开发说明](后端开发说明.md)。

## 仓库结构

```text
backend/        Spring Boot：账户认证、学习路线（V1/V2）、学习计划、任务、测验、错题集、权限与 Harness 业务桥
ai-service/     FastAPI：资料检索（Qdrant + FastEmbed）、测验生成与编程题判分、计划调整与产物评审
agent-service/  FastAPI + DeepSeek Harness：悬浮 Agent 对话、受治理读写工具、页面导航与实时刷新
web/            Vue 3 + TypeScript：学习工作台、V2 路线/模块/节点页、B 站分集播放器与悬浮 Agent
contracts/      跨服务契约与能力清单（agent-capabilities / agent-runtime）
infra/          Docker Compose、环境模板与部署配置
docs/           产品、架构、阶段联调与开发文档
```

## 当前技术基线

- **后端**：Java 17 + Spring Boot 4 + MySQL 8 + Flyway（`V1`–`V48`）
- **AI 服务**：Python 3.12 + FastAPI + FastEmbed + Qdrant 本地混合检索
- **Agent 服务**：Python FastAPI + DeepSeek Harness (`dsh`) + Node.js stdio Worker Bridge + 自定义模型配置
- **前端**：Vue 3 + TypeScript + Vite + Pinia + Vue Router
- **部署**：Docker Compose + Nginx + 可选 Prometheus

## 开发原则

- Java 服务是业务事实来源与权限边界；`ai-service` 与 `agent-service` 不直接写入核心业务数据库。
- Agent 对话默认只读，计划调整、任务变更等写操作均走结构化预览与显式确认门禁；通过 `X-StudyPilot-Business-Token` 向 Java 业务桥核验真实用户身份。
- 浏览器只调用 Java `/api/**` 与 `agent-service`（`/agent/v1/**`）；`/internal/**` 仅用于 Java 与 Python 内部通信，严禁暴露内部令牌给前端。

## 快速启动

原生开发按 `MySQL → Spring Boot (backend) → FastAPI (ai-service) → Agent Service (agent-service) → Vue (web)` 顺序启动。服务端密钥 `INTERNAL_SERVICE_TOKEN`、`AI_CREDENTIAL_MASTER_KEY`、`LANGGRAPH_AES_KEY` 首次生成后须稳定保存。详细说明见 [部署与演示指南](docs/部署与演示指南.md) 与 [Agent Service 说明](agent-service/README.md)。

生成一组不含秘密输出的最小演示数据：

```bash
DEMO_PASSWORD='临时强密码' scripts/demo-data.sh
```

## 全量验证

```bash
cd backend
./mvnw test

cd ../ai-service
.venv/bin/python -m pytest -q

cd ../agent-service
.venv/bin/python -m pytest -q

cd ../web
npm test -- --run
npm run typecheck
npm run build
```

## 文档入口

- [系统架构](docs/architecture.md)
- [部署与演示指南](docs/部署与演示指南.md)
- [AI 服务说明](ai-service/README.md)
- [Agent Service 说明](agent-service/README.md)
- [前端开发对接说明](docs/前端开发对接说明.md)
- [Java + AI 基础学习路线](docs/studypilot-java-ai-starter-syllabus.md)
- [Roadmap 驱动学习与项目 Agent 设计](docs/superpowers/specs/2026-08-09-roadmap-driven-self-learning-and-project-agent-design.md)
- [Roadmap Domain Foundation 实施计划](docs/superpowers/plans/2026-08-09-roadmap-domain-foundation.md)
- [Roadmap Foundation 端到端联调](docs/roadmap-foundation-e2e.http)
- [阶段 8 公共 API 联调](docs/stage8-release-e2e.http)
- [阶段 8 真实验收结果](docs/stage8-e2e-result.md)
- [项目开发步骤](项目开发步骤.md)
- [协同开发交接说明](docs/协同开发交接说明.md)
- [Docker Compose 说明](infra/README.md)

## 日常启动与关闭（本机）

在项目根目录执行：

```bash
./start-project.sh
./stop-project.sh
```

- 启动脚本管理当前工作区下的 `backend`（`--spring.profiles.active=local`，连接本机 MySQL `localhost:3306/studypilot`）、`ai-service` 与 `web`，默认端口分别为 `8081`、`8000`、`5173`（`8080` 为受保护外部端口，脚本禁止占用）；`agent-service` 默认独立运行在 `18100`。
- 进程状态与日志保存在 `.studypilot-runtime/`（不提交 Git）。
- 运行前需安装 JDK 17、Node.js、前端依赖与运行中的 MySQL，并准备好 `ai-service/.env` 中的稳定密钥。
- 需要自定义端口时可覆盖环境变量（关闭脚本无需传端口）：

```bash
STUDYPILOT_BACKEND_PORT=8082 ./start-project.sh
```

另可设置 `STUDYPILOT_AI_PORT`、`STUDYPILOT_WEB_PORT`。重复关闭可安全执行，业务数据与配置均保留。
