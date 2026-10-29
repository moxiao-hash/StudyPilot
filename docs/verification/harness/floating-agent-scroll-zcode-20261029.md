# 悬浮窗滚动修复与本机连接提案（2026-10-29）

任务`floating-agent-scroll-zcode-20261029`，原m1-zcode树、codex/harness-m1-zcode分支，基线dd89624381a3c2693d56cc1e18b2c0e3bff034d3。仅改允许前端组件、必要store/client、对应测试及本报告。服务端授权/启动器/账本/DSH/H01/其他Owner/P004均未改；wrapper既有CRLF差异未暂存。不使用真实Key/模型/用户数据，不push/merge/deploy。

## 根因、红测与修复

Codex原复现属实。独立隔离页面挂载真实Host/Settings，宽320高720：修复前panel clientHeight540、scrollHeight815、overflowY hidden，settings高597，bottom813超出panel bottom696，footer bottom970，消息区在外框之外。设置上滚轮600后背景window.scrollY=614.5，panel/settings scrollTop均0，不能靠增加高度修复。

修复为一个中间`panel-scroll`内容区，包含设置、来源、状态、错误及消息：flex1/min-height0/overflow-y:auto/overscroll-behavior:contain；顶部header和底部输入footer不随内容滚动。面板max-height使用100dvh-32，左右16px、box-sizing和控件min-width处理320px视口。无新增嵌套settings滚动。

wheel在滚动区内保留浏览器原生滚动，在边界阻止传递；header/footer上的滚轮转给内容。触摸单指边界阻止背景滚动，区内原生pan-y；键盘在内容区域处理Home/End/PageUp/PageDown/箭头/Space，输入和按钮键盘行为保持原样。自动滚底只在原来距底部小于32px且设置关闭时发生；阅读旧消息/设置时不抢位置。

## 连接状态诚实性

旧`authorized=ref(hasTrialAuthorization())`只证明内存有token，服务退出后仍可显示已验证。现在token存在与当前连接核验分别管理：

- 设置挂载时先失效，再使用既有认证GET `/settings/key`核验，成功显示“本次连接已核验”与时间。没取得服务来源统一“运行来源待核验”，不因默认mode声称mock或官方可用。
- 有内存token时提供“重新核验连接”，失败保留token、不回显、不需要复制长串。GET连同响应体最多5秒，invalid200不算成功。
- blur/hidden/offline、SSE reconnect/fatal、网络/操作失败使核验失效；60秒只让提示过期，不自动轮询。恢复focus/visible只读状态。迟到响应不能恢复已失效状态。
- 显式提交控制token后，只有已保存official且restorePending时才调用原同会话init；普通挂载/重新核验不建worker、不发prompt。服务端认证、Key管理、预算边界未变。

RED：连接状态8个反例先失败；保存official重授权恢复也另做红测后修。Host补滚动边界/键盘/触摸/读取位置回归，JSDOM只用于逻辑，真实几何证据如下。

## 隔离浏览器验证与限制

新测试页`web/tests/floating-agent/scroll.html`显著标记隔离测试，挂载真实组件；window.fetch仅在测试页模拟状态在线/离线，所有请求拦截，不连接后端，不消费账本。合成32条长聊天由可见测试按钮载入/追加，未拿旧真实会话冒充。启动本任务独立Vite5191，实际PID66693，路径为本树web/node_modules/.bin/vite；不重启5186/8116或其他用户服务。IAB tab `680a8f3d-c8f6-41b5-b209-3ec05e0c6641`仅访问隔离页面。

先红验证后声明复现结束才改代码。一次绿测遇并行编辑触发HMR而滚动位置复位，已作废；待生产文件冻结后重载，以下为冻结版结果。截图由工具真实返回并归档在本树ignored `.studypilot-runtime/scroll-zcode-20261029/`。当前模型接口提示不支持图像输入，不能据截图宣称独立视觉质量审阅；几何/scrollTop和可达性由真实DOM与GUI动作验证，截图保留供Codex视觉复验。没有伪称触屏实机通过：当前IAB无touch手势API，触摸边界仅单测通过，待Codex/用户触屏复验。

| 场景 | 真实操作与结果 | 截图文件 |
| --- | --- | --- |
| 修复前裁切 | 320×720，外框540、内容815，设置/输入外溢 | red-clipped-320.png |
| 修复前穿透 | 设置滚轮后背景Y614.5，设置scrollTop0 | red-background-scroll.png |
| 窄屏官方设置 | 内容client415/scroll902，scrollTop487；录入按钮rect x224..276/y287..315.5处于可见内容区；footer647.5..703保持可见 | green-settings-320.png |
| 底部再滚 | 再向下700，内容scrollTop仍487，背景Y仍614.5 | green-bottom-contained.png |
| 低高度 | 320×360，panel top16/bottom344、高328；content高203，footer287.5..343，关闭/输入在视口 | green-low-height.png |
| 键盘 | Home使内容scrollTop0，背景仍614.5 | green-keyboard-home.png |
| 长聊天 | 1024×720，32条合成消息，scrollHeight5673；滚回旧消息top3919，追加后scrollHeight5828/top仍3919，背景Y0 | green-history-before.png、green-history-after.png |
| 连接核验 | 隔离假控制token核验成功显示时间；断开测试状态接口，点击重新核验，显示“令牌保留在本页内存，当前连接尚未核验”，已核验元素count0 | green-connection-verified.png、green-connection-offline.png |

截图链接示例：[低高度](/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m1-zcode/.studypilot-runtime/scroll-zcode-20261029/green-low-height.png)、[断线未核验](/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m1-zcode/.studypilot-runtime/scroll-zcode-20261029/green-connection-offline.png)。未取得浏览器console采集能力，不声明console零错误；页面可见错误为主动模拟断开的状态提示。

最终验证：`npm --prefix web test -- tests/floating-agent` **11文件82 passed**；`npm --prefix web run build`内vue-tsc与Vite271模块通过；新构建后productionBundleBoundary1 passed，diff --check通过。后端/原Harness/费用规则未改，复用此前258 Python/11 Node证据，不把它算成本轮重跑。尚需Codex对原业务页独立视觉/触屏复验。

本轮结束时再次核对PID66693的命令行与cwd属于本树web/5191，仅对此自建PID发送SIGTERM，已停止隔离测试服务器（退出143为主动停止）。既有5186/8116未操作。

## 连接体验提案：本机确认配对，内部传递短期凭据（仅方案，未实施）

额外控制token是本机开发API的访问凭据，独立于DeepSeek Key，用于阻止其他网页或客户端未经认证消耗预算/操作会话。它不是再次要求用户授权Codex；不应让用户手工在终端与网页复制长串内部凭据。

建议只采用一项方案：**浏览器发起配对，本机启动器确认，内部颁发临时凭据**。

1. 启动器保持显式dev开关、精确Origin/Host及固定owner；在本机展示“等待网页配对”，不打印token。页面点击“连接本机Agent”生成内存临时密钥对和随机配对nonce，经仅回环、精确Origin/Host的低权限配对入口提交公钥/nonce。配对入口不能访问Key、会话或模型，短有效期/单个待确认/限速。
2. 页面和启动器分别显示同一短比较码；用户只在本机启动器看到来源Origin/owner及比较码后确认一次。比较码仅帮助人核对，不能独立换取token；颁发绑定nonce、公钥、Origin、Host、owner、启动实例的高熵短期控制凭据，加密给页面公钥，经该页面受限轮询/通道传回。无确认则不颁发；不得“打开页面就授信”。
3. 配对nonce、公私钥和凭据仅进程/页面内存，凭据不放URL、storage、日志或磁盘；前端仍以Authorization头访问。DeepSeek Key仍只在本机UI录入，服务内存保存。恢复页面刷新需要重新配对；服务重启使所有旧配对失效；退出/撤销保留既有Key/worker处理语义并撤销控制凭据。每实例固定owner，不让页面自报接管。
4. 所有既有Origin/Host/真实回环peer/owner校验与CNY5网络预算继续保留，配对POST同样拒绝缺Origin/错端口，短码限时、单次，匹配错误/过期/服务离线均显示明确失败且不回退mock。服务“在线/未核验/已连接/请求确认”继续分开。

这是改变前后端与启动器的认证交互，需要单独安全设计及反例测试。它保留认证而把长token搬运交给受本机确认的配对通道；不抵御同一用户权限下任意恶意本机进程/已被注入的已批准Origin页面，和当前dev trust boundary一致。精确密钥交换/通道绑定、并发/超时及撤销实现必须再审，不能仅靠短比较码当密码。**本轮没有添加配对端点、Cookie、CSRF例外、自动授信或权限；等待用户决定后才可实施。**

**READY_FOR_CODEX_SCROLL_FIX_AND_CONNECTION_PROPOSAL**
