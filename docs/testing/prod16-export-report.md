# PROD-16 导出、备份与数据保留验证报告

- 任务：PROD-16（Phase 8 / G8，Dev-Core，human_required=false，依赖 PROD-08）
- 实现日期：2026-12-20（实现由上一会话完成、本会话接手复核并收口）
- 绑定验证：`.harness/feature_list.json` → `src/runtime/export.py`（含 `csv`）、
  `scripts/backup_runtime.py`（含 `backup`）；命令 `python -m unittest tests.test_prod16_export -v`
- 设计依据：`docs/design/export-backup-retention-design.md`、ADR-0007「导出路由与留存配置」

## 1. 交付物

| 交付物 | 说明 |
|---|---|
| `src/runtime/export.py` | 三类 CSV 导出（messages / todos / stats）；`csv_safe` 中和公式注入（`= + - @ \t \r` 前置单引号）；LF 无 BOM；`MAX_EXPORT_ROWS=20000` 超限报错不静默截断；待办导出不含内部备注 `note`；`export_catalog` 下发列定义 |
| `src/runtime/retention.py` | `retention_config` 侧表（双后端 DDL）；`UM_RETENTION_DAYS` 默认 90；`parse_days` 1–3650 整数校验；`ARCHIVE_STATUSES=("confirmed","dead")`；`is_expired_archive` 仅归档态+合法日期+严格早于 UTC 截止日；`purge` 按 `message_id` 清 7 张关联表并删 messages 行；`candidates` 只读预估 |
| `scripts/backup_runtime.py` | SQLite 真实 `sqlite3.Connection.backup()` 一致性快照（输出目标字节/表清单/恢复命令）；MySQL 只生成 `mysqldump`/`mysql` 命令模板（`executed=false`，口令只从 `MYSQL_PWD` 读取，不写入命令/输出）；`--dry-run` |
| `src/runtime/app.py` | `GET /api/v1/export`、`GET /api/v1/export/{kind}`、`GET/PUT /api/v1/retention`、`POST /api/v1/retention/cleanup`；导出写 `export.csv` 审计，改配置写 `retention.update`，清理写 `retention.cleanup`（删 0 条也写） |
| `src/runtime/audit.py` | 新增 `export.csv` / `retention.update` / `retention.cleanup`（ACTIONS 15→18） |
| `contracts/openapi.json` | 4 条路径（27→31）、4 schema（51→55）、2 tag（Export / Retention）、审计动作枚举 15→18 |
| `web/src/api/client.js` | 4 条契约路由 + `listExports` / `exportUrl` / `retention` / `updateRetention` / `cleanupRetention`；`expand()` 支持 `{kind}` |
| `web/src/settings/center.js` | `EXPORT_OPTIONS`、`validateRetentionDays`、`retentionView`、`cleanupNotice`；撤销旧「尚未开放在线修改」声明 |
| `web/src/components/SettingsCenter.vue` | 「会话与数据」Tab：三类 CSV 下载、保留天数/截止日/可清理条数；admin 才有天数表单与清理入口（二次确认），agent 只读 |
| `tests/test_prod16_export.py` | 47 项离线用例（见 §3） |

## 2. DoD 对照

| DoD | 结论 | 依据 |
|---|---|---|
| 消息/待办/统计导出 CSV；`scripts/backup_runtime.py` 备份 SQLite/MySQL 并给出恢复命令 | PASS | 三类 CSV 真实库往返；SQLite 备份一致性副本；MySQL 命令模板含恢复命令且不执行、不泄密 |
| 数据保留天数可配置，清理只删超期归档消息且留审计 | PASS | `UM_RETENTION_DAYS` 默认 + 在线 PUT（1–3650）；只删 confirmed/dead 且 occurred_at 旧于截止日；活跃/近期/时间非法均保留；每轮清理写 `retention.cleanup` 审计（含删 0 条）；改配置写 `retention.update` |
| 新增离线单测 `tests/test_prod16_export.py` ≥10 项，全量单测无回归 | PASS | 47 项（阈值 ≥10）；全量 628 项 OK、Harness 43 项 OK、前端 132/132 |

## 3. 用例分布（47 项）

| 用例组 | 项数 | 覆盖 |
|---|---|---|
| `CsvUnitTests` | 6 | 公式注入中和、LF 无 BOM、引号/逗号/换行转义、列定义冻结、文件名、行上限 |
| `ExportServiceTests` | 7 | 消息行字段、三类 CSV 往返、不写口令、待办无内部备注、统计维度、未知 kind、导出不改 status/version |
| `RetentionUnitTests` | 6 | parse_days 校验、UTC 截止日、归档状态与前端一致、超期判定、关联表覆盖、现存表探测 |
| `RetentionStoreTests` | 7 | 默认配置不落库、set_days 持久化+actor、天数变化影响候选、活跃/近期/时间未知不删、purge 只删超期归档及关联行、幂等与删 0 条、clear_all |
| `BackupScriptTests` | 6 | SQLite 真实一致副本、缺源拒绝、恢复命令、MySQL 只生成不执行不泄密、dry-run 不写盘、CLI JSON |
| `ExportRetentionHttpTests` | 8 | 401/未知 kind、三类 CSV 响应头、export 审计、retention 可读、PUT 校验+审计、agent 403、清理只删超期归档并写审计（含 0 条）、剩余消息状态不变 |
| `ContractAndFrontendTests` | 7 | 4 路由、schema/审计枚举、audit 模块登记、client 路由 ⊆ 契约+方法、设置中心控件、设计/备份文件标记、路由数 pin 已更新 |

## 4. 实跑结果（2026-12-20）

| 命令 | 退出码 | 结果 |
|---|---|---|
| python -m unittest tests.test_prod16_export -v | 0 | 47 项通过 |
| python -m unittest discover -s tests -p "test_*.py" | 0 | 628 用例 OK（12 跳过=MySQL 环境门） |
| python -m unittest discover -s .harness/scripts -p "test_*.py" | 0 | 43 用例 OK |
| node --test（前端 10 个纯逻辑文件） | 0 | 132/132 通过 |
| npm run build / npm run lint（cwd=web） | 0 | 构建成功 / 无告警 |
| python .harness/scripts/check_web.py | 0 | 8/8 |
| python .harness/scripts/check_cl01.py --min-steps 7 --min-test-count 8 | 0 | 8/8 |
| python .harness/scripts/check_prod_ai_provider.py | 0 | 8/8 |
| python .harness/scripts/check_prod_archive_view.py | 0 | 8/8 |
| python .harness/scripts/check_enh_ui.py | 0 | 8/8（重绑后） |
| python .harness/scripts/harness.py validate / ci | 0 | 通过 |
| 真实进程冒烟（uvicorn + create_app + httpx，`.runtime/p16_live_smoke.py`） | 0 | 17/17：导出清单/三类 CSV/公式中和/保留默认 90/purgeable=2/PUT 60/422/清理 2 条/剩余 2 条/三类审计/匿名 401 |
| `scripts/backup_runtime.py` 人工冒烟（临时 SQLite 库 + MySQL 命令生成） | 0 | SQLite 备份 8192 字节一致副本；MySQL `executed=false` 命令模板含恢复命令 |

## 5. 级联与哈希重绑

- 失效闭包 **30** 项（SEED 15 项：CL-01、DS-05、ENH-01、IM-03、IM-04、IM-05、IM-06、PROD-06、PROD-07、PROD-08、PROD-10、PROD-11、PROD-12、PROD-14、QA-02；含传递下游）。
- 两轮重验：round1 诚实失败归档并解锁 `validate` → round2 自底向上全部通过；`@G4` 排在 IM-07 之前、ENH-01 排最后；G2/G3/G5/G6/G7 重闭（G4–G7 人工批准人 廖俊健）。
- ENH-01：`client` 单键 LF 重绑 + 报告「PROD-16 重验登记」（`regression_current` 31 路由 / 628 单测），证据 SHA `e240d1fe…`。
- 预算型路由数 pin：`test_prod14_batch.py` / `test_prod18_notifications.py` 27→31（注明 ADR-0007 / PROD-16 依据，未放宽）。

## 6. 口径声明与已知限制

- 全部为**离线**用例（内存库/临时目录/TestClient/Mock）；不等于真机浏览器联调、不等于真实 MySQL 8 容器上的 `mysqldump` 恢复演练。本轮未设 `UM_TEST_MYSQL_URL`，MySQL 方言对照用例跳过；未连接真实平台、未向真实企业/用户发送消息。
- 导出一次在内存生成（上限 20000 行），更大数据量需流式导出；清理为**显式触发**（无后台定时任务）；清理只按 UTC 日期段比较 `occurred_at`；附件 blob 资产不随消息清理回收（仅清元数据）；备份脚本不含调度、异地复制或加密。
- 模板管理界面缺口仍属 PROD-11 报告第 5 节待 Owner 决定，本任务未扩范围。
