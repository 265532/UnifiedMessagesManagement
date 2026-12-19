# PROD-18 站内通知中心与未读计数验证报告

- 任务：PROD-18（站内通知中心与未读计数，Dev-FE，质量门 G8，human_required=false，依赖 PROD-07）
- 环境：JJBOOK 本机 Windows，Python 3.12.10、Node v24（Bash 内实测 v25.8.2）、无头 Chrome/CDP；隔离演示库 `.runtime/p18-demo.sqlite3`（MockTransport，不连真实平台），服务端口 8018
- 验证规则：`.harness/feature_list.json` PROD-18（`web/src/components/NotificationCenter.vue` 含 `通知中心` + `python -m unittest tests.test_prod18_notifications -v`）
- 契约增量：**零**。本轮不新增路由、不改 schema，路由仍 24 条；超期提醒复用既有只读 `GET /api/v1/stats`
- 需求依据：`docs/design/feature-completeness-and-innovation-proposal.md` F-11「桌面通知关了或没权限就完全看不到提醒」

## 1. 交付物

| 交付物 | 路径 |
|---|---|
| 四类提醒 / 去重 / 未读 / 已读持久化纯逻辑 | web/src/notify/center.js |
| 前端离线单测（15 项） | web/src/notify/center.test.js |
| 通知中心组件（分类 Tab + 列表 + 空态 + 全部已读） | web/src/components/NotificationCenter.vue |
| 顶栏铃铛接线（同一 WS 入口分流、点击跳回、退出清空） | web/src/App.vue |
| 样式（复用既有令牌 + ≤620px 收窄） | web/src/styles.css |
| Python 离线单测（21 项） | tests/test_prod18_notifications.py |
| ENH-01 证据重绑与重验登记 | .harness/evidence/ENH-01/enh-ui.json、docs/testing/enh01-ui-refactor-report.md |
| 本报告 | docs/testing/prod18-notifications-report.md |

## 2. DoD 对照

| DoD | 实现 | 判定 |
|---|---|---|
| 顶栏铃铛 + 未读数 + 通知列表（新消息/失败/超期/回执），与桌面通知共用 WS 事件源 | 铃铛 `.badge-n` 显示未读数；弹出层挂载 `NotificationCenter`，四类分类 Tab 各带计数；`center.js` 直接 `import { EVENT_TO_REMINDER } from "./desktop.js"`，与桌面通知共用同一张映射表；`App.vue` 只有一处 `createStream(`，`upsertFromEvent → handleNotifyEvent` 内同时调用 `notifyFromEvent`（桌面）与 `notifyCenter.onEvent`（站内） | PASS |
| 点击通知跳回对应消息；已读状态本地持久化 | `openNotification` 先 `markRead(item.key)` 再 `selectMessage(item.messageId)`（reducer 的 `select` 切到 reply 视图并补拉详情）；已读键集合写 `localStorage["umm.notify.read"]`，上限 400 键，脏数据/存储不可用均降级为空集不抛错 | PASS |
| 新增离线单测 tests/test_prod18_notifications.py ≥10 项，npm run build 通过 | 实测 21 项全部通过；`npm run build` 退出 0（38 modules）；全量产品单测 510 项 OK（10 跳过=MySQL 环境门），Harness 单测 43 项 OK，前端 10 个纯逻辑文件 125/125 | PASS |

## 3. 四类提醒的口径（本轮明确）

| 类别 | 事件源 | 触发条件 |
|---|---|---|
| 新消息 | WS `message.created` | 新消息入库（Ingress 真实广播） |
| 失败 | WS `message.send_failed` | 平台发送失败（OutboxSender 真实广播） |
| 回执 | WS `message.status_changed` | **仅** `status ∈ {replied, confirmed}`；其余流转不刷通知，避免每次状态变化都产生噪音 |
| 超期 | 只读 `GET /api/v1/stats` 的 `suggestions` | **仅** `kind == "receipt_follow_up"`，即服务端判定的 `replied` + `receipt_timeout` |

- **超期不自造截止时间**：消息 schema 没有回执截止字段，PROD-13（待办 `due_at`）尚未实现，因此超期只认服务端 `src/runtime/stats.py` 已有的 `receipt_follow_up` 规则。本轮用真实 store + `FeedbackTracker.compensate_timeout` 产出 `receipt_timeout` 失败记录，再由 HTTP `/stats` 复核前端读到的字段，四项 Python 用例守住「未超时不产生超期」「回执确认后超期消失」「其他建议类别不混入」。
- **站内通道不看桌面开关与权限**：`center.js` 不引用 `permissionOf` / `Notification.permission` / `requestPermission` / `notifyPrefs`，桌面通知三类全关且 `Notification.permission=default` 时站内仍然计数（实机第 3、8 项）。
- **事件驱动，历史消息不追认为新消息**：通知条目只由本次会话收到的 WS 事件与服务端超期建议构成。首屏未读 = 超期建议数；不把库里已有消息重新计为未读，避免每次刷新都把全部历史重算一遍。
- **条目不持久化，已读持久化**：条目随会话存活（刷新后由新的 WS 事件与超期建议重建），已读键集合落 `localStorage`，因此刷新后同一条通知不会重复提醒。历史消息本身仍可在消息流 / 异常与恢复 / 状态回流视图查到，信息不丢失。
- **去重键**：WS 条目用 `kind:message_id:cursor`（cursor 取 `message_status_history.id`，全局单调），超期条目用 `receipt_overdue:message_id`。同键视为同一条，重复事件与重复统计只保留首次位置，不重排、不重复计未读；条目上限 100。
- **退出登录清空**：`notifyCenter.reset()` 同时清条目与已读键，避免跨账号串读。

## 4. 命令与退出码（全部实跑）

| 命令 | 退出码 | 结果 |
|---|---|---|
| python -m unittest tests.test_prod18_notifications -v（Python 3.12.10） | 0 | 21 用例 OK |
| node --test web/src/notify/center.test.js | 0 | 15/15 通过 |
| node --test（前端 10 个纯逻辑测试文件） | 0 | 125/125 通过 |
| python -m unittest discover -s tests -p "test_*.py" | 0 | 510 用例 OK（10 跳过=MySQL 环境门） |
| python -m unittest discover -s .harness/scripts -p "test_*.py" | 0 | 43 用例 OK |
| python .harness/scripts/check_web.py | 0 | 8/8 通过 |
| python .harness/scripts/check_enh_ui.py | 0 | 8/8 通过（重绑 styles/app 后） |
| python .harness/scripts/check_prod_desktop_notify.py | 0 | 8/8 通过（桌面通知语义未回归） |
| npm run build（cwd=web） | 0 | 构建成功（38 modules） |
| npm run lint（cwd=web） | 0 | 无告警 |
| 隔离演示库 + headless Chrome/CDP 实机验证（.runtime/p18_ui_verify.mjs，临时脚本） | 0 | 18/18 通过，10 张截图 |

前端纯逻辑单测分布：ai/provider 14、archive/filter 12、batch/select 13、notify/center 15、notify/desktop 12、ops/health 15、reply/templates 8、settings/center 18、ui/prefs 14、ui/time 4。

## 5. 实机验证 18 项（真实鼠标/键盘事件）

演示库播种 9 条消息：#1～#3 stored、#4 displayed、#5～#6 send_failed、#7 replied（回执超时）、#8 confirmed（归档视图）、#9 replied（回执超时）。服务端真值由独立 Node fetch（带登录 Cookie）核对，不只信 DOM。每轮从干净浏览器 profile 起步，上一轮的 localStorage 偏好与已读不影响本轮判定。

| # | 检查 | 实测 |
|---|---|---|
| 1 | 真实键鼠登录进入控制台 | 逐字符键盘事件输入账号口令后点击进入 |
| 2 | 首屏未读数等于服务端超期建议数 | badge=2、超期建议 2 条、活跃消息 9 条（历史消息不计未读） |
| 3 | 桌面通知未授权但站内未读仍可见 | `Notification.permission=default`，badge=2 |
| 4 | 铃铛打开通知中心弹出层 | 标题「通知中心 · 2 条未读」 |
| 5 | 四类提醒分类齐全 | Tab = 全部 2 / 新消息 0 / 失败 0 / 超期 2 / 回执 0 |
| 6 | 超期通知与服务端统计真值一致 | UI `[7,9]` == API `[7,9]` |
| 7 | 超期筛选只列超期条目 | 筛选后 2 条，全部为超期 |
| 8 | 桌面通知全关时站内仍 +1 未读 | prefs 三项全 false；注入 #10 后 badge 2→3 |
| 9 | 回复受理产生回执通知且服务端已 replied | 回复 HTTP 202；API status=`replied`；badge 3→4 |
| 10 | 发送失败产生失败通知且服务端 send_failed | #11 回复含失败标记，API status=`send_failed`，失败通知出现 |
| 11 | 点击通知跳回对应消息并关闭弹出层 | 会话面板出现 `#11`，弹出层关闭 |
| 12 | 点击即已读且未读减一并持久化 | badge 6→5；`umm.notify.read` 含 `send_failed:11:*` |
| 13 | 全部已读清零未读与标题角标 | badge=0、无未读圆点、`document.title` 回到「统一消息管理」、「全部已读」按钮置灰 |
| 14 | 刷新后已读状态保持且未读不重复计数 | badge=0，已读键集合与刷新前逐字节一致 |
| 15 | 窄屏弹出层不横向溢出 | 1000px：溢出 0、宽 340；620px：溢出 0、left=198 right=538 ≤ 620 |
| 16 | 退出登录清空已读集合 | `umm.notify.read` = `[]` |
| 17 | 前端未新增任何写路径 | 全程非 GET 的 `/api/v1/` 仅 `auth/login`、`auth/logout`、`messages/batch`（均为既有已批准端点） |
| 18 | 零意外控制台报错 | 控制台错误集合为空 |

## 6. 口径声明

- **实测**：命令退出码、用例数、构建产物、实机 18 项与 10 张截图均为实跑结果；服务端状态以独立 API 视角复核，不以界面文案代替真值。
- **边界**：实机验证在**隔离演示库 + MockTransport** 下完成，**未向任何真实企业或真实用户发送消息**，未读取真实凭据。播种只作用于本次验收的临时演示库，真实库 `.runtime/unified.sqlite3` 未触碰。
- **事件产生方式**：铃铛开合、分类筛选、点击跳回、全部已读、刷新、退出登录均为真实键鼠事件；用于产生服务端事件的注入 / 处理 / 回复由带登录 Cookie 的独立 Node fetch 触发，走真实 ingress 与 outbox 管线，再由浏览器观察 WS 回流。失败分支由临时验证服务对含「【失败演示】」的回复返回错误码触发，是真实 `send_failed` 状态流转，不是前端伪造。
- **未做**：未做真实平台联调；未做真实桌面通知弹窗验证（无头环境 `Notification.permission=default`，本轮只验证「未授权时站内仍可用」这一降级方向）；通知条目不做跨会话持久化（见 §3）。
- **本轮发现并澄清的两处事实（不是产品缺陷，是验证脚本的错误预期）**：
  1. 首屏曾期望「未读 = 全部历史消息数」。实测为 0 条新消息通知：`stream.js` 的补拉把消息放在 `data` 上且列表项不含 `cursor`，`dedupeByCursor` 会全部过滤，补拉帧实际不产生事件；`docs/design/websocket-events.md` 也明确消息类事件统一为 `data.message`。据此确认通知中心为**事件驱动**，并改正脚本预期，未为此改动 `stream.js`（该文件受 ENH-01 哈希绑定）。
  2. 回复端点返回 **202 Accepted**（PROD-07 受理语义），脚本原断言 200 属笔误，已改正。
- 级联：改动 `web/src/App.vue`、`web/src/styles.css` 触发 13 项已通过任务重验（IM-05、IM-06、CL-01、DP-01、QA-03、DP-02、QA-04、IM-07、CL-02、DP-03、CL-03、CL-04、ENH-01），G3～G6 先失败归档再重闭；ENH-01 证据重绑 `styles`/`app` 两个哈希并重跑 8 条已登记命令。PROD-03 的 `verification.files` 未绑定 `App.vue`，其验证器只要求 `App.vue` 仍含 `notifyFromEvent` 与 `createStream`，本轮二者均保留，`check_prod_desktop_notify.py` 8/8 无回归。详见 `.harness/progress.md` 顶部交接。