# ADR-0006：运行时数据库切换为 MySQL 8（SQLite 保留离线单测与演示）

| 项 | 内容 |
| --- | --- |
| 状态 | **已采纳（approved）**——Owner 2026-12-19 在对话中明确要求「项目改用正式数据库如 MySQL」 |
| 日期 | 2026-12-19 |
| 起草 | 主 Agent（依据 Owner 指示、DP-01 部署形态与 `contracts/schema.sql` 的 MySQL 8 设计基线） |
| 决策人 | 廖俊健（队长 / 唯一真人批准人） |
| 适用范围 | `src/core/db.py`（新增）、`src/core/store.py`、`src/core/feedback.py`、`src/runtime/repo.py`、`src/runtime/ai/service.py`、`src/runtime/demo.py`、`src/runtime/serve.py`、`src/runtime/worker.py`、`src/runtime/app.py`、`docker-compose.yml`、`.env.example`、`deploy/requirements.txt`、`scripts/deploy_health_check.py`、测试与文档 |
| 关联文档 | `docs/deployment/deploy-guide.md`、`docs/final/决赛完整文档.md`、`docs/testing/cl03-final-doc-report.md`、`docs/deployment/build-health-check-report.md` |

## 背景

项目运行时此前使用标准库 `sqlite3`（`MessageStore(":memory:")` 单测 / `.runtime/unified.sqlite3` 单文件）。
`docker-compose.yml` 已随包启动 MySQL 8 与 Redis 7 并纳入健康检查，但 api/worker 没有连接 MySQL，
部署形态与 `contracts/schema.sql` 的 MySQL 8 设计基线不一致。Owner 要求切换为正式数据库 MySQL。

约束：

1. 276 项既有产品单测全部基于 `MessageStore(":memory:")` / `RuntimeRepo(临时 sqlite 文件)`，CI 与
   部署镜像内单测不能要求外部 MySQL 服务；
2. 离线演示入口 `demo_serve` 使用独立 `demo.sqlite3` + MockTransport 的隔离边界不能破坏；
3. `contracts/`（G2 冻结契约）不得改动，本次不是契约表结构变更；
4. MySQL 运行时与 SQLite 须保持同一套唯一约束（`uk_inbound_event`、`uk_reply_request`）、乐观锁与状态历史语义。

## 决策

1. **新增 `src/core/db.py` 统一连接层**：`Database` 对 SQLite 与 MySQL 暴露同一接口
   （`execute` / `executescript` / `commit` / `close`，占位符统一写 `?`，MySQL 下转 `%s`；
   查询行统一为可按列名或下标访问的 `Row`；异常统一为 `IntegrityError` / `OperationalError`）。
   MySQL 驱动为 `PyMySQL==1.1.1`，认证依赖 `cryptography==46.0.5`（写入 `deploy/requirements.txt`）。
2. **运行时用 MySQL，离线/演示保留 SQLite**：
   - `serve.py` / `worker.py` 新增 `--database-url`，缺省按 `UM_DATABASE_URL` >
     `UM_DB_BACKEND=mysql` + `MYSQL_*` 解析；未配置时回退 `--db` 指向的 SQLite 文件；
   - `docker-compose.yml` 为 api/worker 固定注入 `UM_DB_BACKEND=mysql`、`MYSQL_HOST=mysql`、
     `MYSQL_PORT=3306` 与 `.env` 中的 `MYSQL_DATABASE / MYSQL_USER / MYSQL_PASSWORD`，MySQL 镜像由
     `mysql:8` 明确为 `mysql:8.0`；
   - `demo_serve` 与全部既有单测继续使用 SQLite，不要求测试环境安装 MySQL。
3. **运行时表同构**：`messages`、`message_status_history`、`outbox_events`、`reply_contexts`、
   `feedback_events`、`ai_calls` 由应用首次连接时 `CREATE TABLE IF NOT EXISTS` 自动创建；
   列语义与 SQLite 运行时表一致（ISO-8601 UTC 文本时间列、`payload_json` 用 `LONGTEXT`），
   `INSERT OR REPLACE` 改为两边通用的 `REPLACE INTO`，时间戳改由 Python 生成；
   MySQL 连接 `autocommit=True` 以避免 API 与 worker 两个进程间读快照滞留，原子性由单条乐观锁
   `UPDATE ... WHERE status=? AND version=?` 与唯一约束保证。
4. **健康检查真探测**：`/api/v1/health` 改为执行 `SELECT 1` 并回报 `database` 与
   `database_backend`（`mysql` / `sqlite`）；DP-01 检查器要求 docker-compose 冒烟中
   `database=ok` 且 `database_backend=mysql`。
5. **验证口径**：新增 `tests/test_mysql_backend.py`（4 项配置/方言用例 + 2 项真实 MySQL 集成用例，
   仅在设置 `UM_TEST_MYSQL_URL` 时启用，集成用例会清空该测试库的运行时表）；默认 `unittest discover`
   仍为纯 SQLite 可重跑（282 项，2 项跳过）。2026-12-19 已在真实 MySQL 8.0 上实测全链路通过。
6. **文档同步**：决赛完整文档、部署指南、README、PROJECT_CONTEXT 同步存储边界；`check_final_doc.py`
   的存储边界断言由「SQLite 未切换 MySQL」更新为「运行时 MySQL 已切换、SQLite 仅离线/演示、
   Redis 尚未接入」，其余 7 项阈值不变。

## 后果与级联预算（批准即知悉，实算非估计）

直接哈希失配任务：IM-01、IM-02、IM-06、QA-01、QA-02、QA-03、DP-01、CL-01、PROD-06，
叠加文档改动后的 DP-03、CL-03；按 `depends_on` 反向闭包实算并按 Harness 流程如实归档失败记录、
按依赖顺序重验（涉及人工任务沿用 Owner 既有授权口径并由 Owner 批准人签署，门禁同步重闭）。

不变项：`contracts/schema.sql`、`contracts/openapi.json`、`contracts/message.schema.json`、
`src/core/state_machine.py`、`connectors/*`、`web/*`、`src/runtime/ingress.py`、`outbox.py`、
`feedback` 业务语义与演示入口 `demo_serve.py`。