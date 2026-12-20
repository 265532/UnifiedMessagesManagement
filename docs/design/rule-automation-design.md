# PROD-23 设计：规则自动化中心（无代码规则）

- 任务：`.harness/feature_list.json` → PROD-23（G8 / phase 8 / **Could**，Dev-Core，human_required=false，
  依赖 PROD-13、PROD-18）
- 契约依据：**ADR-0011**（`docs/design/adr/0011-rule-automation.md`，Owner 2026-12-20 指示「继续下一步」）
- 提案来源：`docs/design/feature-completeness-and-innovation-proposal.md` I-04「规则自动化中心（无代码规则）」
- 实施日期：2026-12-20
- 关联：`src/runtime/rules.py`、`src/runtime/app.py`、`src/runtime/audit.py`、`src/runtime/demo.py`、
  `contracts/openapi.json`、`web/src/components/RuleCenter.vue`、`web/src/api/client.js`、`web/src/App.vue`、
  `web/src/styles.css`、`tests/test_prod23_rules.py`

## 1. 目标与 DoD

1. **条件**（平台 / 关键词 / 发送人 / 类型 / 时段）→ **动作**（打标 / 待办 / 通知 / 星标），**只做内部动作**；
2. **规则预览、启停、命中计数、审计**；**不自动回复、不自动确认**。

## 2. 契约增量（ADR-0011，仅 PROD-23）

| 路径 | 方法 | 鉴权 | 说明 |
|---|---|---|---|
| `/api/v1/rules` | GET | 已登录 | 规则列表（含 `hit_count`，由 `rule_hits` 实算） |
| `/api/v1/rules` | POST | admin | 新建规则（`name` + `conditions` + `actions` + `enabled?`）→ 写 `rule.create` 审计 |
| `/api/v1/rules/{ruleId}` | PATCH | admin | 局部更新（改名/条件/动作/**启停** `enabled`）→ 写 `rule.update` 审计 |
| `/api/v1/rules/{ruleId}/preview` | POST | 已登录 | **预览**：按当前消息实算匹配（最多回 50 条摘要），只读不写 |
| `/api/v1/rules/{ruleId}/run` | POST | admin | **执行**：对匹配消息写命中/内部标记 + `rule.run` 审计；幂等 |
| `/api/v1/rules/marks` | GET | 已登录 | 内部标记列表（tag / starred / todo / notify + `message_id` 回链） |

- 新 schema（11）：`RuleConditions`、`RuleActions`、`Rule`、`RuleCreateRequest`、`RuleUpdateRequest`、`RuleList`、
  `RuleMatch`、`RulePreview`、`RuleRunResult`、`RuleMark`、`RuleMarkList`。路径 **38 → 43**、schema **66 → 77**。
- 审计新增动作：`rule.create` / `rule.update` / `rule.run`（`audit.py` ACTIONS + `AuditLogEntry.action` 枚举）；
  `object_id` 为规则 id，`result` 记录 matched/new/hits 等计数，不写消息正文或个人信息。
- 新侧表（SQLite/MySQL 双 DDL）：
  - `rules`（规则定义：name/enabled/conditions_json/actions_json/created_at/updated_at/created_by/updated_by）；
  - `rule_hits`（命中：rule_id、message_id、actions_json、created_at，`UNIQUE(rule_id, message_id)`）；
  - `rule_marks`（内部标记：rule_id、message_id、tag、starred、todo、notify、created_at，`UNIQUE(rule_id, message_id)`）。
  `demo.reset()` 清空三表（与演示库消息关联）。
- **未改** `UnifiedMessage` / 状态机 / WS / outbox / `ai_calls` / 既有路由与表。

## 3. 条件与动作语义（`src/runtime/rules.py`）

**条件**（`RuleConditions`，全部可选、`minProperties: 1`；给出的条件全部满足才命中）：

- `platform`：`dingtalk` / `feishu` 精确匹配；
- `keyword`：消息正文包含（忽略大小写，≤80 字）；
- `sender`：发送人显示名包含（≤80 字）；
- `message_type`：与消息类型精确匹配；
- `time_from` / `time_to`：`HH:MM`，按消息 `occurred_at` **自身时区**的本地时刻比较（闭区间；只给一端即单边；
  `from > to` 视为跨零点时段，如 22:00–06:00）。无 `occurred_at`/解析失败的带时段条件不命中。

**动作**（`RuleActions`，`minProperties: 1`）：

- `tag`：打标文本（≤20 字）→ `rule_marks.tag`；
- `todo`：生成内部待办条目 → `rule_marks.todo`；
- `notify`：内部通知条目 → `rule_marks.notify`；
- `star`：加星标 → `rule_marks.starred`。

**只做内部动作**：`RuleStore` 只写 `rules` / `rule_hits` / `rule_marks`（审计由路由层写 `audit_log`）；
**不**调用 `accept_reply` / `confirm_ack` / `update_status`，不改消息 `status` / `version`，不写 `outbox_events`，
不向平台发请求，不自动回复、不自动确认（单测以消息状态/version/历史/outbox 快照前后对比证明）。

## 4. 预览 / 执行 / 启停 / 命中计数 / 审计

- **预览** `preview(rule_id)`：`message_matches` 对当前 `messages` 全量实算 → `matched_count` + `matches`（最多 50 条：
  message_id/platform/sender_name/message_type/occurred_at/content_excerpt）；**不写** hits/marks/审计。
- **执行** `run(rule_id, actor)`：对所有匹配消息：不存在 `rule_hits` 则插入（`new_hits++`）；不存在 `rule_marks` 则插入，
  已存在则刷新 tag/star/todo/notify；不删除过期标记。返回 `{rule_id, rule_name, matched, new_hits, hit_count, applied}`。
  **幂等**：同 rule+message 的命中不重复计数；重复运行 `new_hits=0`，`hit_count` 不变。
- **启停**：`PATCH` `enabled=false/true` 只改规则本身的开关（`updated_by/updated_at` 同步）；`preview` 仍可看（返回
  `enabled` 供 UI 标注）。**注意**：`run` 不因 `enabled=false` 而拒绝——启停是展示/调度状态，由调用方决定是否执行；
  本轮不接入入站自动触发，故 `enabled` 只表示「规则是否处于启用状态」，不改变显式 `run` 的可用性（UI 上仍可点执行）。
- **命中计数**：`hit_count = COUNT(rule_hits WHERE rule_id=?)` 实算，不存冗余计数列。
- **审计**：路由层 `audit.record`：create → `rule.create`（object_id=规则 id，result=`ok`）；update → `rule.update`
  （result=`enabled=true|false`）；run → `rule.run`（result=`matched=…;new=…;hits=…`）。可经既有 `GET /api/v1/audit?action=…` 查询。
- 规则由**显式**「预览 / 执行」触发（管理员在规则中心点击或调用 API）；本轮**不**把规则评估接入入站同步路径
  （不改 ingress/serve 收件流程，避免阻塞主链路与扩大契约面）。

## 5. 前端（`RuleCenter.vue` + `App.vue` + `client.js`）

- 新增第 10 个主视图「规则自动化」（`RULE_VIEW`，rail「自动化」组，始终可见；演示模式该组还有「可靠性演练」）。
  `views` computed = `[...BASE_VIEWS, RULE_VIEW]`（演示模式再 `push(SANDBOX_VIEW)`）；**`Alt+1..8` 与 `BASE_VIEWS` 顺序不变**。
- `RuleCenter.vue`：
  - 新建规则表单：名称；条件（平台 / 关键词 / 发送人 / 消息类型 / 时段起→止）；动作（打标文本 + 生成待办 / 内部通知 /
    加星标勾选）；「创建规则」；
  - 规则列表：`#id 名称`、已启用/已停用、命中 `N` 条、条件/动作摘要、创建/更新信息；
    按钮：**停用/启用**（PATCH enabled）、**预览**（只读，展示匹配数与 #id 摘要，含「只读，未写入任何数据」提示）、
    **执行规则**（展示 matched/new_hits/hit_count/applied）；
  - 内部标记列表：`#message_id`（点击回链 → 消息值班台并选中）、规则名、打标 / ★ 星标 / 待办 / 内部通知；
  - 最近规则审计：admin 可读（`listAudit` 三种 action 合并按时间倒序取 10 条）；agent 403 时自动隐藏（不报错）；
  - 页面明示「只做内部动作：不自动回复、不自动确认，不改消息状态/版本、不写 outbox、不发平台请求」。
- `client.js`：`rules` / `rule` / `rulePreview` / `ruleRun` / `ruleMarks` / `audit` 路由常量；`expand` 支持 `{ruleId}`；
  方法 `listRules` / `createRule` / `updateRule` / `previewRule` / `runRule` / `listRuleMarks` / `listAudit`。
- `styles.css`：`.rule-*`（复用既有令牌/卡片/按钮/标签，≤620px 收窄）。未新增依赖。

## 6. 红线与诚实边界

- **不自动回复、不自动确认**：`rules.py` 源码不含 `accept_reply`/`confirm_ack`/`update_status(`/outbox/messages 写入；
  单测/HTTP 用消息 status/version、状态历史条数、outbox 条数快照对比。
- **「待办/通知」是内部标记**：`rule_marks.todo` / `rule_marks.notify` 是规则中心与后续调度可见的内部条目，
  **不**创建/改写既有待办状态（`todo_ext`/PROD-13）与既有站内通知中心（PROD-18 WS 通知）；
  本轮不把规则通知推送到桌面通知或 WS 事件（不扩 WS 契约）。UI 在「内部标记」区完整呈现。
- **规则不改变消息状态机**：消息仍是 `stored` 等原状态；打标/星标不显示在消息卡片上（仅规则中心「内部标记」区可见，
  可按 #id 回链消息）；如需在消息卡显示需另行设计（未做）。
- **触发**：显式「预览 / 执行」；未做入站实时自动触发、未做定时任务；`enabled` 是状态标记（不阻止显式执行）。
- 关键词/发送人为包含匹配（大小写不敏感），时段按消息自身时区；不是正则/NLP。
- 未做规则删除（只可停用）；未做多规则优先级/冲突消解；`rule_marks` 只增改不自动清理（demo.reset 清空）。
- 实机/单测均为离线 Mock；未接真实平台、未使用真实凭据。PROD-24~25 仍未解锁。
