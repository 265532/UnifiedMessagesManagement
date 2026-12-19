# PROD-17 深度健康检查与运维面板验证报告

- 任务：PROD-17（深度健康检查与运维面板，Dev-FE，质量门 G8，human_required=false，依赖 PROD-07）
- 环境：JJBOOK 本机 Windows，Python 3.12.10、Node v24、无头 Chrome/CDP；隔离演示库 `.runtime/p17-demo.sqlite3`（MockTransport，不连真实平台），心跳文件隔离到 `.runtime/p17-heartbeat.json`
- 验证规则：`.harness/feature_list.json` PROD-17（`web/src/components/OpsPanel.vue` 含「运维」+ `python -m unittest tests.test_prod17_ops -v`）

## 1. 交付物

| 交付物 | 路径 |
|---|---|
| 只读运维面板组件 | web/src/components/OpsPanel.vue |
| 纯逻辑模块（八项探测 / 心跳三态 / 最近失败） | web/src/ops/health.js |
| 前端离线单测（15 项） | web/src/ops/health.test.js |
| Python 结构/逻辑单测（10 项） | tests/test_prod17_ops.py |
| 壳层导航与渲染分支 | web/src/App.vue |
| 样式（复用既有令牌与 `.set-table` / `.kpi`） | web/src/styles.css |
| 本报告 | docs/testing/prod17-ops-report.md |

后端未改动：`/api/v1/health` 的深度探测（数据库 `SELECT 1`、存储后端、已装配平台、WS 连接数、worker 心跳、outbox 积压、发送失败、已转人工）由 PROD-07 已交付，本任务只做前端如实呈现。

## 2. DoD 对照

| DoD | 实现 | 判定 |
|---|---|---|
| 只读运维面板：数据库后端与探测、worker 心跳、outbox 积压、最近失败、WS 连接数 | `CHECK_LABELS` 固定八项顺序：数据库探测 / 存储后端 / 已装配平台 / WebSocket 连接 / Worker 心跳 / 待发送队列 / 发送失败 / 已转人工；KPI 四项另给服务端结论、WS 连接、待发送队列、失败·转人工 | PASS |
| 数据全部来自 /api/v1/health 与 stats，不新增写路径 | 组件只有 `props.client.health()` 与 `props.client.stats()` 两个调用（`Promise.all`）；无 form / submit / input / select，唯一按钮是「刷新」；纯逻辑模块不含任何请求代码；实机网络记录中除登录外无业务写请求 | PASS |
| 新增离线结构/逻辑单测 tests/test_prod17_ops.py ≥8 项 | 实测 10 项，全部通过 | PASS |
| npm run build 通过 | 退出 0（35 modules） | PASS |

诚实性要点：`worker_heartbeat=absent` 显示「未部署 Worker」并标 warn，`stale` 显示「心跳过期」，都不冒充正常；`health.status` 只反映服务端结论，前端分级不替代它；计数非法（NaN / 负数 / 非数字）按 0 处理，不产生 NaN。

## 3. 命令与退出码（全部实跑）

| 命令 | 退出码 | 结果 |
|---|---|---|
| python -m unittest tests.test_prod17_ops -v（Python 3.12.10） | 0 | 10 用例 OK |
| node --test web/src/ops/health.test.js | 0 | 15/15 通过 |
| node --test（前端 8 个纯逻辑测试文件） | 0 | 97/97 通过 |
| python -m unittest discover -s tests -p "test_*.py" | 0 | 464 用例 OK（10 跳过=MySQL 环境门） |
| python -m unittest discover -s .harness/scripts -p "test_*.py" | 0 | 43 用例 OK |
| python .harness/scripts/check_web.py | 0 | 8/8 通过 |
| python .harness/scripts/check_enh_ui.py | 0 | 8/8 通过 |
| npm run build（cwd=web） | 0 | 构建成功 |
| npm run lint（cwd=web） | 0 | 无告警 |
| 隔离演示库 + headless Chrome/CDP 实机验证（.runtime/p17_ui_verify.mjs，临时脚本） | 0 | 13/13 通过，8 张截图 |

## 4. 实机验证 13 项（真实鼠标/键盘事件）

演示库播种 10 条消息：2 条 stored、4 条 send_failed、1 条重试耗尽转 dead、2 条 replying（outbox 待发送 2）、1 条 replied。

1. 真实键鼠登录进入控制台。
2. 左侧导航「运维」分组出现「运维面板」入口（分组为 值班 / 运维 / 配置）。
3. 真实鼠标点击进入，`.ops-page` 与探测区渲染。
4. KPI 四项与独立 `GET /api/v1/health` 一致：运行正常 / WS 1 / 待发送 2 / 失败·转人工 4·1。
5. 健康探测 8 行标签与值逐行对齐 `health.checks`（sqlite、dingtalk,feishu、2、4、1）。
6. 心跳文件不存在时显示「未部署 Worker」，分级为 warn 而非 ok。
7. 写入新鲜心跳后点「刷新」→「正常」，分级 ok。
8. 写入 600 秒前心跳后点「刷新」→「心跳过期」。
9. 最近失败 5 条只含「需人工 / 可重试 / 回执待跟进」，按消息编号倒序（#7→#6→#5→#4→#3），条数 ≤8，标题计数与 `stats.failure_count` 一致。
10. 只读核验：面板内 0 个 form、0 个 submit、0 个输入控件，唯一按钮为「刷新」；全程网络记录中除 `/auth/login` 外无任何非 GET 的 `/api/v1/` 请求。
11. WS 连接数如实反映前端在线连接（实测 1）。
12. 窄屏 1000px 时 `.ops-grid` 降为单列。
13. 0 意外控制台报错（仅首访匿名 `/auth/me` 401 与既有 favicon 404 两项既定语义）。

## 5. 口径声明

- **实测**：命令退出码、用例数、构建产物、实机 13 项与截图均为实跑结果。
- **边界**：实机验证在**隔离演示库 + MockTransport** 下完成，**未向任何真实企业或真实用户发送消息**，未读取真实凭据；播种与心跳文件只作用于本次验收的临时演示库与临时心跳路径，真实库 `.runtime/unified.sqlite3` 与真实 worker 心跳文件未触碰。
- **未做**：未做真实平台联调；面板不提供任何写操作，重试与处理仍在消息值班台与异常中心，避免绕过状态机；outbox 积压与失败计数只读展示，不做在线清理（归 PROD-16）。
- **修正记录**：首轮实机发现两处视觉问题并已修复后重跑 13/13——卡片标题与导航同名重复（改为「深度健康检查」，可见文案保留「只读运维视图」），更新时间原样输出 ISO（改用 `formatTime` 显示、`fullTime` 收进 title）。
- 级联：改动 App.vue / styles.css 触发 IM-05、ENH-01 及其依赖闭包重验（IM-06、IM-07、QA-03、QA-04、DP-01～03、CL-01～04），G3～G6 先失败归档再重闭，详见 `.harness/progress.md` 顶部交接。