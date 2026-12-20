# PROD-24 设计：问消息（自然语言检索问答）

- 任务：`.harness/feature_list.json` → PROD-24（G8 / phase 8 / **Could**，Dev-Core，human_required=false，
  依赖 PROD-08、PROD-20）
- 契约依据：**ADR-0012**（`docs/design/adr/0012-ask-messages.md`，Owner 2026-12-20 指示「继续下一步」）
- 提案来源：`docs/design/feature-completeness-and-innovation-proposal.md` I-05「『问消息』：自然语言检索问答」
- 实施日期：2026-12-20
- 关联：`src/runtime/ask.py`、`src/runtime/app.py`、`contracts/openapi.json`、
  `web/src/components/AskPanel.vue`、`web/src/api/client.js`、`web/src/App.vue`、`web/src/styles.css`、
  `tests/test_prod24_ask.py`

## 1. 目标与 DoD

1. **自然语言转结构化筛选**（平台 / 状态 / 日期 / 关键词）→ 对结果做**只读摘要回答**，**每条结论附 `message_id`**
   可跳回原文；
2. **模型不可用退化为关键词搜索**；**只读**、**沿用会话权限**。

## 2. 契约增量（ADR-0012，仅 PROD-24）

| 路径 | 方法 | 鉴权 | 说明 |
|---|---|---|---|
| `/api/v1/ask` | POST | 已登录（admin / agent 同权，未登录 401） | 提问 `{question}`（≤200 字）→ 结构化筛选 → 只读摘要回答 + 结论 + 引用（都带 `message_id`） |

- 新 schema（6）：`AskRequest`、`AskFilters`、`AskAnswer`、`AskConclusion`、`AskReference`、`AskResult`。
  路径 **43 → 44**、schema **77 → 83**。
- **不新增数据表**、不新增审计动作：`ask` 只读——复用 F-01 `RuntimeRepo.list_messages` 的
  `platform/status/q/date_from/date_to`，不写 messages / outbox / rule 表 / audit / `ai_calls`。
- `AskResult`：`question`、`filters`（解析出的条件）、`filters_used`（实际检索条件）、
  `search_mode`（`structured`｜`keyword`｜`keyword_fallback`）、`matched`（命中总数）、
  `answer{text,source,degraded,error_kind,provider,model,latency_ms}`、
  `conclusions[{message_id,text}]`、`references[{message_id,platform,sender_name,status,occurred_at,content_excerpt}]`、
  `created_at`。

## 3. 自然语言 → 结构化筛选（`src/runtime/ask.py`，规则式、确定性）

- **平台**：`飞书`/`feishu` → `feishu`；`钉钉`/`dingtalk` → `dingtalk`。
- **状态**：待处理/未处理/已入库 → `stored`；已回复/待回执 → `replied`；已确认/已办结 → `confirmed`；
  已处理 → `processed`；回复中 → `replying`；发送失败/失败 → `send_failed`；死信 → `dead`；已忽略 → `ignored`；
  解析失败 → `parse_failed`（长词优先，避免「已回复」被短词抢先）。
- **日期**（`date_from`/`date_to`，按消息 `occurred_at` 前 10 位日期串比较，与 F-01 同口径；"今天"= 服务器 UTC 当日，可注入 `now`）：
  今天/今日、昨天/昨日、最近 N 天（1..365，含今天）、最近一周/最近 7 天、本周/这周、显式 `YYYY-MM-DD`（单日或
  `YYYY-MM-DD 到/至/~ YYYY-MM-DD` 区间）。
- **关键词**：去掉被识别的时间/平台/状态短语与疑问停用词（请问/帮我/有哪些/关于/的/里/消息/记录…）后的剩余片段
  （长度 ≥2），`keywords` 给出全部片段，`keyword` 取最长者（并列取先出现）；无剩余 → `keyword=null`。
- 示例：`昨天飞书关于发票的投诉有哪些？` → `{platform: feishu, date_from: 2026-12-19, date_to: 2026-12-19, keyword: 发票, keywords: [发票, 投诉]}`；
  `今天待处理的钉钉消息` → `{platform: dingtalk, status: stored, date_from=date_to=今天, keyword: null}`；
  `最近 3 天关于打印机的消息` → `{date_from: 今天-2, date_to: 今天, keyword: 打印机}`。

## 4. 检索、摘要与降级

- **检索**：`search_messages(repo, filters)` = `repo.list_messages(limit=10, platform=…, status=…, q=keyword, date_from=…, date_to=…)`；
  `matched = total`（命中总数）；`references` 取前 10 条；`conclusions` 取前 5 条（`{message_id, text=excerpt}`）。
  `search_mode`：有平台/状态/日期条件 → `structured`；只有关键词 → `keyword`；降级 → `keyword_fallback`。
- **摘要**（`answer`）：复用 PROD-06 注册表/模型通道/预算与四类降级：
  - `matched == 0`：不调用模型（不消耗预算、不算降级），规则式引导「没有找到…换关键词或去条件」；
  - 成功：`source="ai"`、`text` 为模型输出（Mock 为确定性 `【摘要】…`），`degraded=false`；
  - **任何降级**（`budget_exceeded` / `missing_key` / `timeout` / `provider_error`，含空输出）：
    `source="rule"`、`degraded=true`、`error_kind=…`、`search_mode="keyword_fallback"` ——
    **丢弃平台/状态/日期条件，只用 `keyword` 重新检索**（`filters_used` 仅保留 keyword），
    并以规则式回答（含「模型不可用，已退化为关键词搜索」提示）；仍返回 `conclusions`/`references`。
  - 无关键词而模型降级：退化为无关键词过滤（`q=null`，展示全部消息）。
  - 不写 `ai_calls`（提问不改变 PROD-06 摘要成功率/降级率口径）；预算仍 `consume()`（成功/降级调用都计）。
- **只读**：不写 messages / message_status_history / outbox / audit / ai_calls / rule 表；不改 status/version；
  沿用 `/api/v1` 会话中间件（未登录 401；admin/agent 同权）。

## 5. 前端（`AskPanel.vue` + `App.vue` + `client.js`）

- 新增第 11 个主视图「问消息」（`ASK_VIEW`，rail「自动化」组：规则自动化 → 问消息 →（演示模式）可靠性演练）；
  `views` computed = `[...BASE_VIEWS, RULE_VIEW, ASK_VIEW]`（演示再 push SANDBOX）；**Alt+1..8 不变**。
- `AskPanel.vue`：
  - 输入框（`aria-label="自然语言问题"`）+ 「提问」+ 4 个示例 chip（点击即问）；
  - 结果区：检索方式标签（结构化筛选 / 关键词搜索 / 关键词搜索（模型降级））、解析出的结构化筛选、降级时的
    「实际检索条件」说明、回答（AI 回答 / 规则式回答 + 降级原因 + 模型/耗时）、
    **结论列表（每条 `#message_id` 按钮 + 摘要，点击 `emit("select", id)` → 回消息值班台原文）**、
    引用消息列表（#id、平台、状态、发送人、时间、摘要，均可点击）、只读声明。
- `client.js`：`ask: "/api/v1/ask"` 路由 + `ask(question)` 方法。
- `styles.css`：`.ask-*`（复用令牌；≤620px 收窄）。未新增依赖。

## 6. 红线与诚实边界

- **只读**：`ask.py` 无任何写表/改状态/发送调用（单测源码扫描 + 快照对比 + HTTP + 实机）。
- **模型不可用退化为关键词搜索**：降级时 `search_mode=keyword_fallback` 且检索条件只剩 keyword；不是静默失败。
- 解析为规则式（关键词/日期/状态词），不是通用 NLP/语义理解；未接入向量检索/语义排序。
- 关键词匹配沿用 F-01 `LIKE`：`keyword` 为最长剩余片段（并列取先出现），可能不完全符合用户意图；`keywords` 给出全部片段
  供参考但检索只用 `keyword`；日期按 `occurred_at` 日期字符串（消息本地日期）比较，"今天" 以服务器 UTC 日期为准。
- 日期/状态词覆盖常见说法，未覆盖任意表达（未匹配的词会进入关键词候选）；未做同义词/纠错。
- 未做会话/多轮追问、未做问答历史落库；回答不保证覆盖全部命中（引用最多 10 条、结论最多 5 条，`matched` 给总数）。
- 未做真实模型效果评测（Mock 供应商确定性文本）；未接真实平台；PROD-25 仍未解锁。
