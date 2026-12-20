# PROD-20 设计：AI 值班参谋（处置建议卡）

- 任务：`.harness/feature_list.json` → PROD-20（G8 / phase 8 / **Could**，Dev-Core，human_required=false，
  依赖 PROD-12、PROD-13 均已通过）
- 契约依据：**ADR-0008**（`docs/design/adr/0008-ai-duty-advisor.md`，Owner 2026-12-20 对话指示「继续下一步」；
  上一轮交接已写明「可选 Could 6 项（PROD-20~25）——须先按 ADR/AGENTS 补齐并冻结验证规则后再实施」）
- 提案来源：`docs/design/feature-completeness-and-innovation-proposal.md` I-01「AI 值班参谋：从『看懂』到『怎么处理』」
- 实施日期：2026-12-20
- 关联：`src/runtime/advisor.py`、`src/runtime/app.py`、`src/runtime/demo.py`、`contracts/openapi.json`、
  `web/src/components/AdviceCard.vue`、`web/src/components/ConversationReply.vue`、`web/src/api/client.js`、
  `web/src/App.vue`、`web/src/styles.css`、`tests/test_prod20_advisor.py`

## 1. 目标

在既有 AI 摘要（PROD-06）之上再走一步：**选中消息 → 生成一张可执行的「处置建议卡」**，给出

1. 分类 `category`、紧急度 `urgency`、建议动作 `suggested_actions`、可一键填入回复框的 `reply_draft`、
   可转为待办备注的 `todo_items`，**每条输出带 `message_id` 回链并标注 `rule` / `ai` 来源**；
2. **人工采纳草稿才进入回复框**，发送仍走既有 `/reply` 幂等与状态机；AI 不自动发送、不自动确认、不改状态；
3. 沿用 PROD-06 四类降级（`budget_exceeded` / `missing_key` / `timeout` / `provider_error`），降级退回规则式；
   **记录建议采纳率**（`adopted / generated`，由 `advice_cards` 实算，不接受手填）。

## 2. 契约增量（ADR-0008，仅 PROD-20）

| 路径 | 方法 | 鉴权 | 说明 |
|---|---|---|---|
| `/api/v1/messages/{messageId}/advice` | POST | 已登录 | 生成处置建议卡（只读消息；404 未知消息） |
| `/api/v1/advice/{adviceId}/adopt` | POST | 已登录 | 记录人工采纳，`{"kind": "draft" \| "todo"}`；404 / 422 |
| `/api/v1/ai/advice-metrics` | GET | 已登录 | 采纳率与降级计数（由 `advice_cards` 实算） |

- 新 schema（5 个）：`AdviceItem`、`AdviceTodoItem`、`AdviceCard`、`AdviceAdoptRequest`、`AdviceMetrics`。
  路径 **31 → 34**、schema **55 → 60**；`/api/v1` 下自动受既有会话中间件保护。
- **未新增** alert/audit 动作、未改 `UnifiedMessage` / `MessagePage` / 状态机 / WS 事件 / 既有路由；
  未改 `ai_calls` 指标口径（建议生成单独记账在 `advice_cards`）。
- 运行时新增侧表 `advice_cards`（SQLite/MySQL 双 DDL）：`message_id`、`created_at`、`source`、`degraded`、
  `error_kind`、`provider`、`model`、`latency_ms`、`category`、`urgency`、`analysis_text`、`actions_json`、
  `reply_draft`、`todo_json`、`adopted_draft`、`adopted_todo`、`adopted_at`、`adopted_by`。
  演示库 `reset()` 会清空该表（message id 会复用，避免旧建议挂到新消息上）。
- 前端 `client.js` 增 `aiAdvice` / `adviceAdopt` / `adviceMetrics` 三条路由常量与
  `adviseMessage(messageId)` / `adoptAdvice(adviceId, kind)` / `adviceMetrics()` 方法；`expand()` 增 `adviceId` 占位。

## 3. 规则引擎（`source=rule`，确定性可单测）

- **分类** `classify(text)`：四类关键词表（财务报销 / 账号权限 / 故障报修 / 客户咨询）按**命中数取最高分**
  （并列取先定义者），未命中归「其他」。
- **紧急度** `urgency_of(text)`：紧急词（紧急/立刻/今天/尽快/严重/中断/投诉/过期/下班前/必须/! 等）→ `high`；
  时间词（明天/本周/下午/稍后/需要/麻烦 等）→ `medium`；否则 `low`；标签 高/中/低。
- **建议动作** `build_rule_actions(category, urgency)`：3 条 = 通用核对 + 类别专属动作 + 紧急度时限动作。
- **回复草稿** `build_rule_draft(message, urgency)`：`您好，已收到您关于「<正文前 24 字>」的反馈，我们正在核实处理，
  会在{30 分钟内 / 今天内 / 稍后}回复您。`——直接可采纳，不含摘要前缀。
- **待办条目** `build_rule_todo(message, category, urgency)`：1 条 `{message_id, title: "跟进（类别·紧急度）：<摘录>", source: "rule"}`。
- **规则式研判** `rule_analysis(category, urgency)`：`【规则式研判】…`。
- 每个 `AdviceItem` = `{message_id, text, source}`；`AdviceTodoItem` = `{message_id, title, source}`。

## 4. AI 研判与四类降级（沿用 PROD-06 口径）

`AdvisorService.generate(message_id)`：

1. `repo.get_message(message_id)`（不存在 → KeyError → API 404）；
2. 规则侧生成分类/紧急度/动作/草稿/待办；
3. 研判尝试：`registry.resolve("summary")` 取当前激活模型 → 与 `AiService.summarize` 相同顺序判定：
   `budget_exceeded` → 不再调用；`not key_present(provider)` → `missing_key`；
   调 `ai.client(model_id, message)`：`TimeoutError→timeout`、`KeyError→missing_key`、其他异常→`provider_error`；
   空输出也按 `provider_error` 降级；**任何降级** → `analysis = rule_analysis(...)`、`source = "rule"`、`degraded = true`；
4. 成功：`analysis = 模型输出`（复用 PROD-06 的模型通道；Mock 供应商为确定性 `【摘要】…` 文本）、`source = "ai"`；
5. `registry.consume()` 计入 PROD-06 预算（与摘要共享预算上限）；`latency_ms` 实测；写入 `advice_cards`；
6. `analysis.source` 与整卡 `source` 一致；规则侧条目恒为 `source="rule"`。

> 说明：PROD-20 不写 `ai_calls`（避免把「建议生成」混入 PROD-06 的摘要成功率/降级率口径）；
> 建议侧自己的降级计数由 `advice_cards.degraded` 实算（`degraded_generated`）。

## 5. 人工采纳与采纳率

- `adopt(advice_id, kind, actor)`：`kind ∈ {"draft","todo"}`，否则 `AdviceError`（422）；建议不存在 `AdviceNotFound`（404）。
  `draft` → `adopted_draft=1`；`todo` → `adopted_todo=1`；同时写 `adopted_at` / `adopted_by`。
  **不写消息表、不改 status / version、不写 outbox / 状态历史、不发平台请求。**
- `metrics()`：`generated`、`adopted`（至少采纳一项的卡数）、`draft_adopted`、`todo_adopted`、
  `adoption_rate = adopted / generated`（0 → 0.0）、`ai_generated`、`rule_generated`、`degraded_generated`。
  重复采纳不重复计数。
- 前端「采纳草稿到回复框」→ `adoptAdvice(id,"draft")` → `emit("use-draft", reply_draft.text)` →
  `ConversationReply.applyAdviceDraft(value)` 仅设置 `text.value`（进回复框、仍可编辑）；用户必须自己点
  「发送回复」→ 既有 `client.reply()` / `/reply` 幂等与状态机。**AI 不发送、不确认、不改状态**。
- 前端「转为待办备注」→ `adoptAdvice(id,"todo")` → 既有 `client.updateTodo(messageId, {note: todo.title})`
  （PROD-13 的 `PATCH /api/v1/todos/{messageId}`，只写内部备注，不改消息状态）。不新增待办表。

## 6. 前端（`AdviceCard.vue` + `ConversationReply.vue` + `App.vue`）

- `AdviceCard.vue`：props `client` / `messageId`；`生成处置建议`（重新生成）→ `adviseMessage`；
  展示分类/紧急度/来源徽标（AI 研判 / 已降级为规则式 + `errorReason` 原因）/模型与耗时；
  研判（含「查看原文 #id」回链）、建议动作列表（每条 rule 徽标 + `#message_id` 链接）、回复草稿（`采纳草稿到回复框`）、
  待办建议（`转为待办备注`）、建议采纳率（已采纳/生成 · AI 生成 · 规则降级）。
  操作成功/失败都有 `banner` 提示；`@use-draft` / `@todo-saved` / `@select` 事件。
- `ConversationReply.vue`：在回复框下方挂载 `<AdviceCard>`；`applyAdviceDraft(value)` 把草稿填进 `text`；
  `@todo-saved` → `emit("refresh")`；`@select` 向上转发。`App.vue` 给 `<ConversationReply>` 补 `@select="selectMessage"`。
- 切换消息时 `AdviceCard` 重置；`watch(text)` 的草稿自动保存（PROD-19）对采纳填入的草稿同样生效。
- `styles.css` 增 `.advice-*`（复用既有令牌/按钮、≤620px 收窄）；新增 `web/src/components/AdviceCard.vue`
  并保持 `web/src` 平台隔离（无平台域名/凭据字面量）。未新增前端依赖。

## 7. 红线与诚实边界

- **只读 + 人工决定**：生成与采纳都不改消息 `status` / `version`、不写 outbox/history；不调用 `/reply`、`/confirm`。
  单测 `test_generate_is_read_only_does_not_touch_state_version_outbox` / `test_adopt_draft_marks_card_only` /
  `test_http_advice_does_not_change_message` 用状态快照验证。
- **分类/紧急度/动作/草稿/待办是规则式**（关键词/打分），不是语义理解；研判才可能来自模型。
  规则式结果可能不准，界面明确标注 `rule` / `AI` 来源，供值班员判断。
- **Mock 供应商**的研判为确定性 `【摘要】…` 文本（离线演示口径），不代表真实模型效果；真实供应商为候选登记，
  未申请账号、未评测；实机验证只用 Mock + 隔离演示库，未向真实平台/用户发送任何消息、未使用真实凭据。
- **采纳率只统计显式点击**（采纳草稿 / 转为待办）的卡片，不代表草稿最终被发送；不统计其它消息流。
- 不同消息的建议卡各自独立；没有自动生成/自动推荐列表；未改 AI 供应商面板的摘要指标口径。
- 未做「建议历史列表」「跨消息批量建议」「模型微调」；PROD-21~25 仍未解锁。

## 8. 验证（`tests/test_prod20_advisor.py`，34 项）

- `RuleEngineTests`（5）：分类五桶、紧急度三档、动作随类别/紧急度变化、草稿可直接采纳、待办/研判回链。
- `AdvisorServiceTests`（14）：卡片结构与全部回链/来源、只读快照、未知消息 KeyError、四类降级（预算/缺密钥/超时/异常）
  + 空输出与 client KeyError、落库 id 递增、采纳仅记录、双采纳累计、非法 kind/未知 id、采纳率实算（0→0.5→1.0、重复采纳不重复计）、
  清理与 0 安全、预算计数。
- `AdvisorContractTests`（6）：新路由受会话保护、契约 34 路径/60 schema/5 新 schema 与枚举、app 接线、client 方法/路由、
  `AdviceCard`/`ConversationReply`/`App` 接线且建议卡不调用 reply/confirm/process/retry、advisor 源码不发送不改状态、
  ADR-0008 与验证规则冻结。
- `AdvisorHttpTests`（9）：生成→采纳→采纳率 HTTP 流程、只读快照、404/422、预算降级 HTTP、未登录 401、agent 也可用。

实机（`.runtime/p20_browser.mjs`，隔离演示库 + 无头 Chrome/CDP）**17/17**：真实键鼠登录 → 选中报销消息 → 生成建议卡
（财务报销/高/AI 研判）→ 建议动作 3 条、待办 1 条、`#1` 回链与 rule/AI 标注 → 采纳草稿进回复框（提示不自动发送）→
消息 stored/1 不变 → 采纳率 1/1 → 转为待办备注写入既有 todo.note → 状态仍 stored/1 → 界面 100% → 切 deepseek（缺密钥）
重新生成 → 已降级为规则式 + 未配置密钥 + 【规则式研判】→ 切回 mock → 0 意外控制台报错。

## 9. 级联

触碰契约/后端/前端共享绑定文件 → SEED 13 项，失效闭包 **32** 项（DS-05、DS-06、IM-03~07、QA-02~04、ENH-01、
DP-01~03、CL-01~04、PROD-06~19）。两轮重验后重闭 G2/G3/G4/G5/G6/G7，并因 `PROD-07~19` 重验重闭 **G8**；
ENH-01 证据 5 键（styles/app/reply/client/contract）LF 重绑 + 报告「PROD-20 重验登记」。其余不受影响任务保持原证据。
