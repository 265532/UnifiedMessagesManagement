# PROD-03 桌面通知验证报告

- 命令：node --test web/src/notify/desktop.test.js；另有 validate / scan-secrets / 产品单测 / Harness 单测 / npm run build，逐条退出码见证据 JSON `commands`。
- 退出码：6 条命令全部 0；`check_prod_desktop_notify` 结果见文末。
- 用例数：12 个 `node --test` 用例全部通过（阈值 >= 8）；产品单测 248 项、Harness 单测 33 项同轮绿。（以上为 PROD-03 验收当时的快照；PROD-13 重验后为 13 项，见文末重验登记。）
- 环境：本机 Windows / Python 3.13.14 / Node v22.23.4；纯逻辑模块以注入浏览器对象方式离线运行，未启动服务、未连平台。
- 证据路径：`.harness/evidence/PROD-03/desktop-notify.json`（本文件登记其 SHA-256）；设计文档 `docs/design/desktop-notification-design.md`、模块 `web/src/notify/desktop.js`、单测 `web/src/notify/desktop.test.js` 的 SHA-256 均登记于证据 JSON。
- 阈值：`.harness/scripts/check_prod_desktop_notify.py` 8 项量化阈值（交付物 / 三类可配置提醒 / WS 事件接线 / 标题角标未读计数 / 权限拒绝优雅降级 / 离线单测 / 证据绑定 / 报告与红线）。

## 口径声明

本次验收是**离线单测 + 代码路径核实**，不是真机浏览器实测，也不等于向平台做过真实发送；**未做真实发送**，未读取任何平台凭据。浏览器 Notification API 的实际弹窗与角标呈现仍需在演示环境人工复核，不得以本报告的 8/8 通过替代该项。权限 `default`/`denied` 时走标题角标降级，不阻断主闭环。

证据 JSON SHA-256：99e602728e6ae9abcab786f5b94e0f4715c955cbf937cf18a6b65c6e3b813f35

验证器实跑：`python .harness/scripts/check_prod_desktop_notify.py` 退出码 0，8/8 项通过。

## PROD-13 重验登记（2026-12-20）

PROD-13「待办增强（截止 / 提醒 / 备注 / 指派）」按 ADR-0007 已批准的待办字段增量落地，改动了本任务绑定的三份交付物：

- `web/src/notify/desktop.js`：`DEFAULT_NOTIFY_PREFS` / `NOTIFY_LABELS` 新增第四类 `todo_due`（待办超期，默认开），`EVENT_TO_REMINDER` 新增 `"todo.due": "todo_due"`。
- `web/src/notify/desktop.test.js`：12 → **13** 项；`NOTIFY_LABELS` 键数断言由 3 改为 4 并追加精确键列表 `["new_message","send_failed","receipt_pending","todo_due"]`；新增「待办超期提醒可配置且权限拒绝时降级」（granted 弹窗标题/正文、开关关闭返回 `disabled`、`denied` 走 `degraded`）。阈值仍为 >= 8 项，未降低。
- `docs/design/desktop-notification-design.md`：§3 的「三个布尔键 / 三个复选框」改为按 `NOTIFY_LABELS` 渲染，新增 §8 说明第四类提醒的事件源与红线。

**事件源口径（如实）**：`todo.due` 是 `App.vue` 把 `GET /api/v1/stats` 的 `suggestions[kind=todo_due]` 适配成的**本地事件名，不是 WS 契约事件**。`web/src/api/stream.js` 的 `EVENT_TYPES` 与 `docs/design/websocket-events.md` 仍是契约 5 种，未新增；超期判定在服务端 `src/runtime/todo_ext.py`（`due_at` 已过且待办仍 `pending`），前端不自造截止时间。桌面提醒只对 `notifyCenter.syncStats()` 本次新增的 `source="todo"` 条目触发，重复轮询不重复弹窗。

未改动：三类 WS 提醒的触发/开关/角标语义、权限三态与 `requestPermission` 手势约束、`denied`/`default` 的角标降级路径、受保护验证器与其八项阈值。

本轮实测（Python 3.12.10 / Node v24.22.1）：

| 命令 | 退出码 | 结果 |
|---|---|---|
| node --test web/src/notify/desktop.test.js | 0 | 13/13 通过（阈值 >= 8） |
| python -m unittest discover -s tests -p "test_*.py" | 0 | 546 用例 OK（11 跳过=MySQL/环境门） |
| python -m unittest discover -s .harness/scripts -p "test_*.py" | 0 | 43 用例 OK |
| node --test（前端 10 个纯逻辑测试文件） | 0 | 128/128 通过 |
| npm run build（cwd=web） | 0 | 构建成功（38 modules） |
| python .harness/scripts/check_prod_desktop_notify.py | 0 | 8/8 项通过 |

口径声明不变：本次仍是**离线单测 + 代码路径核实**，不是真机浏览器弹窗实测，**未做真实发送**、未读取任何平台凭据。待办超期提醒的真机弹窗呈现另由 PROD-13 报告在隔离演示环境登记。

证据 JSON SHA-256（LF 规范化，PROD-13 重绑后）：`ef88cd3cef27a4ee2599804d4cf8864f3ad03bd4b0ef8e7ed7e4848a54e7dbb6`
