# ADR-0013：PROD-25 跨平台同事件合并 契约增量与验证规则冻结

- 状态：**已批准（据 Owner 本会话指示记录，AI 未代拟批准）**
- 日期：2026-12-20
- 决策人：廖俊健（项目 Owner）
- 关联：ADR-0007（G8 立项；PROD-20~25 契约增量另走 ADR）、ADR-0012（PROD-24）、PROD-25、PROD-08、状态机

## 背景

PROD-24 已于 2026-12-20 通过并收口（56/57）。上一轮交接写明「只剩最后 1 项 Could：**PROD-25 跨平台同事件合并**
（依赖 PROD-08；内容归一化 + 时间窗识别近似重复 → 聚合「统一事件」保留来源；处理一次联动关联消息；支持手动合并/拆分与撤销；
涉及契约/schema 增量，需 ADR-0013 先冻结规则）」。Owner 随后指示「继续」。

## Owner 指示（批准依据，逐字记录）

> 「继续」

（前置上下文：上一轮交接「只剩最后 1 项 Could：PROD-25 跨平台同事件合并 … 需 ADR-0013 先冻结规则」。）

## 决策 1：契约增量（仅 PROD-25；不新增/不改冻结的 `UnifiedMessage` 契约）

| 路径 | 方法 | 鉴权 | 说明 |
|---|---|---|---|
| `/api/v1/events` | GET | 已登录 | 统一事件列表（成员按 `message_id` 回链、平台/状态/摘要） |
| `/api/v1/events/scan` | POST | 已登录 | 自动扫描：内容归一化 + 时间窗 + 相似度，识别**跨平台近似重复**并聚合为统一事件 |
| `/api/v1/events/merge` | POST | 已登录 | 手动合并：把 ≥2 条未归组消息合并为一个统一事件（可给 title） |
| `/api/v1/events/{eventId}/split` | POST | 已登录 | 拆分：把指定 `message_ids` 移出统一事件（剩余 <2 条则事件解散，成员回到未归组） |
| `/api/v1/events/{eventId}/process` | POST | 已登录 | **联动处理**：对成员中 `stored`/`displayed` 的消息执行既有合法流转到 `processed`；其余跳过 |
| `/api/v1/events/undo` | POST | 已登录 | 撤销上一步结构操作（合并/拆分/扫描，LIFO）：恢复操作前的事件分组快照 |

- 新 schema（10 个）：`EventMember`、`EventGroup`、`EventList`、`EventScanRequest`、`EventScanResult`、
  `EventMergeRequest`、`EventSplitRequest`、`EventSplitResult`、`EventProcessResult`、`EventUndoResult`。
  路径 **44 → 50**、schema **83 → 93**。
- 运行时新增侧表（SQLite/MySQL 双 DDL）：
  - `event_groups`（id、title、source=`auto`/`manual`、created_at、created_by）；
  - `event_members`（id、event_id、message_id **UNIQUE**、added_at、added_by、link_source）；
  - `event_ops`（id、op=`scan`/`merge`/`split`、before_json、after_json、created_at、actor、undone）。
  `demo.reset()` 清空三表。
- **不改** `messages` 表结构 / `UnifiedMessage` 契约 / 状态机合法边 / WS / outbox / 既有路由；
  「联动处理」只调用既有 `repo.process(message_id, version)`（`stored→displayed→processed` / `displayed→processed`），
  不新增状态、不跨状态跳跃、**不自动回复/不自动确认**；不可处理状态（replying/replied/confirmed/send_failed/dead/…）**跳过**并如实返回。
- 不新增审计动作：结构操作历史记录在 `event_ops`（含 before/after 快照，支持撤销）；联动处理沿用既有 `message.process` 语义
  （由 repo.process 产生状态历史；本模块不写 audit_log）。
- 自动识别口径（`src/runtime/events.py`）：
  - 归一化：去 `【演示】` 前缀 → 小写 → 只保留字母/数字/汉字（去空白与标点符号）；
  - 相似度：归一化后相等或互相包含 → 1.0；否则 `difflib.SequenceMatcher.ratio()`；
  - 时间窗：`|occurred_at 差| ≤ window_hours`（默认 24，1..168，请求可调）；
  - 阈值：相似度 ≥ 0.8（常量，不接受手填）；
  - 只对**不同平台**的消息对做自动聚合；已被归组的消息不再参与自动扫描；簇 ≥2 条且 ≥2 个平台 → 新建 `auto` 统一事件。
  - 标题：默认取簇内最早消息正文前 40 字。
- 手动合并只接受**未归组**消息（若消息已在某统一事件 → 422，提示先拆分/撤销）；拆分后剩余 <2 条 → 事件解散（成员全部回到未归组）。
- 「处理一次联动关联消息状态」= `POST /api/v1/events/{eventId}/process`：对全部成员逐一按当前状态判定——可处理则
  `repo.process` 推进到 `processed` 并返回 `processed` 列表；否则进 `skipped[{message_id,status}]` 且**不改**。
- 只读查询（`GET /events`）不改数据；scan/merge/split/undo 只动 event_* 三表；process 只推进合法状态。

## 决策 2：PROD-25 验证规则冻结（`ready: false → true`）

- `verification.files`：
  - `src/runtime/events.py`，必需内容 `["event", "message_id"]`；
  - `web/src/components/EventCenter.vue`，必需内容 `["统一事件"]`。
- `verification.commands`：`["python -m unittest tests.test_prod25_events -v"]`。
- 阈值由专用单测 `tests/test_prod25_events.py`（≥12 项）承载：归一化/相似度/时间窗识别、自动扫描与幂等、手动合并、
  拆分/解散、联动处理（合法流转/跳过/不自动回复确认）、撤销（合并/拆分/扫描）、HTTP 流程与鉴权、契约与前端接线。

## 不变项

- 不修改任何既有任务（PROD-01~24）的描述、阈值或已归档证据（如字节变化则按级联重绑/重验）。
- 真实平台发送、真实凭据、push/发布仍须 Owner 明确授权（本 ADR 不授权）。

## 审批留痕

```yaml
status: approved
approved_by: 廖俊健
recorded_at: 2026-12-20T22:36:00+08:00
decision_ref: 2026-12-20 Owner 对话指示「继续」（接续上一轮交接「只剩最后 1 项 Could：PROD-25 … 需 ADR-0013 先冻结规则」）
scope: PROD-25 契约增量（6 路径 / 10 schema / event_groups·event_members·event_ops 侧表）与验证规则冻结（ready=true）
pending: 真实平台发送/凭据/push 另行批准；PROD-01~24 保持不变
```
