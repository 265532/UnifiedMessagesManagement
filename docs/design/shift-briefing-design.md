# PROD-21 设计：交班简报 / 值班日报

- 任务：`.harness/feature_list.json` → PROD-21（G8 / phase 8 / **Could**，Dev-Core，human_required=false，依赖 PROD-08）
- 契约依据：**ADR-0009**（`docs/design/adr/0009-shift-briefing.md`，Owner 2026-12-20 指示「继续下一动作」；
  上一轮交接「唯一推荐下一动作：PROD-21 … 先补 ADR-0009 与验证规则（`ready=true`）并单独提交，再实施」）
- 提案来源：`docs/design/feature-completeness-and-innovation-proposal.md` I-02「交班简报 / 值班日报」
- 实施日期：2026-12-20
- 关联：`src/runtime/briefing.py`、`src/runtime/app.py`、`src/runtime/demo.py`、`contracts/openapi.json`、
  `web/src/components/BriefingPanel.vue`、`web/src/components/MessageWorkbench.vue`、`web/src/api/client.js`、
  `web/src/App.vue`、`web/src/ui/help.js`、`web/src/styles.css`、`tests/test_prod21_briefing.py`

## 1. 目标与 DoD

1. **按班次时间窗汇总**：新增 / 已办结 / 待处理 / 失败 / 回执超时 / 待回执 / 完成率 / 首响与办结时长 / 高频分类，
   附一段 AI 摘要（**失败退纯数据**）；
2. **简报快照落库**，数字可**回链消息列表**；支持**复制 Markdown** 与**导出**（`.md` / `.csv`）；
3. **只统计，不代替人工确认**：不改消息状态/version，不写 outbox，不调用回复/回执确认；「确认交班」由人工显式触发，
   只记录班次边界（by/at/note）。

## 2. 契约增量（ADR-0009，仅 PROD-21）

| 路径 | 方法 | 说明 |
|---|---|---|
| `/api/v1/briefings` | POST | 按时间窗生成快照（窗口缺省=最近 8 小时；`window_start`/`window_end` 成对；`label`≤60） |
| `/api/v1/briefings` | GET | 历史快照列表（`limit` 1..100，默认 20，最新在前）→ `{items, total}` |
| `/api/v1/briefings/{briefingId}` | GET | 单个快照（冻结计数/links/summary/handover） |
| `/api/v1/briefings/{briefingId}/export` | GET | `format=markdown\|csv`（默认 markdown）→ 附件 `text/markdown` / `text/csv`（CSV 带 BOM、`no-store`） |
| `/api/v1/briefings/{briefingId}/handover` | POST | 人工确认交班（`note`≤200）→ 写 `handover{by,at,note}` |

- 新 schema（6）：`BriefingGenerateRequest`、`BriefingCounts`、`BriefingSummary`、`BriefingSnapshot`、`BriefingList`、
  `BriefingHandoverRequest`。路径 **34 → 38**、schema **60 → 66**；`/api/v1` 下自动受既有会话中间件保护。
- 运行时新增侧表 `briefings`（SQLite/MySQL 双 DDL）：`created_at`、`window_start/end/label`、`generated_by`、
  `new_count/closed_count/completion_rate`、`summary_source/degraded/error_kind/summary_text`、
  `snapshot_json`（冻结快照）、`handover_by/at/note`。`demo.reset()` 会清空（消息 id 复用防回链错位）。
- **未改** `UnifiedMessage` / 状态机 / WS / 既有 `/export` / `ai_calls` 口径 / 既有路由；未新增依赖。

## 3. 统计口径（全部实算，不手填）

窗口：消息 `occurred_at` 解析为 UTC 后落在闭区间 `[window_start, window_end]`（无时区按 UTC；`window_start < window_end`；
跨度 ≤ 31 天；缺省窗口 = `[now-8h, now]`、标签「最近 8 小时」；仅给一端 → 422）。

| 指标 | 口径 |
|---|---|
| `new` | 窗口内消息数 |
| `closed` | 其中 `status=confirmed` |
| `pending` | 其中 `todo_status(status)=pending`（stored/displayed） |
| `failed` | 其中 `status ∈ {send_failed, dead, parse_failed}` |
| `timeout` | 其中曾登记 `receipt_timeout` 反馈事件的消息数 |
| `awaiting_receipt` | 其中 `status=replied` |
| `completion_rate` | `closed / new`（`new=0` → `0.0`） |
| `first_response_avg_seconds` / `_count` | 首次进入 `replying` 的历史时间 − `occurred_at` 的均值（仅对有记录者；负值截 0；无 → `null`） |
| `closed_avg_seconds` / `closed_duration_count` | 首次进入 `confirmed` 的历史时间 − `occurred_at` 的均值 |
| `top_categories` | 复用 PROD-20 `advisor.classify` 的规则分类，按命中数降序取前 5 |
| `by_platform` / `by_status` | 窗口内分布 |
| `links` | `new/closed/pending/failed/timeout/awaiting_receipt` 各口径的 message_id 列表（升序）→ 回链 |

`disclaimer` 字段固定写入：「只统计，不代替人工确认；交班确认只记录班次边界，不改变消息状态」。

## 4. AI 摘要与四类降级

- 复用 PROD-06：`registry.resolve("summary")` 当前模型、`ai.client(model_id, {"content":{"text": summary_prompt(...)}})`、
  预算 `consume()`；`summary_prompt` 只含聚合数字与高频分类，**不含消息正文/凭据**。
- 判定顺序与 `AiService.summarize` 一致：`budget_exceeded` → `missing_key` → 调用：`TimeoutError→timeout`、
  `KeyError→missing_key`、其他异常→`provider_error`；空输出也按 `provider_error`。
- 成功：`summary.source="ai"`、`text=模型输出`；**任何降级**：`source="rule"`、`text=""`、`degraded=true`、`error_kind=…`
  —— 界面显示「AI 摘要不可用（原因）· 已退回纯数据版」，简报仍生成并落库。
- 不写 `ai_calls`（建议/简报调用不计入 PROD-06 摘要成功率口径）；预算仍与摘要共享。

## 5. 快照、导出与人工交班

- `generate()`：实算 → 摘要 → 写入 `briefings`（`snapshot_json` 冻结当时计数/links/摘要）→ 返回 `BriefingSnapshot`。
  快照落库后不受后续消息状态变化影响（单测 `test_snapshot_is_frozen_after_message_changes`）。
- `render_markdown(snapshot)`：`# 交班简报 · <label>` → 元信息 / 核心指标表 / 平台分布 / 高频分类 / AI 摘要（或纯数据版说明）/
  回链消息（`#id` 列表）/ 交班确认。`render_csv(snapshot)`：`section,item,value` 三列、UTF-8 BOM、`\n` 行结束。
  导出为附件响应（`briefing-<id>.md|csv`、`X-Content-Type-Options: nosniff`、`Cache-Control: no-store`）。
- `handover()`：人工 POST 才写 `handover_by/at/note`；**不**改消息 `status`/`version`、不写 outbox/状态历史、不调用
  `/confirm` 或 `/reply`；重复确认会更新 by/at/note（仍只记边界）。

## 6. 前端

- 新增第 8 个主视图「交班简报」（`BriefingPanel.vue`，`views` 中 `stats` 之后、`ops` 之前）；快捷键 `Alt+1..8`
  （`ui/help.js` 的 `SHORTCUTS` 文案与 `resolveShortcut` 同步扩展，帮助弹层显示 8 个视图）。
- `BriefingPanel.vue`：
  - 时间窗预设（最近 8 小时 / 今日 00:00 至今 / 最近 24 小时 / 自定义 datetime-local）+ 班次标签；
  - 「生成交班简报」→ `createBriefing`（`windowStart/windowEnd/label` → snake_case 请求体）→ 显示冻结快照；
  - KPI 卡（新增/已办结/待处理/失败/回执超时/待回执 + 完成率/首响均值/办结均值；时长美化为秒/分钟/小时）；
  - 数字卡/`各口径回链消息` 可点击 → `emit("drill", {bucket,label,messageIds})` → `App.focusFromBriefing` 切回
    「消息值班台」并把 `messageIds` 交给 `MessageWorkbench` 做**回链过滤**；
  - 「复制 Markdown」→ `briefingExport(id,"markdown")` → `navigator.clipboard.writeText`（不支持时提示用导出）；
    「导出 .md / .csv」→取文本 → `Blob` + `a[download]`；操作成功/失败有 `banner` 提示；
  - 「确认交班」→ `handoverBriefing(id,note)` → 更新 `handover` 区；历史快照列表可切换查看（最新在前）；
  - AI 摘要区：`source=ai` 显示正文；`rule` 显示「AI 摘要不可用（`errorReason`）· 已退回纯数据版」；
  - 页头注明「只统计不代替人工确认」。
- `MessageWorkbench.vue`：新增 `focusIds`/`focusLabel` props 与 `clear-focus` 事件；`focusSet` 临时过滤（空即常规视图）；
  `focusExtra` 对当前加载列表缺失的 id 调 `getMessage` 补拉；显示「来自交班简报的回链：…（N 条）」横幅 + 清除按钮；
  `resetFilters` 也会清回链。**`filterMessages`/归档-活跃互斥语义不变**。
- `App.vue`：`briefingFocus` ref、`focusFromBriefing()`（`selectView({key:"inbox"})`）、`<BriefingPanel @drill>`、
  给 `<MessageWorkbench>` 传 `:focus-ids` / `:focus-label` / `@clear-focus`。
- `client.js`：`briefings` / `briefing` / `briefingExport` / `briefingHandover` 路由；`expand()` 支持 `{briefingId}`；
  `request()` 支持 `text: true` 文本响应（导出）；`listBriefings(limit)`、`createBriefing({windowStart,windowEnd,label})`、
  `getBriefing`、`briefingExport(id,format)`、`handoverBriefing(id,note)`。
- `styles.css`：`.briefing-*`（page/form/kpi/block/cats/links/history/focus，复用既有令牌与按钮）与 ≤900/620px 响应式。

## 7. 红线与诚实边界

- **只统计**：`briefing.py` 不写 `messages`/`outbox`/`message_status_history`，不调用 `confirm_ack`/`update_status`/`reply`；
  单测用消息状态、历史计数、outbox 计数快照对比；HTTP 与实机亦验证生成/交班前后 `status`/`version` 不变。
- **「确认交班」是人工动作**：只在 POST `/handover` 时写边界，不代表对消息回执的确认，也不自动确认任何消息；
  快照 `disclaimer` 明示「只统计，不代替人工确认」。
- 分类为 PROD-20 的关键词规则分类（启发式）；首响/办结时长基于 `message_status_history` 的 `replying`/`confirmed`
  首次进入时间，缺历史记录者不计入均值（`count` 字段如实给出样本数）。
- AI 摘要为 Mock 供应商的确定性文本（离线演示口径），非真实模型效果；真实供应商为候选登记、未评测。
- 快照是生成时刻的冻结视图；之后的 WS 更新不会回写历史快照（要最新数据需重新生成）。
- 回链过滤仅作用于已加载消息 + 按 id 补拉的详情；不新增服务端「按 id 列表查询」路由（沿用既有 `getMessage`）。
- 未做 PDF 导出（DoD 只要求「复制 Markdown 与导出」；本项提供 .md 与 .csv）；未做定时自动日报/邮件推送；
  未改其它视图；PROD-22~25 仍未解锁。
