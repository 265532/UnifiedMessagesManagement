# ADR-0008：PROD-20 AI 值班参谋（处置建议卡）契约增量与验证规则冻结

- 状态：**已批准（据 Owner 本会话指示记录，AI 未代拟批准）**
- 日期：2026-12-20
- 决策人：廖俊健（项目 Owner）
- 关联：ADR-0007（G8 立项；创新点 PROD-20~25 的契约增量「实施前另走 ADR」）、
  `docs/design/feature-completeness-and-innovation-proposal.md` I-01、PROD-20、PROD-06、PROD-13

## 背景

G8 必需 13 项（PROD-07~19）已于 2026-12-20 全部通过并闭合 G8 门禁；剩余 6 项 Could
（PROD-20~25）的验证规则当时 `ready=false`，按 AGENTS.md 与 ADR-0007 不得开工。

上一轮交接写明：「可选 Could 6 项（PROD-20~25）——其 `verification.ready=false`，须先按
AGENTS/ADR-0007 由 Arch/Super 补齐并冻结验证规则（`ready=true`）后再实施」。Owner 随后指示
「继续下一步」。据此选定 **PROD-20 AI 值班参谋（处置建议卡）** 为下一项（提案 I-01，标注「优先」；
依赖 PROD-12 / PROD-13 均已通过），并补齐本 ADR 与验证规则。

## Owner 指示（批准依据，逐字记录）

> 「继续下一步」

（前置上下文：上一轮交接列出「若继续，可选 Could 6 项（PROD-20~25）——须先按 ADR/AGENTS 补齐
并冻结验证规则（ready=true）后再实施」，以及「建议下一动作：PROD-19」已完成的交接摘要。）

据此：**仅**批准 PROD-20 的下列契约增量与验证规则冻结；PROD-21~25 的契约增量/规则仍不在
本 ADR 范围，实施前另行决定与记录。

## 决策 1：契约增量（仅 PROD-20）

| 路径 | 方法 | 鉴权 | 说明 |
|---|---|---|---|
| `/api/v1/messages/{messageId}/advice` | POST | 已登录 | 为选中消息生成一张「处置建议卡」（只读消息；不发送、不确认、不改状态/version） |
| `/api/v1/advice/{adviceId}/adopt` | POST | 已登录 | 记录人工采纳（`kind: draft`＝采纳回复草稿进入回复框 / `kind: todo`＝转为待办备注）；只记采纳，不改消息 |
| `/api/v1/ai/advice-metrics` | GET | 已登录 | 建议采纳率与降级计数（由 `advice_cards` 实算，不接受手填） |

- 新 schema（5 个）：`AdviceItem`、`AdviceTodoItem`、`AdviceCard`、`AdviceAdoptRequest`、
  `AdviceMetrics`。路径 31 → **34**、schema 55 → **60**。
- 运行时新增侧表 `advice_cards`（SQLite/MySQL 双 DDL）：记录 message_id、source（rule/ai）、
  degraded、error_kind、provider/model/latency、category、urgency、actions/reply_draft/todo 的
  JSON、`adopted_draft`/`adopted_todo`/`adopted_at`/`adopted_by`。**不改 `UnifiedMessage` 契约、
  不改 `messages` 表、不改状态机与 `ai_calls` 指标口径**（建议调用单独计入 `advice_cards`）。
- 复用 PROD-06 的模型注册表、预算计数与四类降级：`budget_exceeded` / `missing_key` / `timeout` /
  `provider_error`；降级时全部输出退回规则式（`source=rule`），主闭环不阻断。
- 复用 PROD-12 的回复模板/草稿流与 PROD-13 的待办侧表（「转为待办」走既有
  `PATCH /api/v1/todos/{messageId}` 写内部备注，不新增待办表）。
- 红线：AI 不自动发送、不自动确认、不修改消息 status/version；「采纳草稿」只把文本填入回复框，
  发送仍走既有 `/reply` 幂等与状态机。所有建议条目带 `message_id` 回链并标注 `source`（rule/ai）。

## 决策 2：PROD-20 验证规则冻结（`ready: false → true`）

- `verification.files`：
  - `src/runtime/advisor.py`，必需内容 `["advice", "adoption_rate"]`；
  - `web/src/components/AdviceCard.vue`，必需内容 `["处置建议"]`；
  - `web/src/api/client.js`，必需内容 `["adviceMetrics"]`。
- `verification.commands`：`["python -m unittest tests.test_prod20_advisor -v"]`。
- 阈值由专用单测 `tests/test_prod20_advisor.py`（≥12 项）承载：四类降级、rule/ai 来源、每条
  `message_id` 回链、采纳率实算、不自动改状态/version、契约与前端接线、全量回归；任务通过仍仅由
  `harness.py verify PROD-20` 写入。

## 不变项

- 不修改任何既有任务（PROD-07~19）的描述、阈值或已归档证据；不改 `UnifiedMessage`/状态机/WS 契约。
- 真实平台发送、真实凭据、push/发布仍须 Owner 明确授权（本 ADR 不授权）。
- 本轮仅 PROD-20；PROD-21~25 仍 `ready=false`，不因本 ADR 自动解锁。

## 审批留痕

```yaml
status: approved
approved_by: 廖俊健
recorded_at: 2026-12-20T18:10:00+08:00
decision_ref: 2026-12-20 Owner 对话指示「继续下一步」（接续上一轮交接「可选 Could 6 项（PROD-20~25）——须先按 ADR/AGENTS 补齐并冻结验证规则（ready=true）后再实施」）
scope: PROD-20 契约增量（3 路由 / 5 schema / advice_cards 侧表）与验证规则冻结（ready=true）
pending: PROD-21~25 的契约增量与验证规则另行决定；真实平台发送/凭据/push 另行批准
```
