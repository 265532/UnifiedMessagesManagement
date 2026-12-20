# PROD-03 桌面通知设计（新消息 / 失败 / 待回执三类可配置提醒）

> 状态：2026-12-16 设计冻结并实施。依据 `docs/design/productization-optimization-plan.md` P1-3 与 `docs/design/websocket-events.md` 的 5 种事件类型；本文只描述前端浏览器行为，不改变后端契约、数据库结构与平台接入逻辑。

## 1. 目标与边界

统一入口目前要求值班人员盯着页面才能感知新消息。本次补上浏览器 Notification API 与标题角标未读计数，使新消息、发送失败、待回执三类事件在不切回页面的情况下可被感知。范围仅限前端 `web/src/notify/` 与 `web/src/App.vue` 的事件接线；不改 `contracts/`、不改 `connectors/`、不改 `src/runtime/`，也不新增后端接口或数据库字段。

必须如实声明的边界：本次验收是**离线单测 + 代码路径核实**，不是真机浏览器实测，也不等于向真实平台发送过任何消息。Notification API 的实际弹窗行为取决于浏览器、操作系统与站点权限设置，本设计不预断其在评委环境中的可用性；权限被拒绝或未授权时走降级路径，主闭环（接收→展示→处理→回复→状态回流）不得因此中断。

## 2. WS 事件到提醒类型的映射

前端 `web/src/api/stream.js` 的 `EVENT_TYPES` 是契约内 5 种事件：`message.created`、`message.status_changed`、`message.reply_accepted`、`message.send_failed`、`connection.ready`。桌面通知只消费其中三类，其余事件不产生提醒也不计入角标：

| WS 事件类型 | 提醒类型 | 默认开关 | 说明 |
| --- | --- | --- | --- |
| `message.created` | `new_message`（新消息） | 开 | 新消息入库并广播，计入未读角标 |
| `message.send_failed` | `send_failed`（失败） | 开 | 出站失败需要人工干预，提醒但不计入未读 |
| `message.status_changed` | `receipt_pending`（待回执） | 开 | 状态变化提示关注回执，不计入未读 |
| `message.reply_accepted` | 无 | — | 回复已被接受，属正常流转，不打扰 |
| `connection.ready` | 无 | — | 连接就绪，属连通性信号，不打扰 |

`message.status_changed` 会携带多种状态，本设计采用保守口径：只按事件类型产生可关闭的提醒，不解析 payload 里的具体状态值来猜测"是否已办结"，避免把设计稿未承诺的语义写进产品。事件来源统一为 `createStream` 的 `onEvent` 回调，通知逻辑不自行建立连接、不发起网络请求、不读取平台凭据。

## 3. 可配置开关与持久化

`DEFAULT_NOTIFY_PREFS` 与三类 WS 提醒一一对应（PROD-13 起追加 `todo_due`，见 §8）。设置面板在侧边栏按 `NOTIFY_LABELS` 渲染复选框，用户可按提醒类型独立开关；开关写入 `localStorage`（键名仅保存布尔值，不含任何凭据或个人信息），读取时对缺失/非法值回退到默认值。`notifyFromEvent(event, prefs)` 在处理事件前先查开关，被关闭的类型返回 `reason="disabled"` 且不调用通知、不计入角标。配置只影响本地浏览器，不上传服务端，也不改变其他值班人员的设置。

## 4. 权限三态与降级

浏览器 `Notification.permission` 有三种取值，处理如下：

- `"granted"`：调用 `new Notification(title, options)` 产生桌面提醒；若环境不提供构造器，则视为不可用并降级。
- `"default"`：不在 WS 事件回调里主动弹权限申请（浏览器要求用户手势），返回 `reason="permission_default"` 并降级；用户点击"启用桌面通知权限"按钮时才调用 `Notification.requestPermission()`。
- `"denied"`：权限被拒绝，返回 `degraded=true`、`notify_called=false`，不抛异常、不重试、不阻断事件后续入库与状态流转。

权限不可用时的**优雅降级**统一落到标题角标：新消息仍令未读计数加一并把 `document.title` 更新为 `(n) 统一消息管理`；用户切回"消息工作台"视图时清零并恢复标题。因此即使桌面通知完全不可用，未读提示仍然生效。角标是纯前端展示，不写服务端状态、不改动消息状态机。

## 5. 代码结构与可测性

- `web/src/notify/desktop.js`：纯逻辑模块（无顶层浏览器访问），导出 `DEFAULT_NOTIFY_PREFS`、`EVENT_TO_REMINDER`、`permissionOf`、`requestNotificationPermission`、`notifyFromEvent`、`updateBadge`、`createNotifyController`、`loadPrefs`、`savePrefs`。浏览器对象通过可选 `env` 注入，便于 `node --test` 离线运行。
- `web/src/notify/desktop.test.js`：`node --test` 离线用例，覆盖触发、开关、权限三态/降级、角标累加与清零、未知事件忽略；不发起网络调用、不连真实平台。
- `web/src/App.vue`：在 `startStream()` 的 `onEvent` 链路上调用 `notifyFromEvent`，并负责角标计数、视图切换清零与设置面板交互。

## 6. 验收口径（如实）

量化阈值由受保护验证器 `.harness/scripts/check_prod_desktop_notify.py` 判定（8 项，见其 docstring），`feature_list.json` 把验证器自身列为文件证据。验收命令包含 `node --test web/src/notify/desktop.test.js` 与全量 Python 单测，退出码登记在 `.harness/evidence/PROD-03/desktop-notify.json`；报告 `docs/testing/prod03-desktop-notify-report.md` 须区分「离线单测」「代码路径核实」与「真机浏览器实测」，不得把 Harness 自检或静态原型冒充产品闭环验证，也不得声明发生过真实发送。

## 7. 已知限制与后续

- 桌面通知依赖浏览器保持运行；页面完全关闭时无后台推送能力（未做 Service Worker / PWA，属 P5 可选扩展）。
- 未做通知点击跳转、声音、分组与免打扰时段；未做多用户/多端未读同步。
- 权限被拒后只能靠角标降级，不提供二次强提示，避免干扰值班。
- 真机浏览器弹窗效果、不同操作系统的角标呈现，需后续在演示环境人工复核；本次不以单测结果替代该项。

## 8. PROD-13 增量：待办超期第四类提醒（2026-12-20 重验登记）

PROD-13「待办增强」按 ADR-0007 已批准的契约增量落地后，本模块新增第四类可配置提醒 `todo_due`（待办超期），默认开。§1–§7 的三类 WS 提醒行为、权限三态、角标口径与降级路径全部不变。

| 提醒类型 | 事件源 | 默认开关 | 说明 |
| --- | --- | --- | --- |
| `todo_due`（待办超期） | `todo.due`（**前端适配事件，非 WS 契约事件**） | 开 | 由 `/api/v1/stats` 的 `suggestions[kind=todo_due]` 派生 |

口径与红线：

- **不新增 WS 契约事件**。`web/src/api/stream.js` 的 `EVENT_TYPES` 与 `docs/design/websocket-events.md` 保持 5 种不变；`todo.due` 只是 `App.vue` 把 stats 建议适配成 `notifyFromEvent` 入参的本地事件名，因此不出现在 stream 白名单里，也不会被 WS 通道投递。
- **超期判定在服务端**。`src/runtime/todo_ext.py` 用服务端时钟判断 `due_at` 已过且待办仍 `pending`，前端只读 `todo_due` 建议，不自造截止时间、不做本地倒计时。
- **去重**。`App.vue` 只对 `notifyCenter.syncStats()` 本次**新增**的 `source="todo"` 条目调用桌面通知，重复轮询同一条超期不再重复弹窗；站内通知中心把它归入既有「超期」分类，key 为 `todo_due:<message_id>`，与回执超期 `receipt_overdue:<message_id>` 区分。
- **降级不变**。`todo_due` 同样受权限三态约束：`denied`/`default` 时 `degraded=true`、不弹通知，站内通知与角标仍计数。
- 离线用例：`web/src/notify/desktop.test.js` 增至 13 项（新增「待办超期提醒可配置且权限拒绝时降级」），`NOTIFY_LABELS` 键数断言由 3 改为 4 并追加精确键列表；`web/src/settings/center.test.js` 的开关行数同步改为 4。阈值仍为 >= 8 项，未降低。
