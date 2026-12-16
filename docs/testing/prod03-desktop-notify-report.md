# PROD-03 桌面通知验证报告

- 命令：node --test web/src/notify/desktop.test.js；另有 validate / scan-secrets / 产品单测 / Harness 单测 / npm run build，逐条退出码见证据 JSON `commands`。
- 退出码：6 条命令全部 0；`check_prod_desktop_notify` 结果见文末。
- 用例数：12 个 `node --test` 用例全部通过（阈值 >= 8）；产品单测 248 项、Harness 单测 33 项同轮绿。
- 环境：本机 Windows / Python 3.13.14 / Node v22.23.4；纯逻辑模块以注入浏览器对象方式离线运行，未启动服务、未连平台。
- 证据路径：`.harness/evidence/PROD-03/desktop-notify.json`（本文件登记其 SHA-256）；设计文档 `docs/design/desktop-notification-design.md`、模块 `web/src/notify/desktop.js`、单测 `web/src/notify/desktop.test.js` 的 SHA-256 均登记于证据 JSON。
- 阈值：`.harness/scripts/check_prod_desktop_notify.py` 8 项量化阈值（交付物 / 三类可配置提醒 / WS 事件接线 / 标题角标未读计数 / 权限拒绝优雅降级 / 离线单测 / 证据绑定 / 报告与红线）。

## 口径声明

本次验收是**离线单测 + 代码路径核实**，不是真机浏览器实测，也不等于向平台做过真实发送；**未做真实发送**，未读取任何平台凭据。浏览器 Notification API 的实际弹窗与角标呈现仍需在演示环境人工复核，不得以本报告的 8/8 通过替代该项。权限 `default`/`denied` 时走标题角标降级，不阻断主闭环。

证据 JSON SHA-256：99e602728e6ae9abcab786f5b94e0f4715c955cbf937cf18a6b65c6e3b813f35

验证器实跑：`python .harness/scripts/check_prod_desktop_notify.py` 退出码 0，8/8 项通过。
