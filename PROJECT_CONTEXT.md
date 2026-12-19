# PROJECT_CONTEXT · 项目背景与 AI 协作口径

> **用途**：在新会话开始时提供给 AI（豆包 / WorkBuddy 等），使其无需重新摸索即可准确理解项目背景、治理规则与当前状态。
> **维护约定**：第 7 节「当前快照」会过期，每次会话结束后应更新；任务状态永远以 `.harness/feature_list.json` 与 `harness.py status` 实时输出为准，本文件只是导航。
> **安全约定**：本文件可能被 Git 跟踪，**严禁写入任何真实平台凭据值**（AppSecret、Token、Webhook 地址等），只允许登记字段名与文件位置。

---

## 1. 项目定位与赛题背景

- **项目**：UnifiedMessagesManagement（统一消息管理），智能应用创新开发大赛 **赛题 A「多平台连接器与统一消息管理」**。
- **核心目标**：统一 Web 入口完成 **消息接收 → 展示 → 处理 → 回复 → 状态回流** 的完整业务闭环；对接至少两个平台（飞书、钉钉）；统一消息格式双向转换；可在纯净 Linux 环境独立部署。
- **明确禁止**：只做单向接收或简单转发；虚构平台连通/测试/部署证据；对人员进行追踪或信息收集。
- **赛程**：初赛截止 2026-11-20（已过），决赛截止 **2026-12-20**；部署验收 G5 截止 2026-12-12。
- **评分要点**：边界情况处理（429/Token 过期/重复 Webhook/超时）占分；高可用设计有附加分；AI 摘要为可选加分项，**不进入初赛主闭环**。
- **报名信息**：序号 47；队长 **廖俊健**（项目 Owner、唯一真人批准人），队员姚峰。

## 2. 技术栈（方案 A，用户已确认）

- 前端：Vue 3 + TypeScript + Vite + Element Plus
- 后端：Python 3.12 + FastAPI + SQLAlchemy 2 + Alembic
- 存储：运行时数据库为 MySQL 8.0（2026-12-19 切换接入，ADR-0006；compose 的 api/worker 默认连接 mysql 服务，`src/core/db.py` 统一封装 SQLite/MySQL）；SQLite 仅保留用于离线单测与独立演示入口 demo_serve；Redis 7 容器随部署包启动并通过健康检查，应用尚未使用 Redis。
- 接口：REST / OpenAPI 3.1 + WebSocket；部署：Docker Compose + Nginx（6 服务：web/api/worker/mysql/redis/nginx）
- 平台接入：钉钉 Stream 长连接（免公网）+ 群机器人 Webhook 加签 / 单聊 batchSend；飞书官方 lark-oapi 长连接 + reply 原路回复。

## 3. 仓库结构与事实源

仓库根（本机当前工作区）：`C:/doc/project/UnifiedMessagesManagement`；工作分支 `harness/bootstrap`（远端同名，GitHub 默认分支仍是 `main`）。历史交接中出现的 `E:\WorkBuddyChats\JJBook\...` 为旧机器路径，已失效。

| 路径 | 内容 |
|---|---|
| `AGENTS.md` | 项目宪法：红线、事实源顺序、启动仪式、完成定义、角色权限、Git 纪律 |
| `.harness/` | feature_list.json（唯一任务状态）、gates.json、roles.json、execution-plan.json、progress.md（交接导航）、scripts/（验证器）、evidence/（SHA-256 证据） |
| `contracts/` | message.schema.json、openapi.json、schema.sql（G2 已冻结，变更须 ADR+审批） |
| `src/core/` | 平台无关核心：schema/state_machine/store/mapping/router/service/feedback |
| `src/runtime/` | 真实运行时装配：credentials/transports/repo/hub/ingress/outbox/app/serve/feishu_ws、receipt_query、ai/ 等 |
| `connectors/` | dingtalk_adapter.py、feishu_adapter.py（IM-03/04 验收对象）；live_dingtalk_evidence.py 为用户证据脚本 |
| `web/` | Vue 3 前端：三栏值班台 + 双主题/显示偏好；消息流、会话回复、待办、状态时间线、异常、登录、统计、演示、AI 供应商面板等组件 |
| `docs/` | 需求分析 v1.1、design/adr/、testing/、平台联调记录、提交资料 |
| `.workbuddy/memory/` | WorkBuddy 会话记忆（MEMORY.md 长期口径 + 每日日志；**已被 Git 跟踪**） |
| `demo/` | main 分支 42 文件；当前分支仅有 1 个被跟踪文件 `demo/统一消息管理_初赛提交/.workbuddy/memory/2026-11-18.md`。引用其中技术性内容须用户授权 |

**事实源顺序**（冲突时不得自选最有利的一份）：赛题原文与需求基线 > feature_list.json > gates.json > roles.json > contracts/design/源码/测试/evidence > progress.md > docs/index.md。日期以 execution-plan.json 为准；任务报告和聊天记录不是事实源。

## 4. 治理模型（Harness）

- `passes` **只能**由 `python .harness/scripts/harness.py verify <TASK_ID>` 改写，禁止手工编辑；`status=completed` ≠ 任务通过。
- `verification.ready=false` 的任务不得开工实现：先由 Arch/Super 补齐文件证据、命令与量化阈值并**单独提交**；补规则 ≠ 通过。
- 每个任务有受保护验证器（check_scaffold / check_core / check_web / check_qa_core / check_connector / check_feedback），各 8 项量化阈值；Dev 无权修改验证器。
- 证据文件 SHA-256 锚定：改动已通过任务的 `verification.files` 会触发级联失效，须按依赖顺序重新 verify。
- 质量门 G0~G7 由 `gate` 命令判定（G7 为产品化首批，2026-12-14 Owner 裁决提前至决赛前）；外部信任锚 = CODEOWNERS + main 分支保护；`human_required=true` 任务须 `--human-approved-by "廖俊健"`，AI 不得代填。
- 角色 = persona + 可写路径（roles.json）：Dev-Core 只写 src/tests/scripts；Dev-Connector 写 connectors/；QA 只写 tests/docs/testing，不得改产品代码让测试假绿。
- **一次只选一个已解锁主任务**；同任务无新证据连续 2 次失败即停止交接。

**每次会话启动仪式**：
```
python .harness/scripts/harness.py doctor
python .harness/scripts/harness.py validate
python .harness/scripts/harness.py status
git log --oneline -8
```
然后读 `.harness/progress.md`「当前交接」与本任务 DoD。

## 5. 关键历史裁决（继续有效的口径）

1. **DS-07 已删除**（2026-11-26 用户裁决）：不要求 PDF 成品与 ≤10 页实测，任务总数 33→32，G4 必需 5→4；初赛文档以 DOCX 为准。不得重新引入 PDF/页数门禁。（33→32 是当时的口径；随后新增 G5/G6/G7 任务，当前总数 **38**，不得用 32 解读现状。CL-03 决赛文档的 ≤15 页实测属决赛交付物，与本次裁决不冲突。）
2. **飞书口径撤销**（2026-11-30）：11-28「飞书留给用户补齐」已作废，飞书 Adapter 由本项目实现（IM-03）。
3. **ADR-0002 等价裁决**（2026-12-07 10:12，Owner 廖俊健）：独立脚本客户端截图曾等价归档 M1/M2 使 IM-03/04 通过。**同日 20:09 已用仓库 Adapter 真机复跑三条链路并重新 verify**（飞书群 @ `code=0/msg=success`；钉钉群 @ `errcode=0`；钉钉单聊 `errcode=0` 且三个接收者列表全空），「非本仓库 Adapter」的语义局限对 IM-03/04 **不再成立**；ADR 保留为历史归档。证据：`.harness/evidence/IM-03|IM-04/adapter-live-run-2026-12-07.json`。
4. **ENV_MAP 误报修复**（2026-12-07 用户裁决）：`src/runtime/credentials.py` 改为由键名派生环境变量名，消除凭据扫描误报；曾引发 19/32→13/32 级联，已按 IM-01→02→05→QA-01→03→04 顺序恢复。
5. **PREP-03 证据局限**（永久保留）：其通过仅表示「证据归档+人工批准」，接收侧是 Web 界面截图而非平台侧回调，不得对外表述为完整平台闭环验证。
6. **静态判定边界**：check_scaffold 8/8 ≠ 脚手架可运行；lint 接线 ≠ lint 已跑绿；check_web 8/8 ≠ 已联调/登录实测；check_feedback 8/8 ≠ M3 现场验收（由 gate G3 承担）。

## 6. 红线清单（AI 必须遵守）

- 未经用户**明确批准**不 push、不发布、不真实发消息、不系统级安装、不删除/重置数据环境。
- 不虚构任何连通/测试/部署/页数证据；不把静态原型、Mock、契约解析、Harness 自检冒充产品闭环验证。
- 不删任务、不改写任务描述、不降阈值、不删失败用例、不手工改 passes、不修改历史伪造进度。
- 真人批准人固定「廖俊健」，AI 不得代填或自拟。
- **凭据红线**：真实密钥值只存在于本地凭据文件，绝不写入 Git/记忆/报告/截图/日志（`.workbuddy/memory/*` 已被跟踪，写进记忆等于推上 GitHub）。提交一律精确 `git add`，禁止 `git add .`。
- 遇到计划不完整、要求冲突或不明确事项，先向用户确认，不得猜测或把候选方案写成既定事实。
- 密钥只从环境变量或本地 `.env` 读取；不打印、不入库。

## 7. 当前快照（截至 2026-12-17 文档同步，会过期，以实时 status 为准）

> **最新更新（2026-12-17 深夜）**：CL-02、CL-04 与 IM-07 可选 AI 摘要均已通过，**38/38**，G0–G7 门禁全闭（G5 5/5、G6 4/4）。以下 §7 的明细为当日上午快照，最新以 `harness.py status` 与 `.harness/progress.md` 顶部为准。

- **35/38 任务通过**；G0=3/3、G1=4/4、G2=6/6、G3=6/6、G4=4/4 全闭，**G5=4/5 已过门**（必需 DP-01/02/03 已过，仅可选 IM-07 待验）、**G6=2/4**（缺 CL-02 录屏、CL-04 答辩）、**G7=6/6 全闭**。
- 已通过（35 项）：PREP-01~03、RA-01~04、DS-01~06、IM-01~06、QA-01~04、DP-01~03、CL-01、CL-03、ENH-01、PROD-01~06。未通过（3 项）：IM-07（可选，verification.ready=false，规则未冻结，不阻断决赛）、CL-02（规则已冻结，human_required=true，待录制与人工批准，due 12-19）、CL-04（ready=false，human_required=true，依赖 CL-02 + CL-03，due 12-20）。
- 测试基线（2026-12-17 文档同步复跑，Python 3.12.10）：产品单测 **273/273 OK**、Harness 单测 **33/33 OK**、前端 `node --test` **52 项**（显示偏好 14、AI 纯逻辑 14、归档 12、桌面通知 12）全过；`npm run build` 退出 0（30 modules）。
- 证据链：35 个任务 `result.json` 与 G0~G5、G7 的门禁归档（`gate_state.json`）哈希一致；G6 尚无通过归档。2026-12-17 文档同步对 `README.md` 的修订触发 IM-01 级联失效（16 个已通过任务，含本轮重验涉及的 4 个人工任务）；已如实归档失败记录并依依赖顺序重验 16 项、重闭 G3/G4/G5，结果仍 35/38（详见 `.harness/progress.md` 顶部）。
- Git：分支 `harness/bootstrap`；本轮文档同步前 HEAD 为 `f50df96`（本地领先 `origin/harness/bootstrap` 9 笔，未 push；`git ls-remote` 当次网络失败，远端实时未复核）；本轮同步提交见 `git log -1`（未 push）。
- **2026-12-16~17 已完成**：PROD-06 AI 供应商管理模块（25 后端 + 14 前端用例、四类降级、`ai_calls` 实算指标）；PROD-03 桌面通知（12 项离线单测）；PROD-05 历史归档视图（12 项离线单测）；ENH-01 重档重构（三栏值班台 + 双主题，check_enh_ui 8/8）；2026-12-17 10:35–10:48 真机 Chrome 只读联调（登录、三栏、点选、归档空态、AI 面板只读、主题切换）并修复 2 处样式缺陷后重验 ENH-01；10:49 服务器日志另见 message 7/8 confirm 200 与两次 `PUT /api/v1/ai/active` 200（真实库 2 条 confirmed、ai_calls 0；来源未留名，无验收记录）。写路径与真实供应商调用未做验收；AI 为 Mock 离线验证。
- **前端证据绑定提醒**：`web/src/App.vue`、`web/src/api/stream.js`、`web/src/store/state.js` 属 IM-05；ENH-01 绑定 `App.vue`、`styles.css`、`ui/prefs.*`、多个组件与 `contracts/openapi.json`、`web/package.json`；`MessageWorkbench.vue` 还被 PROD-05/PROD-06 绑定。改任一已通过任务的 `verification.files` 都会级联，事前按 `feature_list.json` 实算闭包。**`README.md` 属 IM-01 证据**：2026-12-17 文档同步已实测触发 16 个已通过任务失效并重验恢复。
- **Owner 裁决**：2026-12-14 深夜——PROD-01~06 六项全压决赛前，决赛直接交 PROD 增强版；初赛冻结包解冻并接受级联重验；CL-02 录屏移到 PROD 完成后（due 12-19）；决赛 12-20 硬截止不变。2026-12-17 Owner 批准 ENH-01 规则冻结/重档重构，以及本次文档同步（含 README 级联重验，人工批准人廖俊健）。
- 本地运行时：`src/runtime` 装配 FastAPI + 钉钉 Stream + 飞书 WS，服务 `http://127.0.0.1:8000`（演示账号 admin/admin123，可用 `UM_ADMIN_USERNAME`/`UM_ADMIN_PASSWORD` 环境变量覆盖）；演示模式 8001 端口用独立演示库与 MockTransport，不等于真机验收；日志 `.runtime/server.log`（已 gitignore）。2026-12-17 真机只读联调使用的 8000 端口服务仍在运行，是否停服由 Owner 确认；真实库 8 条消息（6 replied / 2 confirmed）。本机 `node v22.23.4` 可用。

## 8. 已知风险与待办

- **凭据文件（红线不变）**：真实凭据只在本地 `docs/多平台连接器-信息.txt`，已被 `.gitignore:20` 精确排除、`git ls-files` 未跟踪；**仓库根不存在该文件**。仍**建议轮换全部密钥**（明文存放多日），且提交一律精确 `git add`，禁止 `git add .`；字段构成（仅字段名）：钉钉 CorpId/API Token；连接器 AgentId/AppKey/AppSecret；飞书 App ID/App Secret。
- **评审可见性（待队长决定）**：远端默认分支仍是 `main`（早期 README），评审人打开仓库链接默认看不到 `harness/bootstrap`；需改默认分支或在提交材料中使用分支链接。
- **进度风险（高）**：决赛 12-20 硬截止；剩余 **CL-02 演示录屏（due 12-19，人工，规则已冻结）** 与 **CL-04 模拟答辩与本地兜底（due 12-20，人工，依赖 CL-02+CL-03）**；可选 IM-07 不阻断决赛。录屏前尚待人工确认：PROD-03 通知权限弹窗、PROD-05 非空归档路径（真实库当前 2 条 confirmed / 6 条 replied；2 条 confirmed 来自 10:49 confirm 200 日志，来源未留名；联调时归档为空态）、PROD-06 摘要生成与真实供应商账号/选型评测（须 Owner 另行授权）。
- **文档时效**：本文件 §7、`README.md`、`.harness/README.md` 与 `docs/final/决赛完整文档.md` 为导航/交付文档，会随进度过期；2026-12-17 已按 35/38 实时状态完成一轮同步（README 经 IM-01 级联重验恢复；决赛文档 2.3 重渲染并重验 CL-03）；`docs/index.md` 为原始基线，不参与状态判定。任务状态永远以 `feature_list.json` + `harness.py status` 为准。
- **产品缺口（如实）**：QA-03 走查发现的「平台回执确认入口未接线」已由 PROD-01 的 `src/runtime/receipt_query.py` + worker 装配解决；「事件载荷与设计稿不一致」是否已消除尚未复核，勿断言已修。
- **唯一推荐下一动作**：**CL-02 演示录屏**（5~8 分钟单一闭环，due 12-19，`human_required=true`）→ **CL-04 模拟答辩与本地兜底**（due 12-20，人工，依赖 CL-02+CL-03）。开工前先按 `feature_list.json` 确认依赖/规则；不手工改 passes，不降低门槛。

## 9. 对 AI 回复的要求

- 中文回复，精炼、无废话；结论先行，证据（文件路径、命令、退出码）随附。
- 严格区分「真实已具备 / 设计内容 / 用户陈述 / 可复核证据 / 已创建文件」，不夸大任何通过状态的技术含义。
- 不重建整个项目、不一次性实现所有 Phase、不反复重写同一文件；第二次失败应改变诊断方法而非原样重试。
- 长文档按需读取；子 Agent 只传角色文件 + 当前任务 JSON + 必要契约 + 上次交接，不塞全部历史。
- 结束会话前更新 `progress.md`「当前交接」，写清唯一推荐下一动作；提交前跑 `pre-commit`。