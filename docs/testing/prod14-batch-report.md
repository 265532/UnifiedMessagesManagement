# PROD-14 批量操作与多选验证报告

- 任务：PROD-14（批量操作与多选，Dev-FE，质量门 G8，human_required=false，依赖 PROD-08）
- 环境：JJBOOK 本机 Windows，Python 3.12.10、Node v24、无头 Chrome/CDP；隔离演示库 `.runtime/p14-demo.sqlite3`（MockTransport，不连真实平台），心跳文件隔离到 `.runtime/p14-heartbeat.json`，服务端口 8014
- 验证规则：`.harness/feature_list.json` PROD-14（`src/runtime/app.py` 含 `messages/batch`、`web/src/components/MessageWorkbench.vue` 含 `batch` + `python -m unittest tests.test_prod14_batch -v`）
- 契约增量：ADR-0007 已批准的 `POST /api/v1/messages/batch`（本轮唯一新增路由）

## 1. 交付物

| 交付物 | 路径 |
|---|---|
| 忽略标记存储 + 按条批量执行器 | src/runtime/batch.py |
| 批量端点（鉴权 / 校验 / 审计 / 广播 / 重试派发） | src/runtime/app.py |
| 审计动作 `message.batch` | src/runtime/audit.py |
| 演示重置一并清空忽略标记 | src/runtime/demo.py |
| 契约路径与三个 schema | contracts/openapi.json |
| 前端批量客户端方法 | web/src/api/client.js |
| 多选 / 分片 / 可变更判定 / 结果汇总纯逻辑 | web/src/batch/select.js |
| 前端离线单测（13 项） | web/src/batch/select.test.js |
| 多选框 + 吸顶批量坞 + 逐条结果 + 已忽略筛选 | web/src/components/MessageWorkbench.vue |
| 样式（复用既有令牌） | web/src/styles.css |
| Python 离线单测（25 项） | tests/test_prod14_batch.py |
| 本报告 | docs/testing/prod14-batch-report.md |

## 2. DoD 对照

| DoD | 实现 | 判定 |
|---|---|---|
| 消息列表多选：批量标记已处理 / 批量重试 / 批量忽略，逐条回显结果 | 每行 `input[type=checkbox]`（`aria-label="选择消息 <id>"`）+ 全选/半选；批量坞三个动作按钮各带「可变更条数」角标，count=0 时禁用；提交后 `.batch-results` 按条渲染 `#id / 结果标签 / 原因`，并给「共 N 条 · 成功 X · 失败 Y」汇总 | PASS |
| POST /api/v1/messages/batch 按条幂等，单条失败不影响其余 | `run_batch` 逐条执行并捕获 `(KeyError, ValueError, RuntimeError)`，单条异常记 `rejected` 并继续；已处理消息再提交返回 `already`（无需变更）且不产生第二次流转；`ignore`/`unignore` 重复提交同样返回 `already` | PASS |
| 新增离线单测 tests/test_prod14_batch.py ≥10 项，全量单测无回归 | 实测 25 项全部通过；全量产品单测 489 项 OK（10 跳过=MySQL 环境门），Harness 单测 43 项 OK | PASS |

## 3. 「批量忽略」口径（本轮明确批准）

冻结状态机里的 `ignored` 只由 `received` 进入，语义是「重复或非法事件被忽略」（`docs/design/state-machine.md`），属于去重结果，不是用户动作。因此用户主动忽略实现为**服务端忽略标记**：

- 新增 `message_ignores(message_id PK, actor, ignored_at)` 追加式标记表；`ignore` 只写标记，**不改消息 `status`，不改 `version`，不写 `message_status_history`**。
- 活跃列表默认隐藏已忽略消息；「已忽略」chip 计数如实，点击可切到已忽略视图找回。
- 已忽略视图只给逆动作「取消忽略」，避免对已忽略消息再点「批量忽略」得到整批「无需变更」。`unignore` 让已终态消息也能回到活跃列表。
- `process` / `retry` 真正推进状态时顺带清除该条忽略标记，避免"已处理却仍被隐藏"。
- 读侧不新增路由：忽略集合通过**同一已批准批量端点上的只读 `status` 动作**分片查询；`status` 动作不写审计、不改任何数据。
- `UnifiedMessage` / `MessagePage` 的 schema 与 `additionalProperties` 约束未改动，消息状态枚举未新增取值。

## 4. 命令与退出码（全部实跑）

| 命令 | 退出码 | 结果 |
|---|---|---|
| python -m unittest tests.test_prod14_batch -v（Python 3.12.10） | 0 | 25 用例 OK |
| node --test web/src/batch/select.test.js | 0 | 13/13 通过 |
| node --test（前端 9 个纯逻辑测试文件） | 0 | 110/110 通过 |
| python -m unittest discover -s tests -p "test_*.py" | 0 | 489 用例 OK（10 跳过=MySQL 环境门） |
| python -m unittest discover -s .harness/scripts -p "test_*.py" | 0 | 43 用例 OK |
| python .harness/scripts/check_web.py | 0 | 8/8 通过 |
| python .harness/scripts/check_enh_ui.py | 0 | 8/8 通过 |
| npm run build（cwd=web） | 0 | 构建成功（36 modules） |
| npm run lint（cwd=web） | 0 | 无告警 |
| 隔离演示库 + headless Chrome/CDP 实机验证（.runtime/p14_ui_verify.mjs，临时脚本） | 0 | 16/16 通过，13 张截图 |

## 5. 实机验证 16 项（真实鼠标/键盘事件）

演示库播种 8 条消息，活跃列表可见 7 条：#1～#3 stored、#4 displayed、#5～#6 send_failed、#7 replied，另 #8 confirmed 属归档视图。服务端真值由独立 Node fetch（带登录 Cookie）核对，不只信 DOM。

| # | 检查 | 实测 |
|---|---|---|
| 1 | 真实键鼠登录进入控制台 | 逐字符键盘事件输入账号口令后点击进入 |
| 2 | 每行都有多选框 | rows=7 boxes=7 |
| 3 | 勾选两条后可批量已处理 | 已选 2 条，process count=2、未禁用 |
| 4 | 全选覆盖可见列表并可清空 | 已选 7 条 → 再点清空，批量坞消失 |
| 5 | 批量已处理逐条回显且服务端已推进 | `#1已处理 / #2已处理`，「成功 2 · 失败 0」；API 两条均 `processed` |
| 6 | 重复提交按条幂等 | 已处理+已入库混合：可变更 count=1，`#1无需变更 / #3已处理`；#1 历史条数 4→4 未增 |
| 7 | 批量重试受理并真实经 MockTransport 发出 | `#5已受理重试`，服务端 status=`replied` |
| 8 | 单条不适用不影响其余 | send_failed+displayed 混合：`#6无需变更 / #4已处理`；#4=processed、#6 仍 send_failed |
| 9 | 批量忽略后活跃列表隐藏且 chip 如实 | 行数 7→6，「已忽略 1」，`#7已忽略` |
| 10 | 已忽略筛选可找回且状态版本未改动 | 找回 #7 带忽略徽标；status=`replied` 不变、version 5→5 不变 |
| 11 | 取消忽略让已终态消息回到活跃列表 | 已忽略视图只出现「取消忽略」；`#7已取消忽略`，行数回到 7、「已忽略 0」 |
| 12 | 新增写路径只有已批准的 batch 端点 | 全程非 GET 的 `/api/v1/` 仅 `/auth/login` 与 `/messages/batch` |
| 13 | 窄屏 1000px 批量条不横向溢出 | scrollWidth 溢出 0，批量条宽 965 ≤ 1000 |
| 14 | 零意外控制台报错 | 仅首访匿名 `/auth/me` 401 与既有 favicon 404 两项既定语义 |
| 15 | 勾选列表底部消息后批量条仍可见 | barTop=192 ≥ paneTop=133，完整落在可视区 |
| 16 | 逐条结果回显在可视区内 | 结果区 top=252 ≥ paneTop=133，2 行结果完整可见 |

## 6. 口径声明

- **实测**：命令退出码、用例数、构建产物、实机 16 项与 13 张截图均为实跑结果；服务端状态以独立 API 视角复核，不以界面文案代替真值。
- **边界**：实机验证在**隔离演示库 + MockTransport** 下完成，**未向任何真实企业或真实用户发送消息**，未读取真实凭据；播种与心跳文件只作用于本次验收的临时演示库与临时心跳路径，真实库 `.runtime/unified.sqlite3` 与真实 worker 心跳文件未触碰。
- **未做**：未做真实平台联调；批量重试只做「受理 + 交给既有 outbox 异步发送」，不在前端伪造发送成功；批量上限 100 条，前端按 100 分片提交，超限由服务端 422 拒绝。
- **修正记录（两处真实缺陷，实机走查发现并修复后重跑 16/16）**：
  1. 勾选列表靠下的消息后，批量条与逐条结果会滚出可视区（截图 `03-selected-two.png` 只露出批量条尾部）。改为吸顶 `.batch-dock`（`position:sticky; top:-12px`，与 `.pane-stream` 的 12px 内边距对齐），并补第 15、16 两项结构断言守住。
  2. 已忽略且已处于终态的消息没有回到活跃列表的路径（process/retry 角标为 0 被禁用）。新增同一端点上的 `unignore` 动作与「已忽略视图只给逆动作」规则，补第 11 项检查守住。
- **演示库隔离**：演示重置会复用 message_id，故 `DemoRuntime.reset()` 一并清空 `message_ignores`，避免陈旧标记把新演示消息预先隐藏；该项有专门单测覆盖。
- 级联：改动 `contracts/openapi.json`、`src/runtime/app.py`、`src/runtime/audit.py`、`src/runtime/demo.py`、`web/src/api/client.js`、`web/src/components/MessageWorkbench.vue`、`web/src/styles.css` 触发 39 项依赖闭包重验，G2～G7 先失败归档再重闭，详见 `.harness/progress.md` 顶部交接。