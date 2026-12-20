# PROD-13 待办增强验证报告（截止 / 提醒 / 备注 / 指派）

- 任务：PROD-13（Phase 8 / G8，Dev-Core，human_required=false，依赖 PROD-09）
- 命令：`python -m unittest tests.test_prod13_todos -v`（任务绑定命令）；另有全量产品单测、Harness 单测、前端 node --test、构建/lint、四个受保护验证器、隔离演示环境实机验证，逐条退出码见下表。
- 退出码：全部 0；`verify PROD-13` 通过并归档 `.harness/evidence/PROD-13/result.json`。
- 用例数：PROD-13 新增 **36** 项 Python 用例（35 通过 + 1 项 MySQL 方言对照按环境变量跳过，DoD 阈值 ≥10）；全量产品单测 **546** 项 OK（11 跳过=MySQL/环境门）；Harness 单测 **43** 项 OK；前端 10 个纯逻辑测试文件 **128/128**；实机 **27/27**。
- 环境：JJBOOK 本机 Windows，Python 3.12.10、Node v25.8.2（均为 Bash 内实测）、无头 Chrome/CDP；隔离演示库 `.runtime/p13-demo.sqlite3`（MockTransport，不连真实平台），服务端口 8021。
- 证据路径：`.harness/evidence/PROD-13/result.json`（由 `harness.py verify` 生成，`feature_list.json` 只存其 SHA-256 指针）；实机记录 `.runtime/p13-browser-check.json` 与 10 张截图 `.runtime/p13-shots/`（临时产物，未入库）。
- 阈值：DoD 三条 + `verification.files` 绑定 `src/runtime/todo_ext.py`（含 `due_at`）+ 绑定命令退出码 0；未降低任何阈值、未删除任何失败用例。

## 1. 交付物

| 交付物 | 说明 |
|---|---|
| `src/runtime/todo_ext.py` | 新增。`todo_extensions` 侧表（SQLite/MySQL 双方言）+ `parse_due_at` / `clean_patch` / `is_overdue` / `TodoExtStore`（`get` / `for_ids` / `apply` / `overdue_ids` / `decorate` / `clear_all`）。不碰 `messages` 表、不改状态机、不发送、不广播、不写审计。 |
| `src/runtime/repo.py` | 装配 `self.todo_ext`；`todos()` 新增 `overdue` / `now` 参数，超期 id 集合以 `keep` 回调传入聚合层，再 `decorate` 补字段。 |
| `src/core/feedback.py` | `aggregate_todos(..., keep=None)`：行级筛选在 `limit` 截断**之前**生效，`summary` 口径不变（与 `status` 筛选一致）。 |
| `src/runtime/stats.py` | 到期待办另出一条 `todo_due` 建议，与 `pending_process` 并存，不顶掉既有建议。 |
| `src/runtime/audit.py` | 登记 `ACTION_TODO_UPDATE = "todo.update"`（ACTIONS 14 项）。 |
| `src/runtime/app.py` | `GET /api/v1/todos` 新增 `overdue` 布尔筛选；新增 `PATCH /api/v1/todos/{message_id}`（校验 → 负责人必须是已启用账号 → 非待办拒绝 → 落侧表 → 写审计）。 |
| `src/runtime/demo.py` | `reset()` 一并 `clear_all()`：演示 id 会复用，旧待办字段不能挂到新消息上。 |
| `contracts/openapi.json` | ADR-0007 已批准增量：24 → **25** 路由、47 → **49** schema。`TodoItem` 增 `due_at`/`assignee`/`note`/`overdue`；新增 `TodoPatchRequest`（`additionalProperties:false`、`minProperties:1`、长度上限 64/500）与 `TodoExtension`；`SuggestionItem.kind` 增 `todo_due`；`AuditLogEntry.action` 增 `todo.update`。**`UnifiedMessageBase` 未改动。** |
| `web/src/api/client.js` | 新增 `todo` 路由常量与 `updateTodo(messageId, patch)`；非 401 失败改为优先透出服务端 `message`（否则待办校验原因只显示「请求失败 422」）。 |
| `web/src/components/TodoCenter.vue` | 四档筛选（全部/待处理/已处理/**超期**）+ 超期标签 + 截止/负责人元信息 + 内部备注块 + 「设置」内联表单（`datetime-local` / 负责人 / 备注 + 不外发提示 + 错误回显）。 |
| `web/src/App.vue` | `refresh` 并行多取一次 `listTodos("?overdue=true")` 作为超期页真值；`syncOverdue` 只对 `syncStats()` **本次新增**的 `source="todo"` 条目触发桌面提醒。 |
| `web/src/notify/desktop.js` | 第四类可配置提醒 `todo_due`（默认开）+ 本地适配事件 `todo.due` + 标签「待办超期」。 |
| `web/src/notify/center.js` | `TODO_DUE_SUGGESTION_KIND`；`entriesFromStats` 同时产出回执超期与待办超期（同属既有「超期」分类，key 分别为 `receipt_overdue:<id>` / `todo_due:<id>`，带 `source`）；`syncStats` 返回本次新增条目。 |
| `web/src/styles.css` | `.todo-overdue` / `.todo-meta` / `.todo-note` / `.todo-form` / `.todo-hint` / `.todo-error` / `.todo-actions`，全部复用既有令牌，含 ≤620px 收窄。 |
| `tests/test_prod13_todos.py` | 新增 36 项离线用例（下 §3）。 |
| `docs/design/desktop-notification-design.md` | §3 更正开关数量表述，新增 §8 登记第四类提醒的事件源与红线。 |

## 2. DoD 对照

| DoD | 结论 | 依据 |
|---|---|---|
| 待办支持 `due_at` 截止时间、负责人、内部备注（不发往平台）、超期筛选 | PASS | 侧表三字段 + `overdue` 服务端判定；`GET /todos?overdue=true` 与 UI 超期档均取服务端结果；内部备注在 outbox 载荷与消息详情中均不存在（离线用例 + 演示库直读双重证明） |
| 到期待办进入站内/桌面提醒事件源 | PASS | `/stats` 产出 `todo_due` 建议 → 站内通知中心「超期」条目 + 桌面第四类提醒；单一 WS 入口不变，未新增 WS 契约事件 |
| 新增离线单测 `tests/test_prod13_todos.py` ≥10 项，全量单测无回归 | PASS | 36 项（阈值 ≥10）；全量 546 项 OK、Harness 43 项 OK、前端 128/128 |

## 3. 离线用例分布（36 项）

| 用例组 | 项数 | 覆盖 |
|---|---|---|
| `PatchValidationTests` | 4 | 只接受三个契约字段、未知字段/空补丁/非对象拒绝；`due_at` 必须带时区并归一化 UTC；负责人/备注类型与长度上限；超期需同时满足 pending + 已过截止 |
| `ExtensionStoreTests` | 6 | 增量 upsert 保留未提交字段、显式 null 清除；`overdue_ids` 只列已过截止；`decorate` 补四字段且不改写入参；缺省扩展为空且不超期；`clear_all`；模块源码不含 `UPDATE messages` / `update_status` |
| `TodoHttpTests` | 15 | 列表回四字段；PATCH 不改 status/version/流转历史；超期筛选在 limit 之前生效；已处理不再超期但保留截止；负责人必须存在且启用（停用后 422）；非法载荷 422 / 不存在 404 / 非待办 422 / 未登录 401；**内部备注不进 outbox 载荷与消息详情**；`todo.update` 审计不含备注正文；`todo_due` 与 `pending_process` 并存；无截止/未到期不产建议；读 stats 不改状态；已处理退出提醒源；超期筛选下 summary 仍为全量口径 |
| `ContractAndWiringTests` | 8 | PATCH 路由/响应码/schema 登记；`overdue` 参数与 `TodoItem` 四字段；`UnifiedMessageBase` 未被污染；后端接线；前端 client/视图/提醒源接线；超期档服务端化；校验文案可达表单 |
| `FrontendLogicTests` | 2 | 三个前端纯逻辑测试文件实跑 `fail 0`；用例覆盖待办超期 key、去重与开关 |
| `MySQLTodoExtParityTests` | 1（跳过） | `UM_TEST_MYSQL_URL` 门控：真实 MySQL 下侧表建表/增量 upsert/超期查询与 SQLite 同结果 |

## 4. 命令与退出码

| 命令 | 退出码 | 结果 |
|---|---|---|
| python -m unittest tests.test_prod13_todos -v | 0 | 36 项（35 通过 + 1 跳过） |
| python -m unittest discover -s tests -p "test_*.py" | 0 | 546 用例 OK（11 跳过=MySQL/环境门） |
| python -m unittest discover -s .harness/scripts -p "test_*.py" | 0 | 43 用例 OK |
| node --test web/src/notify/center.test.js | 0 | 17/17 |
| node --test web/src/notify/desktop.test.js | 0 | 13/13 |
| node --test web/src/settings/center.test.js | 0 | 18/18 |
| node --test（前端 10 个纯逻辑测试文件） | 0 | 128/128 |
| npm run build（cwd=web） | 0 | 38 modules |
| npm run lint（cwd=web） | 0 | 无告警 |
| python .harness/scripts/check_web.py | 0 | 8/8 |
| python .harness/scripts/check_cl01.py --min-steps 7 --min-test-count 8 | 0 | 8/8（主闭环退出 0） |
| python .harness/scripts/check_prod_desktop_notify.py | 0 | 8/8（重绑后） |
| python .harness/scripts/check_enh_ui.py | 0 | 8/8（重绑后） |
| python .harness/scripts/harness.py validate | 0 | 结构校验通过 |
| python .harness/scripts/harness.py scan-secrets | 0 | 密钥扫描通过 |
| python .harness/scripts/harness.py ci | 0 | CI Harness 校验通过 |
| 隔离演示库 + headless Chrome/CDP 实机验证（`.runtime/p13_browser.mjs`，临时脚本） | 0 | 27/27 通过，10 张截图 |

## 5. 实机验证（隔离演示库 + MockTransport，真实鼠标/键盘）

播种 4 条演示消息后，用真实 CDP 鼠标点击与逐字符键盘事件操作，服务端真值一律由**独立 Node fetch**（不经浏览器）复核。

| # | 断言 | 结果 |
|---|---|---|
| 1 | 真实键盘输入账号口令登录进入控制台 | PASS |
| 2 | 待办中心四档筛选（全部/待处理/已处理/超期） | PASS |
| 3 | 待办卡片渲染 4 条 | PASS |
| 4 | 编辑表单含截止时间/负责人/内部备注与不外发提示 | PASS |
| 5 | 截止时间可用真实键盘逐段键入 | PASS（`2026-12-19T10:01`） |
| 6 | 负责人与内部备注真实键入成功 | PASS |
| 7 | 保存后表单关闭 | PASS |
| 8 | 前端确实发出 `PATCH /api/v1/todos/4` | PASS |
| 9 | PATCH 只提交三个契约字段且截止时间带时区 | PASS（`due_at=2026-12-19T02:01:00.000Z`） |
| 10 | 服务端待办已存三个字段 | PASS |
| 11 | 服务端判定该待办超期 | PASS（`overdue=true`） |
| 12 | 消息 status/version 未被待办字段改动 | PASS（`stored` / `1`） |
| 13 | 待办页确实请求服务端 `overdue=true` | PASS |
| 14 | 超期页与独立服务端查询结果一致且带超期标签 | PASS（界面 `[#4]` = 服务端 `[4]`） |
| 15 | 超期档计数为 1 | PASS |
| 16 | 卡片显示截止/负责人与内部备注 | PASS |
| 17 | 不存在负责人在 UI 可见报错且不关闭表单 | PASS（「assignee 必须是已启用的账号用户名」） |
| 18 | 服务端 stats 产出 `todo_due` 建议 | PASS |
| 19 | `todo_due` 与 `pending_process` 并存不互相顶掉 | PASS |
| 20 | 站内通知中心出现待办超期条目 | PASS（「超期 #4 待办已超期」） |
| 21 | 设置中心含待办超期开关（第四类） | PASS（新消息/失败/待回执/待办超期） |
| 22 | 回复受理返回 202 | PASS |
| 23 | 消息详情与出站载荷不含内部备注 | PASS |
| 24 | 回复后该待办不再产生 `todo_due` | PASS |
| 25 | 已处理待办 `overdue=false` 但保留截止时间与备注 | PASS |
| 26 | 390px 窄屏无横向溢出 | PASS |
| 27 | 浏览器控制台 0 报错 | PASS |

补充直读演示库（独立 sqlite 连接，非界面文案）：`outbox_events` 唯一一行的 `payload_json` 键为 `client_request_id / conversation_id / message_type / platform / platform_event_id / recipient / reply_to / text`，**不含内部备注**；`todo_extensions` 只有目标消息一行；`audit_log` 有 `todo.update` 记录且不含备注正文。

### 5.1 实机发现并已修复的两个真实缺口

首轮实机 24/27，三项失败中两项是产品缺口、一项是脚本漏点 Tab，均已修正后复跑 27/27：

1. **超期筛选只在已加载页内本地过滤**：`TodoCenter` 原来对 `props.todos` 本地 `filter`，超过一页（服务端默认 limit 50）的超期待办会被漏掉，新增的服务端 `overdue` 参数在 UI 上等于没用。改为 `App.vue` 的 `refresh` 并行多取一次 `listTodos("?overdue=true")`，超期档的列表与计数都用服务端结果，其余档仍是页内口径。
2. **校验失败原因显示不出来**：`client.js` 对所有非 401 失败一律抛「请求失败 422」，负责人不存在时用户看不到原因。改为优先透出服务端 `message`，解析失败才回落原文案；无测试或验证器 pin 过旧文案。
3. 脚本漏点「通知偏好」Tab 导致误判设置中心缺少第四类开关——产品本身正常，修正脚本后 PASS。

`datetime-local` 的键盘输入需按段导航：Chrome 年份段可容纳 6 位数字、不会在 4 位后自动跳段，必须在年后显式 `ArrowRight`，其余段满位自动前进。脚本逐段读回 `value` 校验，不用一次性数字串猜测。

## 6. 哈希绑定重绑与级联重验

PROD-13 改动了两个受保护任务的绑定交付物，按 LF 规范化重算 SHA-256 并重绑，未改动任何验证器、阈值或功能断言：

- **PROD-03**（绑定 design/module/test）：`desktop.js` 增第四类提醒、`desktop.test.js` 12→13 项、设计文档补 §8。证据 `.harness/evidence/PROD-03/desktop-notify.json` 的 `prefs` 更正为四个布尔开关，新增 `stats_reminders.todo_due`（明确 `ws_contract_event=false`），`test_cases` 13，命令输出重测；报告追加「PROD-13 重验登记」并登记新证据 SHA-256。
- **ENH-01**（绑定 12 份，其中 `styles`/`app`/`client` 变化）：证据 12 份哈希重算、8 条命令重测、`regression_current` 更新为 25 路由 / 546 单测 / 主闭环退出 0；`regression` 保留验收当时冻结的 17 路由 / 273 单测基线，两者不混淆。报告追加「PROD-13 重验登记」。

级联按既定五阶段执行（脚本 `.runtime/cascade_p13.py`，临时）：

| 阶段 | 内容 | 结果 |
|---|---|---|
| fail | 16 个绑定面任务诚实重验，`invalidate_dependents` 自动级联 | 6 项因 `validate` 报待重绑而失败、10 项直接通过；失败记录全部归档 |
| gates1 | G2–G7 重新归档为 FAILED | 6/6 归档 rc=1（如实失败） |
| validate | 结构校验转绿 | rc=0 |
| round2 | 自底向上重验 30 项（29 既有 + PROD-13） | 全部通过；`@G4` 排在 IM-07 之前、ENH-01 排在最后 |
| gates2 | G2–G7 重闭 | 6/6 通过（G4–G7 人工批准人：廖俊健） |

重绑过程中 PROD-03 / ENH-01 因「报告 SHA 与证据字节互为因果」各多跑一轮 `verify`：改动报告后首次 `verify` 必然因 `validate` 报待重绑而失败并归档当前哈希，第二次即通过。这是机制的正常表现，不是绕过失败门禁。

最终状态：**48/57 任务通过**；G0=3/3、G1=4/4、G2=6/6、G3=6/6、G4=4/4、G5=5/5、G6=4/4、G7=6/6、**G8=10/19**。G8 未闭（PROD-15/16/19 尚未实现，PROD-20…25 未就绪），未提前声称 Phase 8 完成。

## 7. 口径声明

- **实测**：命令退出码、用例数、路由数、构建产物、文件 SHA-256、实机 27 项与 10 张截图均为实跑/实算结果。服务端状态以独立 API 视角与演示库直读复核，不以界面文案代替真值。
- **边界**：实机验证在**隔离演示库 + MockTransport** 下完成，**未向任何真实企业或真实用户发送消息**，未读取真实凭据。播种只作用于本次验收的临时演示库 `.runtime/p13-demo.sqlite3`，真实库 `.runtime/unified.sqlite3` 未触碰。
- **离线单测 ≠ 真机实测**：36 项 Python 用例与 128 项前端纯逻辑用例是离线断言；桌面通知的真实弹窗呈现仍取决于浏览器/操作系统权限，本轮以站内通知中心条目 + 设置开关 + 权限降级断言覆盖，未声称观察到系统级弹窗。
- **超期判定唯一事实源在服务端**：前端不自造截止时间、不做本地倒计时（`center.js` 无 `new Date(` / `Date.now(`，已由 PROD-18 用例反向断言）。`todo.due` 是前端适配事件名，**不是 WS 契约事件**，`stream.js` 与 `docs/design/websocket-events.md` 未改动。
- **内部备注不外发**：只存侧表、只回待办视图；不进 outbox 载荷、不进消息详情、不写审计正文。
- **角色边界如实披露**：本任务 owner 为 Dev-Core（可写 `src/`、`tests/`、`scripts/`），但待办增强的用户可见部分必须落在 `web/`（Dev-FE 路径）。本轮沿用 PROD-14 的先例由同一执行者跨两侧实现，并在此显式披露；未静默扩大权限、未修改 `roles.json`。
- **契约变更依据**：ADR-0007 已批准「PROD-13 待办字段增量（due_at / 负责人 / 备注）与超期筛选」，本轮未新增 ADR、未超出该批准范围。
- 冻结断言更新：`tests/test_prod14_batch.py` 与 `tests/test_prod18_notifications.py` 的路由数 pin 24→25（注明 PROD-13 依据）；PROD-18 原「`center.js` 不得出现 due_at」的反向断言改为**更强**的正向断言（必须导出 `TODO_DUE_SUGGESTION_KIND` 且不得自造时间）；`settings/center.test.js` 开关行数 3→4；`desktop.test.js` 标签数 3→4 + 精确键列表。全部为精确 pin，未放宽。

## 8. 已知限制

- 待办仍是消息的派生聚合视图，不是独立表；`全部/待处理/已处理` 三档仍是服务端默认 limit 内的页内口径，只有超期档取全量服务端结果。待办分页属后续工作。
- 到期检测是**读时判定**（`/stats` 与 `/todos`），没有新增后台线程或定时推送；页面未打开时不会主动推送，与 PROD-03 的既有边界一致。
- 负责人只校验「已启用账号用户名」，不做团队/角色分派与转派流程。
- 内部备注无版本历史，只保留最后一次值与 `updated_by` / `updated_at`。
- 真实 MySQL 方言对照用例需 `UM_TEST_MYSQL_URL`，本轮未设置故跳过；侧表 DDL 已按 InnoDB/utf8mb4 写好，正式环境上线前需补跑该用例。