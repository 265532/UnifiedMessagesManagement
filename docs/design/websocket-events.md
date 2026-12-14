# WebSocket 事件契约（已按运行时实现对齐）

> 地址：`/ws/v1`。认证方式复用登录会话 Cookie。
> **以运行时实现为准**（2026-12-14 CL-01，RA 按方案 v2 §2.3 默认方向「设计稿向代码对齐」执行）。
> 本文件描述 `src/runtime/hub.py` / `ingress.py` / `outbox.py` / `app.py` 实际广播的事件形态；
> 初赛设计稿中的富载荷字段（`schema_version` / `event_id` / `occurred_at` / `from_status` / `to_status` 等）
> 运行时未广播，保留为历史设计参考，不再作为验收口径。

## 1. 通用事件格式（运行时实际形态）

```json
{
  "type": "message.status_changed",
  "cursor": 12345,
  "data": { "message": { "message_id": 10482, "status": "confirmed", "version": 7 } }
}
```

| 字段 | 类型 | 说明 |
|---|---|---|
| `type` | string | 事件类型（见第 2 节） |
| `cursor` | integer | 全局单调递增游标，取 `message_status_history.id`，用于断线补拉 |
| `data` | object | 事件数据；消息类事件统一为 `{"message": <扁平消息行>}` |

`connection.ready` 的 `data` 为空对象，`cursor` 为连接建立时的当前游标。
流水线动画所需的 `from_status` / `to_status` 由前端从消息详情的 `status_history` 推导，不依赖富载荷。

## 2. 事件类型

| 事件类型 | 触发时机 | 核心数据 |
|---|---|---|
| `message.created` | 新消息入库（Ingress） | `data.message` |
| `message.status_changed` | 处理 / 发送成功 / 回执确认（app.py、OutboxSender） | `data.message` |
| `message.reply_accepted` | 回复受理 / 手动重试（app.py） | `data.message` |
| `message.send_failed` | 平台发送失败（OutboxSender） | `data.message`（含 `error_message`） |
| `connection.ready` | 连接建立（app.py） | `cursor`，`data` 为空 |

## 3. 断线恢复

前端保存最后收到的 `cursor`。每条新消息入库时必须至少写入一条初始状态历史，后续每次状态变化也写入新历史记录，因此 `message_status_history.id` 可以覆盖新建消息与状态变化两类事件。重连后先建立 WebSocket，再调用 `GET /api/v1/messages?cursor=<cursor>` 查询该游标之后有新建或状态变化的消息，并按 `cursor` 与推送事件去重。WebSocket 不可用时可降级为定时轮询，但不改变服务端状态机。

## 变更记录

| 日期 | 变更 | 依据 |
|---|---|---|
| 2026-11-20 | 初赛设计稿：富载荷事件格式（`schema_version` / `event_id` / `occurred_at` / `from_status` / `to_status` / `error` / `retryable`） | G2 冻结设计稿 |
| 2026-12-09 | QA-03 走查发现实际广播为 `{type, cursor, data:{message}}`，与设计稿不一致（缺口②），待 RA 裁决 | `docs/testing/e2e-walkthrough.md` 第 6 节 |
| 2026-12-14 | **设计稿向代码对齐**：本文件改为描述运行时实际形态，标注「以运行时实现为准」；富载荷字段降级为历史设计参考。仅 QA-03 一个任务级联（方案 v2 预算内） | CL-01 方案 v2 §2.3（Owner 批准的默认方向）；QA-03 缺口②闭合 |