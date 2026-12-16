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
- 存储：MySQL 8 + Redis 7（契约目标；当前核心/验证用标准库 sqlite3 承载可重跑单测，MySQL 实际部署由 DP 任务承担）
- 接口：REST / OpenAPI 3.1 + WebSocket；部署：Docker Compose + Nginx（6 服务：web/api/worker/mysql/redis/nginx）
- 平台接入：钉钉 Stream 长连接（免公网）+ 群机器人 Webhook 加签 / 单聊 batchSend；飞书官方 lark-oapi 长连接 + reply 原路回复。

## 3. 仓库结构与事实源

仓库根（本机当前工作区）：`C:/doc/project/UnifiedMessagesManagement`；工作分支 `harness/bootstrap`（远端同名，GitHub 默认分支仍是 `main`）。历史交接中出现的 `E:\WorkBuddyChats\JJBook\...` 为旧机器路径，已失效。

| 路径 | 内容 |
|---|---|
| `AGENTS.md` | 项目宪法：红线、事实源顺序、启动仪式、完成定义、角色权限、Git 纪律 |
| `.harness/` | feature_list.json（唯一任务状态）、gates.json、roles.json、execution-plan.json、progress.md（交接导航）、scripts/（验证器）、evidence/（SHA-256 证据） |
| `contracts/` | message.schema.json、openapi.json、schema.sql（G2 已冻结，变更须 ADR+审批） |
| `src/core/` | 平台无关核心：schema/state_machine/store/mapping/router/service |
| `src/runtime/` | 真实运行时装配：credentials/transports/repo/hub/ingress/outbox/app/serve/feishu_ws 等 |
| `connectors/` | dingtalk_adapter.py、feishu_adapter.py（IM-03/04 验收对象）；live_dingtalk_evidence.py 为用户证据脚本 |
| `web/` | Vue 3 前端（消息工作台/回复/待办/状态/异常/登录六组件） |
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

## 7. 当前快照（截至 2026-12-16 中午，会过期，以实时 status 为准）

- **33/38 任务通过**；G0=3/3、G1=4/4、G2=6/6、G3=6/6、G4=4/4 全闭，**G5=3/5 已过门**（缺 IM-07/ENH-01 两个 Could 项）、**G6=2/4**（缺 CL-02 录屏、CL-04 答辩）、**G7=5/6**（PROD-01~05）。
- 已通过（33 项）：PREP-01~03、RA-01~04、DS-01~06、IM-01~06、QA-01~04、DP-01~03、CL-01、CL-03、PROD-01~05。未通过（5 项）：IM-07、ENH-01、CL-02、CL-04、PROD-06。
- 其中 `verification.ready=false` 的 4 项（IM-07、ENH-01、CL-04、PROD-06）**不得开工**，须先由 Arch/Super 补文件、命令、量化阈值并单独提交冻结；CL-02 规则已冻结、`human_required=true`，待录制与人工批准。
- 测试基线（本轮实跑）：产品单测 **248/248 OK**、Harness 单测 **33/33 OK**、前端离线 `node --test`（PROD-03 12/12 + PROD-05 12/12）、`npm run build` 与 eslint 0；`doctor`、`validate`、`pre-commit`、`ci` 均通过。
- 证据链：33 个任务 `result.json` 与 G0~G5 门禁 `result.json` 的 SHA-256 指针（按 LF 规范化）全部匹配，文件证据哈希零漂移，各记录 `git_head` 均为当前 HEAD 的祖先。
- Git：分支 `harness/bootstrap`；12-15 下午已完成文档快照刷新 `d706b69`、DP-02 证据日志补提 `df7d88b`、README/workflow 文案修订触发的级联重验与门禁重闭（至 `0ab7656`）；12-16 上午完成 PROD-03 规则冻结 `b60280e`、实施与级联恢复（至 `adead25`）；12-16 中午完成 PROD-05 规则冻结 `e2b886b` 与实施（未触发级联）。最终 HEAD 与 `origin/harness/bootstrap` 以 `git log -1`、`git ls-remote` 实时核对为准；`ls-remote` 曾遇 502，可用 GitHub API 核对远端指针。
- **12-15 下午文档修订与级联恢复（如实）**：`README.md` 与 `.github/workflows/harness.yml` 是 IM-01 的文件证据，文案修订触发 18 个下游任务失效（失败记录与 G3/G4/G5 失败归档均如实提交），随后按依赖顺序重验 15 项全 0：IM-01/02/03/04/05/06、CL-01、DP-01/02/03、CL-03、QA-01/02/03/04；其中 IM-03/04、DP-02、QA-04 经 Owner 授权以「廖俊健」签署，G4/G5 门禁同口径重闭。**31/38 与各门禁结论未变**；QA-04 提交清单未改动，故未重签 `manifest.remote`。
- **已完成的关键验收（勿再当作待办）**：DP-02 两次纯净 WSL2 演练与 DP-03 部署指南 → G5 过门；QA-04 提交清单经 Owner 复核签署（manifest `remote.commit=b028f680...`、reviewed_by 廖俊健）；12-15 全链路真机复跑（三链路 replied + 双平台回执查询 available）；PROD-01 回执查询通道与 worker 接线、PROD-02 文件/图片四腿实测、PROD-04 已读语义核实；**PROD-03 桌面通知（三类可配置提醒、WS 接线、角标、权限拒绝降级、12 项离线单测，check 8/8 → verify 0）**；**PROD-05 历史归档视图（活跃/归档互斥、occurred_at 闭区间筛选、默认活跃、12 项离线单测，check 8/8 → verify 0；未触发级联）**；历次改动触发的级联重验均已恢复，G3/G4/G5 重闭。
- **前端证据绑定提醒**：`web/src/App.vue`、`web/src/api/stream.js`、`web/src/store/state.js` 是 IM-05 文件证据，改它们会触发 IM-05 及其 8 个下游失效（含 QA-04/DP-02 人工任务与 G3/G4/G5 重闭）；`web/src/notify/`、`web/src/archive/`、`web/src/components/MessageWorkbench.vue`、`web/src/styles.css` 未被绑定，改动不触发级联。
- **Owner 裁决（2026-12-14 深夜）**：PROD-01~06 六项全压决赛前，决赛直接交 PROD 增强版；初赛冻结包解冻并接受级联重验；CL-02 录屏移到 PROD 完成后（due 12-19）；决赛 12-20 硬截止不变，延期风险如实登记。
- 本地运行时：`src/runtime` 装配 FastAPI + 钉钉 Stream + 飞书 WS，服务 `http://127.0.0.1:8000`（演示账号 admin/admin123，可用 `UM_ADMIN_USERNAME`/`UM_ADMIN_PASSWORD` 环境变量覆盖）；演示模式 8001 端口用独立演示库与 MockTransport，不等于真机验收；日志 `.runtime/server.log`（已 gitignore）。本机 `node v22.23.4` 可用，满足 PROD-03 用 `node --test` 跑纯逻辑单测的前置条件。

## 8. 已知风险与待办

- **凭据文件（红线不变）**：真实凭据只在本地 `docs/多平台连接器-信息.txt`，已被 `.gitignore:20` 精确排除、`git ls-files` 未跟踪；**仓库根不存在该文件**，历史交接中「根路径未被忽略」的描述已核实不成立。仍**建议轮换全部密钥**（明文存放多日），且提交一律精确 `git add`，禁止 `git add .`；字段构成（仅字段名）：钉钉 CorpId/API Token；连接器 AgentId/AppKey/AppSecret；飞书 App ID/App Secret。
- **评审可见性（待队长决定）**：远端默认分支仍是 `main`（早期 README），评审人打开仓库链接默认看不到 `harness/bootstrap`；需改默认分支或在提交材料中使用分支链接。
- **进度风险（高）**：决赛 12-20 硬截止，剩余约 4 天内需完成 PROD-06 增强、决赛文档统一修订、CL-02 录屏、CL-04 答辩；IM-07/ENH-01 为 Could 加分项，按升级条款停 Could 保 Must，不得改历史日期制造按期假象。PROD-06 的真实供应商账号申请与选型评测须 Owner 另行授权。
- **文档时效**：本文件 §7 与 `README.md`、`.harness/README.md`、`docs/final/决赛完整文档.md` 属导航/交付文档，会随进度过期；每次会话结束应刷新，`任务状态永远以 feature_list.json + harness.py status 为准`。`docs/index.md` 已声明为原始基线，不参与状态判定。**已知滞后（2026-12-15 Owner 裁决）**：决赛完整文档（md+pdf）仍写「回执查询/文件发送为规划项、PROD-01~06 决赛后实施」，与 Owner 12-14 裁决及 PROD-01/02/04 已通过不符；因该文件是 CL-03 的 SHA-256 绑定证据，按 Owner 本轮裁决**等 PROD 全部完成后统一修订**（重渲染 PDF、刷新证据与报告、重新 verify CL-03），期间不得引用其旧口径作为产品现状。
- **产品缺口（如实）**：QA-03 走查发现的「平台回执确认入口未接线」已由 PROD-01 的 `src/runtime/receipt_query.py` + worker 装配解决；「事件载荷与设计稿不一致」是否已消除尚未复核，勿断言已修。
- **唯一推荐下一动作**：**PROD-06（AI 供应商管理模块，Dev-Core，due 12-18）** 先补验证规则并单独提交冻结 → 再实施（P2-1：供应商/模型注册表、设置界面快捷切换、运行时生效、异常降级、成功率/响应时间/降级率可测量；真实供应商账号与选型评测须 Owner 另行授权）。PROD 全部完成后按 12-15 裁决统一修订决赛文档并重验 CL-03 → CL-02 录屏（due 12-19，由 Owner 拍板演示模式）→ CL-04 模拟答辩（due 12-20）。每任务补规则不等于通过；开工前 `git ls-remote` 复核远端。

## 9. 对 AI 回复的要求

- 中文回复，精炼、无废话；结论先行，证据（文件路径、命令、退出码）随附。
- 严格区分「真实已具备 / 设计内容 / 用户陈述 / 可复核证据 / 已创建文件」，不夸大任何通过状态的技术含义。
- 不重建整个项目、不一次性实现所有 Phase、不反复重写同一文件；第二次失败应改变诊断方法而非原样重试。
- 长文档按需读取；子 Agent 只传角色文件 + 当前任务 JSON + 必要契约 + 上次交接，不塞全部历史。
- 结束会话前更新 `progress.md`「当前交接」，写清唯一推荐下一动作；提交前跑 `pre-commit`。