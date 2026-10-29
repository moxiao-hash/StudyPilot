# 本机一次确认配对实施与密码学验证报告（local-pairing-zcode-20261029）

**任务标识**：`local-pairing-zcode-20261029`
**执行日期**：2026-10-29
**工作树根路径**：`/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m1-zcode`
**分支**：`codex/harness-m1-zcode`
**基线 HEAD**：`9aa151d938e719657fb12188a41e832cfbf4501c`
**状态声明**：已按用户确认的“本机确认一次连接，内部自动处理口令，只在网页填 DeepSeek Key”授权完成全部实现与密码学互通验证，未进行任何外部真实模型请求，未触碰生产数据库，未改动 P004 或协调文件。

---

## 一、方案背景与用户体验变化

在此前的实现中，为防止未授权网页调用本地 Agent 服务消耗预算，引入了 32 位随机生成的本地控制令牌（Control Token）。虽然边界安全有效，但要求测试者在终端和网页之间手动复制粘贴该长字符串，体验繁琐易错。

本轮整改在**完全保留服务端本地访问控制、精确 Origin/Host/owner 绑定和 CNY 5.00 预算守卫**的前提下，将“手动复制粘贴口令”升级为**“浏览器发起配对请求，本机终端人工比对 8 位短码（`XXXX-XXXX`）并一键确认，内部自动通过加密信道协商并下发短期 Bearer 凭据”**：
1. **用户端操作**：打开悬浮窗设置，直接点击 **“连接本机 Agent”**；
2. **终端操作**：终端控制台输出显式的配对提示卡片（仅包含非秘密的 Origin、Host、Owner 与 8 位比较码 `XXXX-XXXX`），操作者在终端输入 `approve <比较码>`；
3. **网页端变化**：网页端轮询收到确认后，在内存中自动使用派生密钥解密 Bearer 凭据并存入客户端内存 Map，界面实时转为 **“✓ 本次连接已核验”**；
4. **API Key 录入**：随后用户在受保护的密码框中录入 DeepSeek 官方 API Key（纯内存持有，不落盘）；
5. **旧模式兼容**：保留折叠的 `<details>` 高级连接区域，允许在需要时手工输入静态口令。

---

## 二、密码学协议与安全边界设计（Frozen Protocol: `studypilot-local-pairing-v1`）

协议基于浏览器原生 **WebCrypto** 与服务端成熟标准库 **`cryptography 50.0.2`**，完全避免自研密码算法，具备强防重放、全要素 AAD 绑定与单次提取保护。

### 1. 密钥协商与绑定要素
- **客户端临时密钥对**：浏览器端调用 `crypto.subtle.generateKey` 生成 P-256（`secp256r1`）ECDH 密钥对，私钥标记为 `extractable: false`，绝不导出、绝不离开当前页面内存；
- **客户端随机 Nonce**：生成 32 字节密码学安全随机字节；
- **全要素绑定 AAD**：构造 9 元组紧凑 JSON 数组并编码为 UTF-8 字节：
  ```json
  [
    "studypilot-local-pairing-v1",
    "<instanceId>",
    "<pairId>",
    "<clientPublicKeyB64Url>",
    "<serverPublicKeyB64Url>",
    "<nonceB64Url>",
    "<origin>",
    "<host>",
    "<owner>"
  ]
  ```
  任何对于 Origin、Host、实例 ID 或参与方公钥的篡改都会导致后续 AES-GCM 标签校验失败而拒绝解密。

### 2. 密钥派生与证明
- **ECDH 共享秘密**：双端计算 P-256 共享秘密（256 位）；
- **HKDF-SHA256 双向扩展**：使用 Nonce 作为 Salt，绑定 AAD 作为 Info，扩展为 64 字节密钥流：
  - 前 32 字节：`aes_key`（AES-256-GCM 密文解密密钥）；
  - 后 32 字节：`hmac_key`（HMAC-SHA256 请求防重放证明密钥）；
- **轮询/取消证明（Proof）**：
  客户端每次轮询或取消时，递增单调正整数计数器 `counter`（1, 2, ...），生成消息 `["poll", pairId, counter]` 并计算 HMAC-SHA256 签名作为 `proof` 发送。计数器重放、回退或签名错误立即拒绝（403）。

### 3. 短码与单次下发（ONE retrieval）
- **短比较码安全性**：8 位比较码（格式 `XXXX-XXXX`，例如 `85GG-ZHP0`）仅用于人眼双向比对，**短码本身绝不参与密钥生成，知道短码的第三方无法逆向推导任何密钥或获取 Token**；
- **单次提取保护**：操作者在终端确认 `approve <code>` 后，服务端生成随机高熵 Bearer Token（有效期 1800 秒），使用 `aes_key` + `client_aad` 加密为密文。客户端首次轮询成功提取后，该配对会话立即转为 `claimed` 终态，后续任何轮询均返回 404，杜绝重复提取与窃取。

### 4. 边界与生命周期规则
- **单待确认与防 DoS**：同一时间仅允许存在一个待确认配对，未过期前新配对返回 409 Conflict；限制发起频率（最多 5 次/分钟）；
- **TTL 自动清理**：未批准配对 120 秒自动过期；
- **撤销与重配对**：用户点击“断开连接”或调用 `logout` / `clear_key` 时，服务端撤销全部活跃 Bearer 凭据并关闭 Worker。同一服务实例支持合法发起新配对，不会产生永久锁死。

---

## 三、文件清单与修改说明

### 1. 新增文件
| 文件路径 | 说明 |
| --- | --- |
| `agent-service/app/runtime/local_pairing.py` | 线程安全的本地配对管理器（ECDH、HKDF、AES-GCM、HMAC、限频、单次下发） |
| `agent-service/requirements.txt` | 锁定安装的 Python 生产依赖 `cryptography==50.0.2` |
| `agent-service/tests/runtime/test_local_pairing_crypto.py` | 真实密码学单元测试（ECDH 协商、HKDF 派生、AES-GCM 解密、AAD 篡改防线） |
| `agent-service/tests/api/test_pairing_api.py` | `/pairing/start`、`/pairing/poll`、`/pairing/cancel` 路由与端到端测试 |
| `agent-service/tests/test_pairing_launcher.py` | 启动器交互式 stdio 确认控制台与退出撤销回归测试 |
| `agent-service/tests/integration/test_webcrypto_pairing_interop.mjs` | Node WebCrypto 与 Python 本地配对加解密跨语言互通测试 |
| `web/src/modules/floating-agent/localPairing.ts` | 浏览器原生 WebCrypto 配对实现（私钥不导出，纯内存暂存） |
| `web/tests/floating-agent/fixtures/localPairingServerFixture.ts` | 独立前端测试用配对服务端夹具 |
| `web/tests/floating-agent/fixtures/pairingProbeCli.ts` | 跨进程探针 CLI 源码 |
| `web/tests/floating-agent/fixtures/dist/pairingProbeCli.mjs` | 跨进程探针 CLI 打包产物 |
| `web/tests/floating-agent/localPairing.spec.ts` | 前端原生 WebCrypto 配对算法与边界测试 |
| `web/tests/floating-agent/officialPairingUi.spec.ts` | 页面连接、短码展示、确认、拒绝、超时、断开 UI 状态机测试 |
| `web/tests/floating-agent/pairingProbeCli.spec.ts` | 真实子进程标准输入输出探针通讯测试 |
| `web/tests/floating-agent/node-env.d.ts` | 测试环境类型补全 |

### 2. 修改文件
| 文件路径 | 说明 |
| --- | --- |
| `agent-service/scripts/official_trial.py` | 移除 `getpass` 阻塞口令要求；默认启用 `pairing_enabled=True`；启动后台 `pairing_console` 接收终端操作指令 |
| `agent-service/tests/test_official_launcher.py` | 对齐无口令启动断言，更新错误防护测试 |
| `agent-service/app/runtime/config.py` | `OfficialTrialAccess` 适配 `pairing_enabled` 标志，允许在配对模式下缺省静态 Token |
| `agent-service/app/api/main.py` | 挂载配对端点；在配对模式下使用 `pairing_manager.validate_bearer` 验证请求头，拒绝静态 Token |
| `web/src/modules/floating-agent/OfficialApiSettings.vue` | 改造授权区域：新增“连接本机 Agent”按钮、比较码展示卡片、取消/断开连接，保留折叠高级兼容项 |
| `web/src/modules/floating-agent/floatingAgentClient.ts` | 导出 `installPairedAuthorization` 与 `revokePairedAuthorization` 供内存凭据注入 |

---

## 四、验证结果与测试事实

### 1. Python 后端测试套件（276 项全部通过）
- **执行命令**：`cd agent-service && .venv/bin/pytest`
- **执行结果**：`276 passed, 321 warnings in 36.28s`
- **关键覆盖**：
  - `test_local_pairing_crypto.py`：P-256 密钥协商、HKDF 密钥衍生、AAD 篡改防线测试通过；
  - `test_pairing_api.py`：未启用 404、Origin/Host/loopback 强制校验、额外字段防注入、限频 429、单次提取保护、注销重配对测试通过；
  - `test_python_server_pairs_with_node_webcrypto_cli`：Python 真实 Uvicorn 服务与 Node 原生 WebCrypto CLI 真实端到端互通测试通过；
  - `test_pairing_launcher.py`：启动器 stdio `approve`、`reject`、`quit` 确认控制台与 EOF 自动撤销测试通过；
  - 存量测试 `test_official_wire.py`、`test_official_security.py`、`test_trial_budget.py` 全量通过。

### 2. Node 原生加解密互通与网络守卫测试（12 项全部通过）
- **执行命令**：`cd agent-service && node --test tests/integration/test_line_buffer.mjs tests/integration/test_official_transport.mjs tests/integration/test_webcrypto_pairing_interop.mjs`
- **执行结果**：`12 passed, 0 failed in 147ms`
- **关键覆盖**：`test_webcrypto_pairing_interop.mjs` 使用 Node 原生 `crypto.subtle` 与 Python `LocalPairingManager` 实时完成公钥协商、AES-GCM 解密与 HMAC 证明互通。

### 3. Web 前端测试套件（51 个文件、517 项全部通过）
- **执行命令**：`npm --prefix web test`
- **执行结果**：`51 test files passed, 517 passed in 4.33s`
- **悬浮组件专项**：`web/tests/floating-agent/` 下 14 个测试文件全部通过（97 passed，0 failed），包含：
  - `localPairing.spec.ts`（8 passed）：原生 WebCrypto 算法互通与密文解密；
  - `officialPairingUi.spec.ts`（6 passed）：启动、比较码展示、批准核验、拒绝、超时、断开连接状态机；
  - `pairingProbeCli.spec.ts`（1 passed）：真实 Node 子进程驱动配对探针；
  - `FloatingAgentHost.spec.ts`（12 passed）与 `FloatingAgentHost.vue` 真实滚动边界（82 项全套无回归）。

### 4. 类型检查与生产构建
- **类型检查**：`npm --prefix web run typecheck` (`vue-tsc --noEmit`) → **0 错误**；
- **生产构建**：`npm --prefix web run build` → **271 模块构建成功**；
- **生产隔离扫描**：`npm --prefix web test -- tests/floating-agent/productionBundleBoundary.spec.ts` → **1 passed**，确认配对代码与离线组件完全未泄露到生产包资产中。

---

## 五、依赖版本与生命周期补充（2026-10-29 验收前）

- **依赖升级**：草稿原先锁定 `cryptography==46.0.3`（2025-10-15）。按官方 changelog（https://cryptography.io/en/latest/changelog/ ）核对，50.0.2 已于 2026-09-30 发布，51 仍为开发版；46 分支后续 46.0.5/46.0.6/46.0.7 含安全补丁。已在**仅本树 `.venv`** 内从官方 PyPI 安装并锁定 `cryptography==50.0.2`（`agent-service/requirements.txt`），未改动全局 Python 或系统包。本任务未声称当前 P-256 ECDH/HKDF/AES-GCM/HMAC 用法直接受上述其他功能漏洞影响；升级理由是避免“成熟库=无需补丁”的版本理由缺失。升级后真实跨端互通与 276 项后端测试重跑通过。
- **已批准未领取请求的过期清理**：`_sweep_locked` 原先只把 `pending` 置为 `expired`；现同时清理 `approved` 但浏览器崩溃/未领取的会话，超过 120 秒 pending TTL 后置 `expired`，并最终按既有 300 秒窗口整体移除，避免已批准密文长期驻留内存。
- **quit/EOF 真正结束监听**：`pairing_console` 新增可选 `shutdown_fn`；启动器传入只对本进程发送 `SIGINT` 的回调，使 uvicorn 真正退出，而不是只把不影响监听循环的 `SimpleNamespace.should_exit` 改为 True。EOF 与 `quit/exit` 都会撤销全部凭据并触发该回调。
- **SSE 流随 grant 失效**：`events` 生成器原先在配对模式下只检查 Key 与静态 `authorization_revoked`；现按流自身捕获的 Bearer、Origin、Host、Peer 每轮调用 `pairing_manager.validate_bearer`，grant 到期/撤销/注销后已打开的长流立即返回，不再继续读事件。旧静态 token 路径在 `pairing_enabled=False` 时保持原语义，没有留作后门。
- **控制台错误输入不回显**：`approve`/`reject` 失败分支不再回显输入内容，避免用户误粘贴 `sk-...` 或 token 被打印到终端；成功分支仅回显公开比较码。
- 新增反例测试：`test_approved_unclaimed_session_expires_and_swept`、`test_sse_stream_terminates_on_paired_bearer_revocation`、`test_console_quit_and_eof_invokes_shutdown_fn`、`test_console_never_echoes_arbitrary_input_or_secret`、前端 `drops an expired installed grant` 与 `rejects a grant whose decrypted expiry is already past`。客户端内存凭据现在记录服务端绑定的过期时间，`hasTrialAuthorization` 在过期后立即清除，避免复用失效 Bearer。

## 五之补充、Owner 边界纠正（独立复验 ea9e264 后）

- 独立复验指出：`5bb677b` 曾把未授权的 `agent-service/app/integration/worker.py` 中 `ControlWorker.shutdown` 的 `self._proc.poll()` / `self._proc.wait()` 改为 `hasattr` 兼容写法。该文件不在本任务卡允许范围，且会改变真实 Worker 的关闭行为。
- 已执行 `git checkout 9aa151d -- agent-service/app/integration/worker.py`，该文件现与基线 `9aa151d` 逐字节一致（`git diff 9aa151d --` 输出为空）。真实进程的 poll/wait 语义完全保持原样。
- 需要的兼容改在测试侧：`agent-service/tests/api/test_runtime_source.py` 的测试替身 `_proc` 现提供 `poll=lambda: 0` 与 `wait=lambda timeout=None: 0`，因此不再依赖生产代码放宽类型假设。全量后端 276 项通过，且不再出现此前的 `PytestUnhandledThreadExceptionWarning`。
- 报告文案纠正：比较码实际为 8 位 `XXXX-XXXX`（例如 `85GG-ZHP0`），此前误写为“6 位”；同时把重复的“五、”章节改为“五、依赖版本与生命周期补充”与“六、操作指引”。前端测试夹具与断言、后端长度断言也统一为真实 `XXXX-XXXX` 格式，避免测试与文档继续背离实现。

## 六、操作指引：启动器与配对流程

在独立验收通过后，操作者无需再手动传递或输入 32 位长口令，步骤如下：

1. **终端启动官方试用服务**：
   ```bash
   /Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m1-zcode/.venv/bin/python -I \
     /Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m1-zcode/agent-service/scripts/official_trial.py \
     --dev --enable-official-trial --owner local-reviewer \
     --origin http://localhost:5173 --host 127.0.0.1:18100 --bind 127.0.0.1 --port 18100 \
     --harness-root '/Users/moxiao/Desktop/Deepseek Harness' \
     --plugin-worktree /Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m1-deepseek \
     --runtime-root /Users/moxiao/IdeaProjects/StudyPilot/.studypilot-runtime/official-trial/workers \
     --state-dir /Users/moxiao/IdeaProjects/StudyPilot/.studypilot-runtime/official-trial/sessions
   ```
   终端会输出：
   `Official trial configured in local pairing mode; waiting for browser connection. No real request verified.`
2. **浏览器页面发起连接**：
   - 访问前端页面 `http://localhost:5173/dashboard`，打开右下角 Agent 面板 ⚙️ 设置；
   - 点击 **“连接本机 Agent”** 按钮；
   - 面板显示 8 位比较码（`XXXX-XXXX`，例如 `85GG-ZHP0`），状态显示为 `⏳ 等待本机终端确认指令...`；
3. **终端比对并确认**：
   - 终端控制台会打印配对请求卡片：
     ```
     [StudyPilot Local Pairing Request]
       Origin:       http://localhost:5173
       Host:         127.0.0.1:18100
       Owner:        local-reviewer
       Compare Code: 85GG-ZHP0
       Expires At:   ...
     To approve, enter: approve 85GG-ZHP0
     To reject, enter:  reject 85GG-ZHP0
     ```
   - 操作者核对比较码无误后，在终端输入：`approve 85GG-ZHP0` 并回车；
4. **自动完成安全授权**：
   - 浏览器自动接收加密密文，在内存中解密出临时 Bearer Token 并注入客户端网络层；
   - 页面自动切换为 `✓ 本次连接已核验`；
   - 用户在下方的 API Key 框中录入 DeepSeek 官方 API Key（`sk-...`），点击录入；
   - 即可向 Agent 提问，体验真实模型消费合成工具的完整过程。随时可在终端输入 `quit` 或在页面点击“断开连接”彻底注销凭据。

---

已准备就绪等待独立验收：
**READY_FOR_CODEX_LOCAL_PAIRING**
