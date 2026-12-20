# PROD-25 设计：跨平台同事件合并（统一事件）

- 任务：`.harness/feature_list.json` → PROD-25（G8 / phase 8 / **Could**，Dev-Core，human_required=false，依赖 PROD-08）
- 契约依据：**ADR-0013**（`docs/design/adr/0013-cross-platform-event-merge.md`，Owner 2026-12-20 指示「继续」）
- 提案来源：`docs/design/feature-completeness-and-innovation-proposal.md` I-06「跨平台同事件合并」
- 实施日期：2026-12-20
- 关联：`src/runtime/events.py`、`src/runtime/app.py`、`src/runtime/demo.py`、`contracts/openapi.json`、
  `web/src/components/EventCenter.vue`、`web/src/api/client.js`、`web/src/App.vue`、`web/src/styles.css`、
  `tests/test_prod25_events.py`

## 1. 目标与 DoD

1. **内容归一化 + 时间窗识别近似重复，聚合为统一事件并保留来源**；
2. **处理一次联动关联消息**；支持**手动合并 / 拆分 / 撤销**；**契约增量须另走 ADR**（ADR-0013）。

## 2. 契约增量（ADR-0013，仅 PROD-25）

| 路径 | 方法 | 鉴权 | 说明 |
|---|---|---|---|
| `/api/v1/events` | GET | 已登录 | 统一事件列表（成员 `message_id` 回链、平台/状态/摘要、来源） |
| `/api/v1/events/scan` | POST | 已登录 | 自动扫描：归一化 + 时间窗 `window_hours`（默认 24，1..168）+ 相似度 ≥ 0.8 → 跨平台近似重复聚成 `auto` 事件 |
| `/api/v1/events/merge` | POST | 已登录 | 手动合并 ≥2 条**未归组**消息为 `manual` 事件（可给 `title`） |
| `/api/v1/events/{eventId}/split` | POST | 已登录 | 拆分：移出 `message_ids`；剩余 <2 条则事件解散（成员回到未归组） |
| `/api/v1/events/{eventId}/process` | POST | 已登录 | **联动处理**：成员中 `stored`/`displayed` 走既有合法流转到 `processed`，其余**跳过** |
| `/api/v1/events/undo` | POST | 已登录 | 撤销上一步结构操作（`scan`/`merge`/`split`，LIFO）：恢复操作前分组快照 |

- 新 schema（10）：`EventMember`、`EventGroup`、`EventList`、`EventScanRequest`、`EventScanResult`、
  `EventMergeRequest`、`EventSplitRequest`、`EventSplitResult`、`EventProcessResult`、`EventUndoResult`。
  路径 **44 → 50**、schema **83 → 93**；新 tag `Events`。
- 运行时新增侧表（SQLite/MySQL 双 DDL）：
  - `event_groups`（id、title、source=`auto`/`manual`、created_at、created_by）；
  - `event_members`（id、event_id、message_id **UNIQUE**、added_at、added_by、link_source）；
  - `event_ops`（id、op=`scan`/`merge`/`split`、before_json、after_json、created_at、actor、undone）。
  `demo.reset()` 清空三表。
- **不改** `messages` 表结构、`UnifiedMessage` 契约、状态机合法边、WS、outbox、既有路由。
- 不新增审计动作；结构操作历史在 `event_ops`（含 before/after 快照，可撤销）。联动处理走既有 `repo.process`
  并产生 `message_status_history`（`message.process` 语义），本模块不写 audit_log。

## 3. 识别口径（`src/runtime/events.py`）

- **归一化** `normalize_content(text)`：去 `【演示】` → 小写 → 只保留字母/数字/汉字（去空白与标点符号）。
- **相似度** `similarity(a, b)`：归一化后相等或互相包含 → 1.0；否则 `difflib.SequenceMatcher.ratio()`。
- **时间窗**：`|occurred_at 差| ≤ window_hours`（默认 24；1..168，`window_hours` 请求可调；按 `occurred_at` 自身时区解析为 UTC 时刻比较）。
- **阈值**：相似度 ≥ **0.8**（常量）。
- **跨平台**：只对**不同平台**的消息对做自动聚合（同平台相似消息留给手动合并）；只扫描**未归组**消息；
  union-find 连通的簇 ≥2 条且 ≥2 个平台 → 新建 `auto` 统一事件；标题 = 簇内最早消息正文前 40 字。
- `find_clusters(messages, window_hours, threshold)` 纯函数可单测（时间窗边界、跨平台约束、超窗不并）。
- 重复 `scan` 幂等：已归组消息不再参与；未归组但无可配对 → 不新建事件（不写 op）。

## 4. 合并 / 拆分 / 撤销 / 联动处理

- **手动合并** `merge(message_ids, title=None)`：`message_ids` 去重后 ≥2 个正整数；每条必须存在且**未归组**
  （已在某统一事件 → `EventError` 422，提示「请先拆分或撤销」）；`title` 可空（默认首条正文前 40 字，≤60 字）；
  建 `manual` 事件 + 成员；记录 `merge` op（before=[]、after=[快照]）。
- **拆分** `split(event_id, message_ids)`：事件存在、`message_ids` 非空且都属于该事件（否则 422 / 404）；
  移出后剩余成员 **<2 条 → 事件解散**（剩余成员也回到未归组）；记录 `split` op（before=[完整快照]、after=[剩余快照或空]）。
- **撤销** `undo()`：取最近一次 `undone=0` 的 op（`event_ops`，LIFO）；删除受影响事件与成员、按 `before_json` 重新插入
  （保留原 `event_id`/source/created_at 与成员来源）；标记 `undone=1`；无 op → `{undone:false, op:null, event_ids:[], events:[]}`。
  撤销仅回退**结构操作**（scan/merge/split），不回退联动处理已造成的消息状态流转（状态机无反向边；如实声明）。
- **联动处理** `process(event_id)`：对每个成员：
  - 当前状态 ∈ `{stored, displayed}` → 调用既有 `repo.process(message_id, version)`（`stored→displayed→processed` 或
    `displayed→processed`）→ 列入 `processed`；
  - 其他状态（replying/replied/confirmed/send_failed/dead/…）→ 列入 `skipped[{message_id,status}]` 且**不改**；
  - 并发导致异常 → 也归入 `skipped` 并回读真实状态，不伪造成功。
  - 返回 `{event_id, processed, skipped, event}`；**不自动回复、不自动确认、不写 outbox、不发平台请求**。
  - 「处理一次」= 一次 `process` 调用联动全部可处理成员；二次调用全部跳过（幂等）。

## 5. 前端（`EventCenter.vue` + `App.vue` + `client.js`）

- 新增第 12 个主视图「统一事件」（`EVENT_VIEW`，rail「自动化」组：规则自动化 → 问消息 → 统一事件 →（演示）可靠性演练）；
  `views` computed = `[...BASE_VIEWS, RULE_VIEW, ASK_VIEW, EVENT_VIEW]`（演示再 push SANDBOX）；**Alt+1..8 不变**。
- `EventCenter.vue`：
  - 顶部说明（归一化+时间窗、合/拆/撤销、只做合法联动、不自动回复/确认）；
  - 自动识别区：时间窗（小时）输入 + 「扫描近似重复」+ 「撤销上一步」；
  - 未归组消息（勾选 ≥2 条 + 可选标题）→ 「合并所选」/「清空选择」；
  - 统一事件列表：`#id 标题`、来源标签（自动聚合/手动合并）、平台标签、成员数、`联动处理`；成员行：`#message_id`
    （点击 `emit("select")` 回消息值班台）、平台、状态、发送人、时间、摘要、`拆分移出`；
  - 联动处理结果区：已处理/跳过（含跳过原因状态）；无事件/无未归组空态提示。
- `client.js`：`events` / `eventScan` / `eventMerge` / `eventUndo` / `eventSplit` / `eventProcess` 6 路由；`{eventId}` 展开；
  方法 `listEvents` / `scanEvents` / `mergeEvents` / `splitEvent` / `processEvent` / `undoEvent`。
- `styles.css`：`.event-*`（复用令牌；≤620px 收窄）。未新增依赖。

## 6. 红线与诚实边界

- **不自动回复、不自动确认**：`events.py` 无 `accept_reply`/`confirm_ack`/outbox/messages 写入/audit 写入；联动处理只调用
  既有 `repo.process` 且仅对 `stored`/`displayed` 合法推进；其他状态跳过并如实返回（不强制、不伪造）。
- **保留来源**：成员表逐条保存 `message_id` + `platform`；事件 `platforms` 去重列表；成员可回链原文。
- **只改 event 三侧表**：scan/merge/split/undo 不改消息状态/version（单测 + 实机快照）；只读列表不改数据。
- **撤销范围**：只回退最近一次结构操作（LIFO）；撤销后更早的 op 仍在栈中可继续撤销；**不回退**联动处理造成的状态变化
  （状态机无反向边，如需回退须走状态回流的既有能力）；`event_ops` 不设过期/清理（demo.reset 清空）。
- **相似度是启发式**：归一化（去标点/空白/【演示】/大小写）+ SequenceMatcher ≥0.8 + 互相包含；不是语义理解；
  同平台重复不自动合并；已被手动拆分/撤销的成员可再次被扫描聚合（若仍满足条件）；`window_hours` 以 UTC 时刻差计算。
- 标题取首条正文前 40 字；未做标题编辑/事件删除接口（可拆分解散）；成员上限未限制（引用展示全部成员；消息列表
  `listMessages` 取第一页 50 条，超过 50 条未归组消息不在 UI 未归组区展示，但 `scan` 仍覆盖全部消息）。
- 未接真实平台；PROD-25 为最后一项，完成后 57/57。
