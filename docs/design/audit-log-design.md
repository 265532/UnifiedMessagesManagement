# PROD-10 设计：操作审计日志（追加式 audit_log）

- 任务：`.harness/feature_list.json` → PROD-10（G8 / phase 8 / Must，依赖 PROD-09）
- 契约依据：ADR-0007 已批准「审计查询路由（仅 admin）」
- 实施日期：2026-12-19
- 关联：`src/runtime/audit.py`、`src/runtime/app.py`、`contracts/openapi.json`、
  `tests/test_prod10_audit.py`

## 1. 目标与边界

给登录/登出、消息处理/回复/重试/确认、模型切换、用户变更留下可追溯的操作记录，
并提供仅 admin 可读的查询 API。**审计只记五要素**：时间、操作者（登录用户名）、动作、
对象 id、结果——不记录消息正文、回复文本、口令/摘要、Cookie、平台用户标识或 IP。

边界（如实登记）：追加式是应用层语义——`AuditLog` 只有 `record`（INSERT）与
`list_entries`（SELECT），不提供改/删接口，测试锁定源码中没有对 `audit_log` 的
UPDATE/DELETE；数据库层**未加**触发器，拥有 DB 直连权限的人仍可改表（防篡改需数据库
账号权限，未冒充已实现）。审计写库失败不吞错（与业务请求同库同连接，失败会以 500 暴露，
不假装已记录）。审计不记录只读查询（查看审计本身不再写审计）。

## 2. 数据模型（audit_log）

与运行时同库同连接（SQLite 离线/演示，MySQL 正式运行），DDL 幂等；MySQL 表 InnoDB /
utf8mb4，含 `action` 与 `occurred_at` 索引。

| 列 | 类型（SQLite / MySQL） | 说明 |
|---|---|---|
| id | INTEGER PK AI / BIGINT UNSIGNED AI PK | 自增主键，倒序即最新在前 |
| occurred_at | TEXT / VARCHAR(40) | ISO-8601 UTC 文本（与运行时其他时间列一致） |
| actor | TEXT / VARCHAR(64) | 操作者登录用户名；失败登录为尝试的用户名或 `anonymous` |
| action | TEXT / VARCHAR(48) | 已登记动作（见 §3），格式 `[a-z][a-z0-9_.]{1,47}` |
| object_id | TEXT NULL / VARCHAR(64) NULL | 内部数字 id（消息/用户）或模型 id；无正文/个人信息 |
| result | TEXT / VARCHAR(24) | ok / failed / accepted / conflict / duplicate / confirmed / rejected / created / updated |

`record(actor, action, object_id=None, result="ok")` 对超长字段按列宽截断；非法动作抛
`AuditError`。`list_entries(action, date_from, date_to, limit, offset)`：动作精确匹配、
`SUBSTR(occurred_at,1,10)` 日期闭区间（与消息列表同口径）、`id DESC`、`limit` 1–200、
返回 `{"items": [...], "total": n}`（total 为过滤后总数）。

## 3. 记录点（action）

| action | 触发 | object_id | result 取值 |
|---|---|---|---|
| `auth.login` | 登录成功 / 失败 | user_id / null | `ok` / `failed` |
| `auth.logout` | 登出 | user_id | `ok` |
| `message.process` | 处理消息 | message_id | `ok` / `conflict` |
| `message.reply` | 回复受理 | message_id | `accepted` / `conflict` / `duplicate` |
| `message.retry` | 重试受理 | message_id | `accepted` / `conflict` |
| `message.confirm` | 回执确认 | message_id | `confirmed` / `duplicate` / `conflict` / `rejected` |
| `ai.active` | 切换激活模型（admin） | 模型 id | `ok` |
| `user.create` | 新增用户（admin） | 新 user_id | `created` |
| `user.update` | 启停/改密/改角色/改显示名（admin） | user_id | `updated` |

未登记动作不落库、也不会被接受为查询过滤值（422）。校验失败（422）、未找到（404）、
越权 403 等未进入业务动作的请求不写审计（登录失败的 401 除外，用于留痕失败登录）；
如后续需要「越权尝试审计」可另立任务，不在本任务范围。

## 4. 查询 API（契约增量，ADR-0007）

`GET /api/v1/audit`（仅 admin；agent 403 forbidden，未登录 401）：

| 参数 | 说明 |
|---|---|
| `action` | 审计动作精确匹配；未知动作 → 422 |
| `date_from` / `date_to` | `occurred_at` 日期闭区间 `YYYY-MM-DD`；非法日期/逆序 → 422 |
| `limit` | 1–200，默认 50；越界夹紧 |
| `offset` | ≥0，默认 0；负值归零 |

响应 `AuditLogPage`：`{"items": [AuditLogEntry…], "total": n}`，最新在前。
`AuditLogEntry` 仅含 `id / occurred_at / actor / action / object_id / result`。

## 5. 验证映射（tests/test_prod10_audit.py，22 项）

- `AuditLogUnitTests`：五要素落库与返回、非法动作/匿名 actor、字段截断、倒序+total+offset
  分页、动作精确过滤、日期闭区间+组合过滤、limit 夹紧、无 update/delete 接口与源码锁定、
  只含五要素无正文/口令。
- `AuditHttpTests`：登录成功/失败、登出、处理/回复/重试/确认、模型切换、用户新增/更新
  各自入审计；admin-only（401/403）；动作/日期过滤与 401/422；分页/字段形状；
  审计响应不含回复正文、消息正文、口令；agent 登录 actor；失败回复 conflict/duplicate 结果。
- `AuditContractAndWiringTests`：OpenAPI `/api/v1/audit`、`AuditLogEntry/AuditLogPage`、
  `Audit` tag、403；`app.py` 接线 `AuditLog(` 与各 action 常量。
- `MySQLAuditParityTests`：`UM_TEST_MYSQL_URL` 存在时真实 MySQL 写入/过滤/分页对照（默认跳过）。

口径：以上为离线单测 + 内存库 + `TestClient`；不等于线上不可篡改或已完成外部审计合规，
未连接真实平台、未发送任何真实消息。
