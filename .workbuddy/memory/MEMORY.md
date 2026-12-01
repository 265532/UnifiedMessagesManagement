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
