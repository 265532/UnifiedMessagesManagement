# PROD-16 导出、备份与数据保留设计

> 状态：2026-12-20 设计随实施冻结。依据 `feature_list.json` PROD-16 的 DoD、
> `docs/design/adr/0007-base-layer-feature-batch.md`（Owner 2026-12-19 批准的
> 「导出路由与留存配置」契约增量）与 `docs/design/feature-completeness-and-innovation-proposal.md` F-09。
> 本文区分「已实现并验证」「仅设计」「明确未做」，不把离线测试冒充真机或真实平台联调。

## 1. 问题与目标

建议稿 F-09 的结论是「数据只能留在 SQLite，无法带走、无法恢复」：没有导出入口、没有备份/恢复
命令、没有留存策略。PROD-11 的设置中心「会话与数据」Tab 只做只读事实展示，文案明确写着
「尚未开放在线修改」，把在线配置留给了本任务。本任务补齐三块能力：

1. 消息 / 待办 / 统计导出 CSV（带注入防护与行上限）；
2. `scripts/backup_runtime.py` 的真实 SQLite 备份 + MySQL 备份/恢复命令模板；
3. 保留天数可配置、只删超期归档消息且留审计的显式清理。

## 2. 契约增量（ADR-0007 批准范围）

| 路径 | 方法 | 鉴权 | 说明 |
|---|---|---|---|
| `/api/v1/export` | GET | 已登录 | 只读导出清单：kind / columns / url / max_rows |
| `/api/v1/export/{kind}` | GET | 已登录 | CSV 附件；kind 白名单 `messages` / `todos` / `stats` |
| `/api/v1/retention` | GET | 已登录 | 当前配置 + cutoff + purgeable（只读） |
| `/api/v1/retention` | PUT | admin | 修改 `retention_days`（1–3650）；agent 403 |
| `/api/v1/retention/cleanup` | POST | admin | 显式清理超期归档消息；agent 403 |

契约新增 4 路径（27 → 31）、4 schema（51 → 55：`ExportCatalog`、`RetentionUpdateRequest`、
`RetentionConfig`、`RetentionCleanupResult`）、2 tag（Export / Retention），
`AuditLogEntry.action` 枚举新增 3 项（15 → 18）：`export.csv`、`retention.update`、
`retention.cleanup`。增量与 `.harness/scripts/check_web.py` /
`check_enh_ui.py` 的「client.js 字面量 ⊆ 契约 paths」约束一致，未新增契约外路由。

## 3. CSV 导出（`src/runtime/export.py`）

- 数据源复用既有服务端口径，不另造统计：消息走 `repo.list_messages(limit=100, offset=…)` 分页读全量，
  待办走 `repo.feedback.aggregate_todos` + `repo.todo_ext.decorate`，统计走 `build_stats(repo)`。
  三者都只读，不改 status / version、不写状态历史、不发广播。
- 列定义冻结在 `MESSAGE_COLUMNS` / `TODO_COLUMNS` / `STATS_COLUMNS`；`GET /api/v1/export` 把列定义
  下发，前端不硬编码。统计摊成 `section,key,value` 三列，维度按 key 排序保证可复核。
- **公式注入防护**：`csv_safe` 对以 `= + - @`、制表符、回车开头的单元格前置单引号，
  避免 Excel/WPS 把消息正文当公式执行；`render_csv` 用标准库 `csv.writer`、LF 行尾、不写 BOM
  （BOM 会污染表头），引号/逗号/换行由 `QUOTE_MINIMAL` 正确转义。
- **内部备注不外带**：PROD-13 的 `todo_extensions.note` 是内部备注，只进待办视图，
  本任务刻意不把它列入 `TODO_COLUMNS`，不因导出扩大数据外发面。
- `MAX_EXPORT_ROWS = 20000` 是显式上限，超出抛 `ExportError` → 422，**不静默截断**；
  待办聚合也用同一上限（不受 `/api/v1/todos` 的 limit=100 限制）。
- 下载响应带 `Content-Disposition: attachment; filename="umm-<kind>-YYYYMMDD.csv"`、
  `X-Content-Type-Options: nosniff`、`Cache-Control: no-store`，媒体类型 `text/csv; charset=utf-8`。
  每次下载写一条 `export.csv` 审计（object_id=kind），审计正文不含消息内容。

## 4. 数据保留（`src/runtime/retention.py`）

- 配置存 `retention_config` 侧表（SQLite / MySQL 双 DDL），单行 id=1；
  `source=default` 时读部署侧 `UM_RETENTION_DAYS`（默认 90，非法值回退 90 不阻断服务），
  `source=config` 时读在线落库值，进程重启后仍在。`parse_days` 只接受 1–3650 的整数，
  拒绝布尔、浮点与科学计数法。
- **归档状态集合** `ARCHIVE_STATUSES = ("confirmed", "dead")`，与前端
  `web/src/archive/filter.js` 及 11 态状态机的终态口径一致。
- 超期判定 `is_expired_archive(status, occurred_at, cutoff)` 三个条件同时成立：归档态、
  `occurred_at` 前 10 位是合法日期、该日期**严格早于** `cutoff`（UTC 自然日 `now - days`）。
  时间缺失或格式非法一律保守保留，不猜测时间；`send_failed` / `parse_failed` 等需人工干预的
  活跃态绝不自动删除。
- 清理只在 `POST /api/v1/retention/cleanup` 显式调用时发生，**无后台定时任务**；
  删除 messages 行时按 `LINKED_TABLES` 同步清 `message_status_history` / `outbox_events` /
  `feedback_events` / `reply_contexts` / `todo_extensions` / `message_ignores` / `attachments`
  中真实存在的表，避免孤儿行。`audit_log`、`users`、`reply_templates` 等全局表不动。
- `GET /api/v1/retention` 的 `purgeable` 与 `candidates()` 是同一只读判定，供运维先看后删；
  `cleanup` 返回实际删掉的 `message_ids` 供复核。即便删 0 条也写一条 `retention.cleanup`
  审计（result=`deleted:0`），配置变更写 `retention.update`。

## 5. 备份与恢复（`scripts/backup_runtime.py`）

- SQLite 分支**真实执行** `sqlite3.Connection.backup()` 的一致性快照（WAL 下也安全），
  输出目标路径、字节数、表清单与恢复命令模板；不改源库。
- MySQL 分支**只生成** `mysqldump` 与 `mysql` 命令文本，`executed=false` 明确标注未执行；
  口令由运维通过环境变量提供，绝不写进脚本、命令、JSON 输出或日志。
- 恢复命令是给运维复制的操作模板，脚本本身不覆盖线上数据库；执行前须人工确认目标与停机窗口。
- CLI：`python scripts/backup_runtime.py --backend sqlite --source <db> --dest <file>`；
  `--dry-run` 只输出计划、不写文件；MySQL 用 `--database` 指定库名。纯标准库，Windows / Linux 均可跑。

## 6. 前端接线

- `web/src/api/client.js` 新增 4 条契约路由与 `listExports` / `exportUrl` / `retention` /
  `updateRetention` / `cleanupRetention`；`expand()` 支持 `{kind}`。
  CSV 下载走 `<a download>` 同域链接（Cookie 自动携带），不经过 JSON 解析。
- `web/src/settings/center.js` 新增 `EXPORT_OPTIONS`、`validateRetentionDays`、
  `retentionView`、`cleanupNotice`；撤销旧「尚未开放在线修改」声明，改为说明
  「仅管理员可配置、清理只删超期归档、每次操作留审计」。
- `SettingsCenter.vue` 的「会话与数据」Tab 增加三类 CSV 下载、保留天数/截止日/可清理条数展示；
  admin 才有天数表单与清理入口，清理需二次确认（先展示预计条数再确认），避免误删。
  样式全部复用既有 `.meta-card` / `.set-form` / `.row` / `.tb-btn`，未改 `styles.css`。

## 7. 验收口径（如实）

- 量化阈值由 `tests/test_prod16_export.py`（≥10 项）与 `web/src/settings/center.test.js`
  的 `node --test` 离线用例承载；`feature_list.json` 绑定 `src/runtime/export.py`（含 `csv`）与
  `scripts/backup_runtime.py`（含 `backup`），命令 `python -m unittest tests.test_prod16_export -v`。
- 覆盖：CSV 注入/引号/换行/列顺序、三类导出的真实库往返、内部备注不导出、
  保留天数校验与截止日、活跃/近期/时间未知的负向用例、purge 幂等与关联行清理、
  SQLite 真实备份、MySQL 命令不执行不泄露口令、HTTP 401/403/422/200 与三类审计、契约登记。
- **边界**：全部为离线用例（内存库 / 临时目录 / TestClient / Mock 装配），
  不等于真机浏览器联调、不等于真实 MySQL 8 容器上的 mysqldump 恢复演练、
  不等于向真实平台或真实用户发送过消息；MySQL 方言侧表由 `UM_TEST_MYSQL_URL` 环境门覆盖，
  本轮未设该变量时相关用例跳过。

## 8. 已知限制与后续

- 保留清理按 `occurred_at` 的 UTC 日期段比较，不做时区换算；跨时区展示沿用归档视图既有局限。
- 导出在服务端一次生成字符串，行上限 20000；更大数据量需改流式导出（不在本任务范围）。
- 附件 blob 内容寻址文件不随消息删除而回收（附件元数据会清），属于后续磁盘回收策略。
- 备份脚本不负责调度（cron / compose 定时任务）、异地复制或加密；只提供可复核的备份与命令模板。
- PROD-11 报告第 5 节的「模板管理界面缺口」仍属 Owner 待决事项，本任务未扩范围处理。
