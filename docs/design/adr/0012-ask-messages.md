# ADR-0012：PROD-24 问消息（自然语言检索问答）契约增量与验证规则冻结

- 状态：**已批准（据 Owner 本会话指示记录，AI 未代拟批准）**
- 日期：2026-12-20
- 决策人：廖俊健（项目 Owner）
- 关联：ADR-0007（G8 立项；PROD-20~25 契约增量另走 ADR）、ADR-0008（PROD-20）、ADR-0011（PROD-23）、
  PROD-24、PROD-08（服务端搜索）、PROD-06（AI 供应商/降级）

## 背景

PROD-23 已于 2026-12-20 通过并收口（55/57）。上一轮交接写明「**唯一推荐下一动作**：PROD-24 问消息：自然语言检索问答
（提案 I-05；依赖 PROD-08、PROD-20 均已通过；…需新增契约与 ADR-0012 → 先冻结规则再实施）」。Owner 随后指示「继续下一步」。

## Owner 指示（批准依据，逐字记录）

> 「继续下一步」

（前置上下文：上一轮交接「**推荐下一动作：PROD-24**（依赖 PROD-08、PROD-20 均已通过；自然语言→结构化筛选→只读摘要 +
`message_id` 回链，模型不可用退关键词搜索；需新增契约与 ADR-0012，先冻结规则再实施）」。）

## 决策 1：契约增量（仅 PROD-24）

| 路径 | 方法 | 鉴权 | 说明 |
|---|---|---|---|
| `/api/v1/ask` | POST | 已登录（沿用会话权限：admin/agent 都可用） | 自然语言提问 → 结构化筛选 → 只读摘要回答；每条结论带 `message_id` 回链 |

- 新 schema（6 个）：`AskRequest`、`AskFilters`、`AskAnswer`、`AskConclusion`、`AskReference`、`AskResult`。
  路径 **43 → 44**、schema **77 → 83**。
- **不新增数据表**：`ask` 只读——复用既有 F-01 服务端搜索（`RuntimeRepo.list_messages` 的
  platform/status/q/date_from/date_to），不写 messages/outbox/rule 表/审计；不持久化提问与回答。
- 响应 `AskResult`：`question`、`filters`（解析出的结构化条件：platform/status/date_from/date_to/keyword）、
  `filters_used`（实际用于检索的条件）、`search_mode`（`structured`｜`keyword`｜`keyword_fallback`）、`matched`（命中总数）、
  `answer{text,source,degraded,error_kind,provider,model,latency_ms}`、`conclusions[{message_id,text}]`（每条结论带 message_id）、
  `references[{message_id,platform,sender_name,status,occurred_at,content_excerpt}]`、`created_at`。
- 自然语言 → 结构化筛选（规则式、确定性、可单测）：平台词（飞书/钉钉/feishu/dingtalk）、状态词（待处理/已回复/已确认/
  已处理/失败/死信/回复中…）、时间词（今天/昨日/昨天/最近 N 天/最近一周/最近 7 天/显式 `YYYY-MM-DD` 日期）、
  关键词（去掉时间/平台/状态/疑问停用词后的剩余片段，字典序取最长；`keywords` 给出全部片段）。
- 摘要回答：复用 PROD-06 注册表/模型通道/预算与四类降级（`budget_exceeded`/`missing_key`/`timeout`/`provider_error`）：
  - 成功：`answer.source="ai"`、`search_mode` 为 `structured`（含平台/状态/日期条件）或 `keyword`（仅关键词）；
  - **任何降级**：`answer.source="rule"`、`degraded=true`、`error_kind=…`、`search_mode="keyword_fallback"` ——
    改用**关键词检索**（只用 `keyword`，丢弃平台/状态/日期条件）并给出规则式回答；仍返回 `references`/`conclusions`。
- 「每条结论附 message_id 可跳回原文」：`conclusions` 每项 `{message_id, text}`；`references` 每项含 `message_id`；
  前端点击 `#message_id` 即 `selectMessage` 跳回消息值班台原文。
- **只读**：不修改任何消息 `status`/`version`、不写 outbox、不写命中/规则/审计；沿用会话权限（`/api/v1` 下自动 401 未登录）。
- 不新增 AI 场景/模型配置；不改 `ai_calls` 口径；不写 `ai_calls`（提问不改变 PROD-06 摘要指标）。

## 决策 2：PROD-24 验证规则冻结（`ready: false → true`）

- `verification.files`：
  - `src/runtime/ask.py`，必需内容 `["ask", "message_id"]`；
  - `web/src/components/AskPanel.vue`，必需内容 `["问消息"]`。
- `verification.commands`：`["python -m unittest tests.test_prod24_ask -v"]`。
- 阈值由专用单测 `tests/test_prod24_ask.py`（≥12 项）承载：自然语言解析（平台/状态/时间/关键词）、检索与 message_id 回链、
  AI 摘要成功与四类降级（→关键词搜索）、空结果、只读、会话权限（agent 可用/匿名 401）、契约与前端接线。

## 不变项

- 不修改任何既有任务（PROD-01~23）的描述、阈值或已归档证据（如字节变化则按级联重绑/重验）。
- 真实平台发送、真实凭据、push/发布仍须 Owner 明确授权（本 ADR 不授权）。
- 本轮仅 PROD-24；PROD-25 仍 `ready=false`，不因本 ADR 自动解锁。

## 审批留痕

```yaml
status: approved
approved_by: 廖俊健
recorded_at: 2026-12-20T22:00:00+08:00
decision_ref: 2026-12-20 Owner 对话指示「继续下一步」（接续上一轮交接「推荐下一动作：PROD-24 … 需新增契约与 ADR-0012，先冻结规则再实施」）
scope: PROD-24 契约增量（POST /api/v1/ask + 6 schema；无新表、只读）与验证规则冻结（ready=true）
pending: PROD-25 的契约增量与验证规则另行决定；真实平台发送/凭据/push 另行批准
```
