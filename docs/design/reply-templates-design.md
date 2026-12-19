# PROD-12 设计：自定义回复模板库

- 任务：`.harness/feature_list.json` → PROD-12（G8 / phase 8 / Must，依赖 PROD-07）
- 契约依据：ADR-0007「回复模板 CRUD 路由」
- 实施日期：2026-12-19
- 关联：`src/runtime/templates.py`、`src/runtime/app.py`、`src/runtime/audit.py`、
  `contracts/openapi.json`、`web/src/api/client.js`、`web/src/components/ConversationReply.vue`、
  `web/src/reply/templates.js`、`tests/test_prod12_templates.py`

## 1. 目标与边界

把前端硬编码的 3 条回复模板迁到运行时 `reply_templates` 表：新增/编辑/停用/排序走 CRUD
API，回复框改为从服务端拉取启用模板下拉选用，并支持 `{sender}` / `{message_id}` 占位符。
**前端 `ConversationReply.vue` 的 `TEMPLATES` / `TEMPLATE_LABELS` 硬编码同时删除**，默认 3 条
改为建表时种入（内容沿用旧文案，前两条顺带演示占位符）。

边界：模板**管理界面**归 PROD-11 设置中心（本任务提供 CRUD API + 回复框下拉）；无硬删
（停用 = 软删，保留行）；模板管理写操作计入 PROD-10 审计（新增 `template.create` /
`template.update` / `template.reorder` 三个动作）；不改消息/状态机/WS 契约。

## 2. 数据模型（reply_templates）

与运行时同库同连接（SQLite/MySQL 双后端 DDL 幂等）；MySQL 表 InnoDB / utf8mb4，
`(position, id)` 索引。

| 列 | 类型（SQLite / MySQL） | 说明 |
|---|---|---|
| id | INTEGER PK AI / BIGINT UNSIGNED AI PK | 模板 id |
| title | TEXT / VARCHAR(64) | 下拉短标签，1~24 字符（去首尾空白） |
| body | TEXT / VARCHAR(1000) | 模板正文，1~500 字符；可含占位符 |
| position | INTEGER / INT | 排序，越小越靠前（≥0） |
| active | INTEGER / TINYINT(1) | 1 启用 / 0 停用（软删，不再出现在回复框下拉） |
| created_at / updated_at | TEXT / VARCHAR(40) | ISO-8601 UTC 文本 |

建表时若表为空 → 种入 3 条默认模板：
`已收到`「已收到，{sender}，正在核实处理中，稍后回复您。」、
`处理中`「已定位问题（#{message_id}），正在处理，预计 10 分钟内反馈。」、
`已完成`「已处理完成，请确认，谢谢。」（position 0/1/2）。已有行时不再种入。

## 3. 占位符

- `{sender}` → 当前消息 `sender_name`（缺失 → 空串）
- `{message_id}` → 当前消息 `message_id`（兼容提案别名 `{messageId}`）
- 未知 `{...}` 原样保留；单次扫描替换（发送人名里含 `{message_id}` 字样不会被二次展开）。
- 服务端 `templates.render_template(body, sender, message_id)`；前端
  `web/src/reply/templates.js → renderTemplate(body, message)` 同口径。

## 4. API（契约增量，ADR-0007）

| 方法与路径 | 角色 | 说明 |
|---|---|---|
| `GET /api/v1/reply-templates` | 任意登录用户 | 全部模板（含停用，按 position,id 升序）；`{items,total}` |
| `POST /api/v1/reply-templates` | admin | 新增 `{title, body, position?, active?}` → 201；position 省略=末尾追加 |
| `PUT /api/v1/reply-templates/order` | admin | `{ids: [...]}` 必须恰好是全部模板 id 的排列 → 重写 position=0..n-1，返回完整列表 |
| `PATCH /api/v1/reply-templates/{templateId}` | admin | `{title?, body?, position?, active?}` 至少一项；停用/改序均走这里 → 200 |

校验：标题/正文长度、position 非负整数、active 布尔、未知字段 → 422；id 不存在 → 404；
agent 写操作 → 403 forbidden；未登录 → 401。未知字段与空 PATCH 一律 422（与用户管理同口径）。
写操作成功各写一条审计（actor=admin 用户名、object_id=模板 id、result=created/updated/ok）。

## 5. 前端接线

- `client.js`：新增 `listTemplates / createTemplate / updateTemplate / reorderTemplates` 与
  三条契约路由（`/api/v1/reply-templates`、`/reply-templates/{templateId}`、`/reply-templates/order`）；
  `expand()` 支持 `{templateId}` 占位替换（`{messageId}` 行为不变）。
- `ConversationReply.vue`：`onMounted` 拉 `listTemplates()`；`activeTemplates()` 过滤停用并按
  `position,id` 排序；回复框模板区改为 `<select>` 下拉（`套用模板…` + 各模板 title），
  选中后用 `renderTemplate(body, message)` 填充草稿并清空选择；无启用模板时显示「暂无可用模板」。
  状态机/确认回执/失败重试/乐观锁语义与既有 P1/P2 布局不动。
- `styles.css`：`.tpl-select` 复用 `--surface2/--line/--text2/--fs-caption` 令牌（暗/亮双主题自适应）。

## 6. 验证映射（tests/test_prod12_templates.py，28 项）

- `TemplateStoreUnitTests`：3 条种子/幂等、创建默认与显式 position、校验矩阵、编辑/停用/
  恢复、reorder 成功与非法排列、占位符渲染、无硬删（软删保留行）。
- `TemplateHttpTests`：登录用户可读（admin/agent 200，匿名 401）、admin 创建/编辑/停用/
  重排、agent 写操作全 403、校验 422/404、非对象体 422、模板变更入审计。
- `TemplateContractAndFrontendTests`：OpenAPI 三路径/五 schema/403、审计动作枚举、client
  方法/路由全在契约内、回复框改用 `listTemplates` + `renderTemplate` + `<select>` 且无旧硬编码、
  `node --test web/src/reply/templates.test.js`（8 项）通过。
- `MySQLTemplateParityTests`：`UM_TEST_MYSQL_URL` 存在时真实 MySQL 种子/CRUD/排序对照（默认跳过）。

口径：离线单测 + 内存库 + `TestClient`；未连接真实平台、未发送真实消息。
