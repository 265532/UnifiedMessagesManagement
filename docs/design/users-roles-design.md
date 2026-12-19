# PROD-09 设计：多用户与角色（admin / agent）

- 任务：`.harness/feature_list.json` → PROD-09（G8 / phase 8 / Must）
- 契约依据：ADR-0007 已批准的契约增量「用户管理路由（列表/新增/停用/改密）与角色语义；
  登录兼容 `UM_ADMIN_*` 引导账号」
- 实施日期：2026-12-19
- 关联：`src/runtime/users.py`、`src/runtime/auth.py`、`src/runtime/app.py`、
  `contracts/openapi.json`、`tests/test_prod09_users.py`

## 1. 目标与边界

把「单管理员、会话只有用户名」的认证形态扩为 **users 表 + admin / agent 两角色**：

- admin：日常消息处理 + 用户管理 + 系统配置写操作（当前为 AI 激活模型切换）。
- agent：日常消息处理（消息/待办/统计/AI 只读与摘要、处理、回复、重试、确认），
  **不能**管理用户、不能改系统配置；越权 API 返回 `403 {"code": "forbidden"}`。
- 引导账号：既有 `UM_ADMIN_*` 环境变量仍可登录；users 表无同名行时首次成功校验后
  落一条 admin 行。一旦落库，启停 / 角色 / 口令以库为准（改密或停用后旧环境变量口令
  不再生效）。
- 边界（如实登记）：会话仍是进程内存（Redis 会话不在本任务范围，重启即需重新登录）；
  不实现登录限速、CSRF、HTTPS（与 `auth.py` 既有声明一致）；用户管理前端页面归
  PROD-11 设置中心「账号」Tab；操作审计归 PROD-10；本次不改消息/WS 契约。

## 2. 数据模型（users）

与运行时消息同库同连接（SQLite 离线/演示，MySQL 正式运行），`CREATE TABLE IF NOT EXISTS`
可重复执行；MySQL 表引擎 InnoDB / utf8mb4，与既有运行时表一致。

| 列 | 类型（SQLite / MySQL） | 说明 |
|---|---|---|
| id | INTEGER PK / BIGINT UNSIGNED AI PK | 对外字段名 `user_id` |
| username | TEXT UNIQUE / VARCHAR(64) UNIQUE | 1~32，`[A-Za-z0-9][A-Za-z0-9_.-]*` |
| display_name | TEXT / VARCHAR(128) | 默认=username，1~64 |
| role | TEXT / VARCHAR(16) | 仅 `admin` / `agent`，默认 `agent` |
| password_hash | TEXT / CHAR(64) | **SHA-256 十六进制摘要**，与 `UM_ADMIN_PASSWORD_SHA256` 同口径 |
| active | INTEGER / TINYINT(1) | 0/1；停用后不能登录、既有会话被撤销 |
| created_at / updated_at | TEXT / VARCHAR(40) | ISO-8601 UTC 文本 |

任何响应（登录、`/auth/me`、用户列表/创建/更新）都**不回显** `password` / `password_hash`；
口令摘要只用于 `hmac.compare_digest` 恒定时间比较。

## 3. 角色与权限

| 能力 | admin | agent |
|---|---|---|
| 消息/待办/统计/健康检查/AI 读取与摘要 | ✅ | ✅ |
| process / reply / retry / confirm | ✅ | ✅ |
| `GET /api/v1/users`、`POST /api/v1/users`、`PATCH /api/v1/users/{user_id}` | ✅ | ❌ 403 |
| `PUT /api/v1/ai/active`（系统配置写） | ✅ | ❌ 403 |

实现：`auth.py` 的 `SessionStore.create` 把 `user_id` 与 `role` 写入会话；`app.py` 的
`require_admin` 检查会话角色，失败抛 `ForbiddenError` → 统一 403（`code=forbidden`）。
未登录仍由 `SessionAuthMiddleware` 返回 401，不暴露资源是否存在。

## 4. 用户管理 API（契约增量，ADR-0007）

| 方法与路径 | 说明 | 关键响应 |
|---|---|---|
| `GET /api/v1/users` | 用户列表（仅 admin） | `{"items": [UserPublic…], "total": n}` |
| `POST /api/v1/users` | 新增用户（仅 admin） | 201 `UserPublic`；重名 409；校验失败 422 |
| `PATCH /api/v1/users/{user_id}` | 改显示名 / 角色 / 启停(active) / 改密(password)（仅 admin） | 200 `UserPublic`；不存在 404；校验失败 422 |

`POST` 请求体：`{username, password, role?, display_name?}`（password 至少 8 位）。
`PATCH` 请求体至少一个字段：`{display_name?, role?, active?, password?}`；未知字段 422。
越权：非 admin 一律 403（先鉴权、后校验请求体）。

## 5. 会话撤销语义

`SessionStore.drop_user(user_id)` 撤销该用户全部会话（返回撤销数）。以下 PATCH 成功后调用：

- `active=false`（停用）→ 既有会话立即 401；重新启用后可再登录。
- `password` 变化 → 旧会话 401；旧口令（含环境变量引导口令）401，新口令可登录。
- `role` 变化 → 旧会话 401，重新登录按新角色生效（避免旧会话沿用旧权限）。
- 仅 `display_name` 变化 → 不撤销会话（会话里显示名可能滞后到下次登录，不影响权限）。

## 6. 登录与引导账号兼容

1. 请求体校验沿用 DEF-01 口径：非法 JSON / 非对象 → 422；用户名或口令为空 → 422。
2. 先走 `UserStore.authenticate(username, password)`：查 users 表；账号不存在、停用、
   口令不符统一返回 None（对外统一 401「用户名或密码错误」，不区分原因）。
3. 若 users 表**不存在同名行**且 `verify_admin_password(username, password)`（原有
   `UM_ADMIN_PASSWORD_SHA256` 优先、`UM_ADMIN_PASSWORD` 回落 / 缺省 `admin/admin123`）
   通过 → `provision_bootstrap_admin` 用本次口令的 SHA-256 摘要落一条 admin 行。
4. 同名行已存在时**绝不**用环境变量口令绕过库内状态；即环境变量只是「引导账号」，
   改密/停用后不再生效。
5. 会话写入 `user_id` / `username` / `display_name` / `role`；登录响应与 `/auth/me`
   的 `UserSession` 增加 `role`（openapi 已登记 `UserRole`）。

`UM_ADMIN_*` 缺省时维持既有 `admin / admin123` 演示默认行为（本次不收紧，如实保留）。

## 7. last-admin 保护

停用或降级一个 **active admin** 时，若不存在其他 active admin，返回 422
（`不能停用或降级最后一个可用管理员`）；已停用的 admin 不计入。这样不会把系统锁死到
无人可管理用户/配置的状态（也覆盖「admin 停用自己」的场景）。

## 8. 验证映射（tests/test_prod09_users.py，43 项）

- `UserStoreUnitTests`：摘要存储/不回显、创建与校验、认证、停用/启用、改密、角色、
  last-admin 保护、引导账号幂等；`SessionRoleUnitTests`：会话角色、`drop_user`。
- `UserHttpTests`：`UM_ADMIN_*` 引导登录与 `UM_ADMIN_PASSWORD_SHA256` 兼容、401/403
  越权矩阵、agent 日常操作不被误伤、停用/改密/改角色撤销会话、last-admin 422、
  引导口令轮换后环境变量失效、PATCH 校验与 404、非对象请求体 422。
- `UserContractAndWiringTests`：OpenAPI 用户路由/`UserSession.role`/`UserRole`/
  `Forbidden` 响应；`app.py` 的 `require_admin` / `UserStore` 接线。
- `MySQLUserParityTests`：`UM_TEST_MYSQL_URL` 存在时跑真实 MySQL CRUD 对照（默认跳过）。

口径：以上为离线单测 + 内存库 + `TestClient`；不等于线上认证已被外部渗透验证，
未连接真实平台、未发送任何真实消息。

## 9. 实测记录（2026-12-19）

- `py -3.12 -m unittest tests.test_prod09_users -v`：43 项，42 通过、1 跳过
  （`MySQLUserParityTests` 需 `UM_TEST_MYSQL_URL`）；`tests.test_prod09_users` 已作为
  PROD-09 验证命令登记（`python -m unittest tests.test_prod09_users -v`）。
- `py -3.12 -m unittest discover -s tests -p "test_*.py"`：393 项 OK（8 跳过=MySQL 环境门）。
- Harness：`verify PROD-09` 通过；级联重验 20 个上游/下游任务（两轮）并 G2/G3 与
  G4–G7 重闭；`validate`、`ci` 均 exit 0。
- 真实进程冒烟（隔离演示库 `.runtime/p09-live.sqlite3` + `demo_serve` + uvicorn + httpx，
  合成口令、无真实凭据、无平台长连接）13/13：`UM_ADMIN_*` 引导管理员登录 → 建 agent
  201 → agent 访问 `/api/v1/users` 与 `PUT /api/v1/ai/active` 均 403 → agent 仍可读消息 →
  停用后既有会话 401、重登 401 → 启用并改密后旧口令 401、新口令 200。记录见
  `.runtime/p09-live-smoke.json`（临时产物，不入库）。
