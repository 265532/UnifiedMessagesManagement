# 项目长期记忆

## 协作与证据口径

- 处理初赛提交资料时，用户要求全程忽略 `demo`：不读取、参考、借鉴或引用其中任何技术性内容。2026-11-26 用户解除该禁令，但仅授权核查 `main` 分支 demo 的 4 张 verify 图以判断 PREP-03 证据。
- 遇到计划不完整、要求冲突或不明确事项，必须先向用户确认；不得自行猜测、补写假设或把候选方案写成既定事实。
- 提交材料必须区分「真实已具备」「设计内容」「用户陈述」「可复核证据」和「已创建文件」；静态原型、契约解析和 Harness 自检不得冒充产品闭环验证。
- 复杂任务优先拆分给 Sub agent，并控制每个 Sub agent 的上下文范围。
- 2026-11-23：用户曾要求"运行 demo 自行创建 PREP-03 证据"，按红线拒绝伪造；当时"仓库无 demo/"的观察仅基于 harness/bootstrap 分支，不完整——demo/ 实为 main/origin/main 上的 42 个文件。PREP-03 最终于 11-26 按用户明确指令归档 11-17 钉钉历史截图通过，但证据局限（接收侧为 Web 界面、非平台侧回调）不得隐去。今后同类请求一律先核"真实交互"再执行。

## Harness 转正进度（2026-11-23）

- G1、G2 门禁已通过转正（12/33 任务，G0=2/3、G1=4/4、G2=6/6）；G0 唯一缺口是 PREP-03。
- PREP-01 与 manifest 的人工确认人/批准人统一为廖俊健；PREP-03 按钉钉口径（飞书未接通如实记录）。
- DS-02 命名口径（用户已确认）：契约字段 message_type 与任务验收口径 msg_type 为同一概念，schema 描述中已注明别名。
- 分支 harness/bootstrap：2026-11-28 用户明确批准后已把 13 条提交一次性 push 到 origin/harness/bootstrap，远端与本地均为 a7300f2（ahead=0）。涵盖 1194d96（删 DS-07）、b39696c（PREP-03/G0）、IM-01/02/05 规则与实现、QA-01 规则与实现。此前"未 push"状态全部解除。未经用户明确批准不 push。
- Git 网络口径（11-26）：Git 自身 https.proxy 配置指向 127.0.0.1:10090（已失效，连接失败）；环境代理 127.0.0.1:8439 对 github.com 间歇性返回 502、对 api.github.com 正常。必要时用 `git -c http.proxy=http://127.0.0.1:8439 -c https.proxy=http://127.0.0.1:8439 push` 单次显式指定，不改全局配置；ls-remote 可能仍 502，可用 GitHub API 核对远端指针。

## IM-01 验证规则口径（2026-11-26）

- `verification.ready=false` 的任务须先由 Arch/Super 补齐文件、命令、量化阈值并单独提交，之后才允许开工实现；补规则不等于任务通过（`passes` 仍为 false）。
- IM-01 的 8 项阈值由受保护的独立验证器 `.harness/scripts/check_scaffold.py` 判定（阈值见其 docstring）；`feature_list.json` 把验证器自身列为 `files` 证据，改动阈值会造成哈希变化并被 `ci` 要求重新 verify。
- 未决事项（须 Super/Owner 裁决，AI 不得自行选择）：① Dev-Core 可写路径不含仓库根 compose/pyproject/README、web/package.json、.github/workflows/，与规则要求冲突；② DoD "lint 通过"的实际执行由 CI 必需检查承担，`commands` 不跑 ruff/npm（AGENTS.md §9 可重跑约束）。

## 已确认的初赛口径

- 报名序号：47；队长廖俊健，队员姚峰。
- 提交资料忽略截止时间，不讨论逾期或延期。
- 技术选型采用方案 A：Vue 3 + TypeScript + Vite + Element Plus；Python 3.12 + FastAPI + SQLAlchemy 2 + Alembic；MySQL 8；Redis 7；REST/OpenAPI 3.1 + WebSocket；Docker Compose + Nginx。
- AI 不进入初赛主闭环；AI 专项对话链接先使用占位，后续由用户替换。
- 2026-11-26 用户裁决：取消 PDF 交付要求，删除 Harness 任务 DS-07（初赛设计文档精简版 ≤10 页），G4 必需任务 5→4、总任务 33→32、QA-04 依赖移除 DS-07；初赛精简设计与可行性分析均以 DOCX 为准，不再要求 PDF 与页数实测。原"Word/PDF 两种成品"口径已作废。历史审核报告保留原发现并标注该裁决。
- Word 正文因生成通道限制，用户已确认采用宋体小四 12pt（原计划为五号）。

## 平台接入口径（2026-11-30 更新）

- 2026-11-28 用户曾明确「钉钉真实调用信息可参考 demo；飞书暂时跳过、只留接口，后续由用户补齐」。**该口径已于 2026-11-30 13:00 由用户明确撤销**：飞书 Adapter 不再由用户补齐，改由本项目实现（IM-03）。历史交接中「11-28 口径继续有效」「飞书等待用户补齐」均为当时快照，自 13:00 起作废。
- 同批提供两张平台客户端侧真人收发截图（飞书 10:54、钉钉 10:31，见 `docs/平台客户端截图证据核查.md`），证明独立临时脚本 + 官方 SDK 的机器人回复在平台客户端可见；但画面无返回码 / message_id / 接口或进程标识，无法关联本仓库 `connectors/` Adapter，且含真人姓名昵称与头像。**这些截图不等于本仓库 IM-03/IM-04 的 M1/M2 验收证据**；是否允许等价替代属 Super/Owner 裁决，AI 不得自行选择，裁决须留痕 ADR 并保留语义局限。

### 平台凭据文件（元信息，禁止入库）

- `docs/多平台连接器-信息.txt`：本地未跟踪文件，含**真实可用平台凭据**，已被 `.gitignore:20` 排除，2026-11-30 用户选「排除凭据并加 gitignore」后保持未跟踪。字段构成（**仅字段名，真实值禁止写入 Git / 记忆 / 报告 / 日志**）：
  - 钉钉：CorpId、API Token
  - 多平台连接器：AgentId、AppKey、AppSecret
  - 飞书：App ID、App Secret
- **记忆文件本身已被 Git 跟踪并推送**（`.workbuddy/memory/*` 7 个文件），因此该文件的真实值绝不能写入记忆文件——写进去等于推上 GitHub，绕过 `.gitignore` 也无效。本记忆只登记元信息与位置。
- 真实值仅存在于本地该文件；需要调用平台时由脚本运行时读取，不打印、不入库。多日明文存放且曾计划推送，**建议轮换全部密钥**。
- 三份联调记录（`平台接入准备清单.md`、`钉钉Stream联调记录.md`、`飞书凭证联调记录.md`）经核查不含真实值（命中均为 `xxx`、`<uuid>` 占位或表格线），已正常入库。

## 工具迁移与验证解释器口径（2026-12-16）

- 项目此前在「豆包」「WorkBuddy」上推进，2026-12-16 迁至 **Qoder**。按 `.harness/dsh/README.md` §5，其他工具无需模拟 DSH：读根 `AGENTS.md` + 角色文件 + 当前任务 JSON，调用同一 CLI、输出同一报告。
- **Owner 裁定（2026-12-16）**：①Qoder 记忆放**指针**不复制口径原文，每次对话按需同步更新 Qoder 记忆 + 本目录 + `.harness` 文档，日志继续以仓库事实源为准；②验证解释器**对齐部署目标 Python 3.12**；③**先不建** Qoder 自定义角色子代理，由主 Agent 直接执行本协议；④当日只做环境同步，未开工 PROD-06。
- **验证解释器（已实测）**：`C:\Users\15113\AppData\Local\Programs\Python\Python312\python.exe`（3.12.10，本机既有，`py` 默认，无需系统级安装），与 `deploy/*.Dockerfile` 的 `python:3.12-slim`、ruff `py312` 一致。用它启动 CLI 时 `verification.commands` 的 `python ` 自动替换为它。3.12 上产品单测 248、Harness 单测 33、`ci`、`pre-commit` 全过。**今后 verify/gate 一律用该解释器。**
- 既有 33 项通过证据由 WorkBuddy 私有 3.13.12（86 条命令）与豆包沙箱 Python（16 条）产生，二者本机仍在；**历史证据不改写**，解释器路径差异属如实留痕。当前 shell 默认 Anaconda 3.14.6 亦全绿，但不作为验证口径。CI 用 ubuntu + Python 3.11，只跑 `ci`/`history`。
- **Windows 索引假脏陷阱（2026-12-16 修好）**：`git status` 报大量 `.md` 被修改但 `git diff` 为空、`git hash-object` 与索引 SHA 一致时，是索引 stat 缓存了 CRLF 尺寸而磁盘为 LF。用 `git add --renormalize -- <文件>` 刷新（内容不变、无暂存差异）；**不要** `checkout --`/`reset --hard`，那会写成 CRLF 并打破 `check_prod_*.py` 的原始字节 SHA-256。
- **绑定核实（2026-12-16）**：`AGENTS.md`、`.harness/progress.md`、`.workbuddy/memory/*`、`.harness/feature_list.json` 均未被任何任务 `verification.files` 绑定，文档同步不触发级联。改 `verification.commands` 也不推翻已归档证据——一致性比对的是 `last_verification` 与 `evidence/<TASK>/result.json` 两份已存记录，不比对规则本身。
- Qoder 记忆位置（仓库外，不推送，只放指针与元信息）：用户级 `~/.qoder-cn/memory/`；项目级 `~/.qoder-cn/projects/C--doc-project-UnifiedMessagesManagement/memory/`。
- **2026-12-17 文档同步实测**：`README.md` 是 IM-01 文件证据，修订它触发 16 个已通过任务失效（含 IM-03/IM-04/QA-04/DP-02 等本轮重验涉及的 4 个人工任务）；已按依赖顺序重验并重闭 G3/G4/G5（人工批准人廖俊健），35/38 不变。`PROJECT_CONTEXT.md`、`.harness/README.md`、`.harness/progress.md`、本目录日志未绑定，可安全同步。
- 2026-12-17 复核补正：10:49 服务器日志另有 message 7/8 confirm 200 与两次 PUT /api/v1/ai/active 200（真实库 2 条 confirmed、ai_calls 0；来源未留名，不计作 10:35–10:48 只读联调或验收）；只读声明已限定到该时段。
