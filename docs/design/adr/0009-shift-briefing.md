# ADR-0009：PROD-21 交班简报 / 值班日报 契约增量与验证规则冻结

- 状态：**已批准（据 Owner 本会话指示记录，AI 未代拟批准）**
- 日期：2026-12-20
- 决策人：廖俊健（项目 Owner）
- 关联：ADR-0007（G8 立项；PROD-20~25 契约增量另走 ADR）、ADR-0008（PROD-20）、
  `docs/design/feature-completeness-and-innovation-proposal.md` I-02、PROD-21、PROD-08、PROD-06、PROD-13

## 背景

PROD-20（AI 值班参谋）已于 2026-12-20 通过并收口（52/57）。上一轮交接写明「**唯一推荐下一动作**：
PROD-21 交班简报 / 值班日报（提案 I-02「优先」）；仍 `ready=false` → 先按同一流程由 Arch/Super 补
ADR-0009 与验证规则（`ready=true`）并单独提交，再实施」。Owner 随后指示「继续下一动作」。

## Owner 指示（批准依据，逐字记录）

> 「继续下一动作」

（前置上下文：上一轮交接的「唯一推荐下一动作：PROD-21 交班简报 / 值班日报…先补 ADR-0009 与验证规则
（`ready=true`）并单独提交，再实施」。）

据此：**仅**批准 PROD-21 的下列契约增量与验证规则冻结；PROD-22~25 的契约增量/规则仍不在本 ADR 范围。

## 决策 1：契约增量（仅 PROD-21）

| 路径 | 方法 | 鉴权 | 说明 |
|---|---|---|---|
| `/api/v1/briefings` | POST | 已登录 | 按时间窗生成交班简报快照并落库（窗口缺省=最近 8 小时；`window_start`/`window_end` 必须成对） |
| `/api/v1/briefings` | GET | 已登录 | 列出历史简报快照（`limit` 1..100，默认 20，最新在前） |
| `/api/v1/briefings/{briefingId}` | GET | 已登录 | 读取单个快照（含链接 message_id 列表） |
| `/api/v1/briefings/{briefingId}/export` | GET | 已登录 | 导出 `format=markdown\|csv`（`text/markdown` / `text/csv` 附件，`no-store`） |
| `/api/v1/briefings/{briefingId}/handover` | POST | 已登录 | **人工**确认交班：只记录 `handover{by,at,note}` 班次边界；不改消息状态、不代表对消息回执的确认 |

- 新 schema（6 个）：`BriefingGenerateRequest`、`BriefingCounts`、`BriefingSummary`、`BriefingSnapshot`、
  `BriefingList`、`BriefingHandoverRequest`。路径 **34 → 38**、schema **60 → 66**。
- 运行时新增侧表 `briefings`（SQLite/MySQL 双 DDL）：生成时间、窗口起止与标签、生成人、
  `snapshot_json`（计数/平台/状态/分类/links/summary 的冻结快照）、交班确认三列。
  **不改 `UnifiedMessage`/状态机/WS/既有导出路由/`ai_calls` 口径**。
- 统计口径（全部由 store 实算，不接受手填）：
  - 窗口按消息 `occurred_at` 闭区间 `[window_start, window_end]`（UTC 归一比较）；
  - `new` = 窗口内消息数；`closed` = 其中 status=`confirmed`；`pending` = 其中 `todo_status == pending`；
    `failed` = 其中 status ∈ {`send_failed`,`dead`,`parse_failed`}；`timeout` = 其中曾登记
    `receipt_timeout` 反馈事件的消息数；`awaiting_receipt` = 其中 status=`replied`；
  - `completion_rate = closed / new`（0 → 0.0）；
  - 首响时长 = 首次进入 `replying` 的历史时间 − `occurred_at`（均值，仅对有该记录的消息计）；
    办结时长 = 首次进入 `confirmed` 的历史时间 − `occurred_at`（均值，仅对已确认消息计）；
  - `top_categories` 复用 PROD-20 规则分类 `advisor.classify` 统计高频分类；
  - `links` 给出 new / closed / pending / failed / timeout / awaiting_receipt 的 message_id 列表（回链）。
- AI 摘要：沿用 PROD-06 的注册表/模型通道/预算与四类降级（`budget_exceeded`/`missing_key`/`timeout`/
  `provider_error`）；成功 `summary.source=ai` + `text`；**失败 `summary.source=rule`、`text=""`（退回纯数据版）**，
  简报仍生成并落库；预算 `consume()` 与摘要共享；不写 `ai_calls`。
- 「确认交班」由人工显式 POST 才写 `handover`；不调用任何消息状态推进或回执确认接口；快照含
  `disclaimer: "只统计，不代替人工确认；交班确认只记录班次边界，不改变消息状态"`。

## 决策 2：PROD-21 验证规则冻结（`ready: false → true`）

- `verification.files`：
  - `src/runtime/briefing.py`，必需内容 `["briefing", "handover"]`；
  - `web/src/components/BriefingPanel.vue`，必需内容 `["交班简报"]`；
  - `web/src/api/client.js`，必需内容 `["createBriefing"]`。
- `verification.commands`：`["python -m unittest tests.test_prod21_briefing -v"]`。
- 阈值由专用单测 `tests/test_prod21_briefing.py`（≥12 项）承载：时间窗与 8 项统计、首响/办结时长、
  四类降级退纯数据、快照/列表/导出（Markdown+CSV）/人工交班、回链 links、只读不改消息、契约与前端接线。

## 不变项

- 不修改任何既有任务（PROD-07~20）的描述、阈值或已归档证据；不改 `UnifiedMessage`/状态机/WS 契约。
- 真实平台发送、真实凭据、push/发布仍须 Owner 明确授权（本 ADR 不授权）。
- 本轮仅 PROD-21；PROD-22~25 仍 `ready=false`，不因本 ADR 自动解锁。

## 审批留痕

```yaml
status: approved
approved_by: 廖俊健
recorded_at: 2026-12-20T18:45:00+08:00
decision_ref: 2026-12-20 Owner 对话指示「继续下一动作」（接续上一轮交接「唯一推荐下一动作：PROD-21 … 先补 ADR-0009 与验证规则（ready=true）并单独提交，再实施」）
scope: PROD-21 契约增量（/api/v1/briefings 4 条路径 / 6 schema / briefings 侧表）与验证规则冻结（ready=true）
pending: PROD-22~25 的契约增量与验证规则另行决定；真实平台发送/凭据/push 另行批准
```
