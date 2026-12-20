# ADR-0011：PROD-23 规则自动化中心（无代码规则）契约增量与验证规则冻结

- 状态：**已批准（据 Owner 本会话指示记录，AI 未代拟批准）**
- 日期：2026-12-20
- 决策人：廖俊健（项目 Owner）
- 关联：ADR-0007（G8 立项；PROD-20~25 契约增量另走 ADR）、ADR-0010（PROD-22）、PROD-23、
  PROD-13（待办）、PROD-18（站内通知）、PROD-10（审计）

## 背景

PROD-22 已于 2026-12-20 通过并收口（54/57）。上一轮交接写明「**唯一推荐下一动作**：PROD-23 规则自动化中心
（无代码规则）（提案 I-04；条件→动作仅内部动作；需新增契约与 ADR-0011 → 先冻结规则再实施）」。Owner 随后指示
「继续下一步」。

## Owner 指示（批准依据，逐字记录）

> 「继续下一步」

（前置上下文：上一轮交接「**推荐下一动作：PROD-23**（提案 I-04：条件→动作仅内部动作——打标/待办/通知/星标；
规则预览、启停、命中计数、审计；需新增契约与 ADR-0011，先冻结规则再实施）」。）

## 决策 1：契约增量（仅 PROD-23）

| 路径 | 方法 | 鉴权 | 说明 |
|---|---|---|---|
| `/api/v1/rules` | GET | 已登录 | 规则列表（含 `hit_count`） |
| `/api/v1/rules` | POST | admin | 新建规则（名称 + 条件 + 动作 + enabled） |
| `/api/v1/rules/{ruleId}` | PATCH | admin | 更新规则（改名/改条件/改动作/**启停** `enabled`） |
| `/api/v1/rules/{ruleId}/preview` | POST | 已登录 | **预览**：按当前消息实算匹配，只读不写 |
| `/api/v1/rules/{ruleId}/run` | POST | admin | 执行规则：对匹配消息应用内部动作、写命中/标记/审计 |
| `/api/v1/rules/marks` | GET | 已登录 | 当前内部标记（打标/星标/待办/通知）与 message_id 回链 |

- 新 schema（11 个）：`RuleConditions`、`RuleActions`、`Rule`、`RuleCreateRequest`、`RuleUpdateRequest`、
  `RuleList`、`RuleMatch`、`RulePreview`、`RuleRunResult`、`RuleMark`、`RuleMarkList`。
  路径 **38 → 43**、schema **66 → 77**。
- 审计：新增 `rule.create` / `rule.update` / `rule.run` 三个动作（`audit.py` ACTIONS + `AuditLogEntry.action` 枚举）；
  只记 actor/action/object_id/result（规则 id、命中数），不写消息正文或个人信息。
- 运行时新增侧表（SQLite / MySQL 双 DDL）：`rules`（规则定义）、`rule_hits`（命中，`UNIQUE(rule_id, message_id)`，
  命中计数由该表实算）、`rule_marks`（内部标记：tag / starred / todo / notify）。
  **不改 `UnifiedMessage` / 状态机 / WS / outbox / ai_calls / 既有路由与表**。
- 条件（全部可选，至少 1 项）：`platform`（dingtalk/feishu）、`keyword`（正文包含，忽略大小写）、
  `sender`（发送人包含）、`message_type`、`time_from`/`time_to`（`HH:MM`，按消息 `occurred_at` 自身时区的本地时刻；
  支持跨零点时段）。
- 动作（至少 1 项）：`tag`（打标文本 ≤20）、`todo`（生成内部待办条目）、`notify`（内部通知条目）、`star`（星标）。
- **红线**：只做内部动作——只写 `rule_hits` / `rule_marks` / 审计；**不**调用回复/确认/状态推进，不改消息
  `status` / `version`，不写 `outbox_events`，不向任何平台发请求，不自动回复、不自动确认。
- 预览只读；`run` 幂等（相同 rule_id+message_id 不重复计数，重复运行只刷新标记与 `new_hits=0`）。
- 规则由显式「预览 / 执行」触发（本轮不把规则评估接入入站同步路径，不改 ingress/serve 收件流程）。

## 决策 2：PROD-23 验证规则冻结（`ready: false → true`）

- `verification.files`：
  - `src/runtime/rules.py`，必需内容 `["rule", "hit_count"]`；
  - `web/src/components/RuleCenter.vue`，必需内容 `["规则自动化"]`。
- `verification.commands`：`["python -m unittest tests.test_prod23_rules -v"]`。
- 阈值由专用单测 `tests/test_prod23_rules.py`（≥12 项）承载：条件五种/动作四种、预览只读、启停、命中计数、
  审计动作、不改消息状态/version/outbox、不自动回复/确认、HTTP 流程与鉴权、契约与前端接线。

## 不变项

- 不修改任何既有任务（PROD-01~22）的描述、阈值或已归档证据（如字节变化则按级联重绑/重验）。
- 真实平台发送、真实凭据、push/发布仍须 Owner 明确授权（本 ADR 不授权）。
- 本轮仅 PROD-23；PROD-24~25 仍 `ready=false`，不因本 ADR 自动解锁。

## 审批留痕

```yaml
status: approved
approved_by: 廖俊健
recorded_at: 2026-12-20T20:25:00+08:00
decision_ref: 2026-12-20 Owner 对话指示「继续下一步」（接续上一轮交接「推荐下一动作：PROD-23 … 需新增契约与 ADR-0011，先冻结规则再实施」）
scope: PROD-23 契约增量（5 路径 / 11 schema / rules·rule_hits·rule_marks 侧表 / 3 个审计动作）与验证规则冻结（ready=true）
pending: PROD-24~25 的契约增量与验证规则另行决定；真实平台发送/凭据/push 另行批准
```
