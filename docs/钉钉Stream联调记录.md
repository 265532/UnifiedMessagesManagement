# 钉钉 Stream SDK 真实建连记录（2026-11-30）

## 目的与范围

验证用 `clientId + clientSecret`（钉钉开放平台的 `AppKey` / `AppSecret`）初始化 Stream SDK 后，能否真实连上钉钉网关。

**范围只包含**：凭证校验、获取网关地址、建立 WebSocket 长连接、监听机器人消息。
**不包含**：向任何真人/群发送消息；修改仓库代码或 `.env`；把凭证写入日志或仓库。

## 环境

| 项 | 值 |
|---|---|
| Python | 3.13.14（Windows） |
| SDK | `dingtalk-stream` 0.24.3 |
| 安装方式 | 系统临时目录独立虚拟环境 `/tmp/umm-stream-test/venv`，未改系统 Python |
| 凭证来源 | `docs/多平台连接器-信息.txt`（当前为未跟踪文件） |
| 使用的字段 | 仅 `AppKey`、`AppSecret`；其余字段未使用 |
| 测试脚本 | `/tmp/umm-stream-test/stream_test.py`（不在仓库内） |

## 执行与结果

| 检查点 | 结果 | 说明 |
|---|---|---|
| 凭证读取 | 通过 | 运行时从文件读取，值未输出到终端或日志 |
| `get_access_token()` | 通过 | 钉钉接受了这套 clientId/clientSecret，返回非空 token（值未输出） |
| 获取网关地址 | 通过 | SDK 请求 `https://api.dingtalk.com/v1.0/gateway/connections/open` 成功，拿到 `wss://wss-open-connection-union.dingtalk.com:443/connect`；返回的临时 ticket 已脱敏 |
| WebSocket 建连 | 通过 | SDK 类型 `ClientConnection`，内部状态 `State.OPEN`，无 `connection_exc` |
| 连接错误 | 无 | `start_forever()` 未抛出异常，`FINAL_ERROR: none` |
| 消息接收 | 未触发 | 测试期间没有真人在钉钉侧向机器人发消息；脚本只注册了监听回调 |
| 消息发送 | 未执行 | 明确不向真人发消息，未调用任何发送/回复接口 |

## 结论

SDK 集成路径可用：`Credential(app_key, app_secret)` → `DingTalkStreamClient` → `register_callback_handler(ChatbotMessage.TOPIC, ...)` → `start_forever()` 能够完成凭证校验并真实建立到钉钉网关的 WebSocket 长连接。

**边界**：本次证明的是"平台链接已通"，不等于"真人消息收发闭环已验证"。要验证闭环，还需要真人在钉钉单聊里给机器人发一条消息并观察回调落地，或在取得批准后向指定测试账号发一条消息。

## 真人消息入站验证（2026-11-30 09:50）

在监听窗口运行期间，用户本人在钉钉里给机器人发单聊消息，SDK 实时收到并回调。原始日志只存在系统临时目录，下表只保留脱敏后的元数据。

| 到达时间 | msgId（截断显示） | conversationType | 内容 |
|---|---|---|---|
| 09:50:41 | `msgT5e16/soVg0...` | 1（单聊） | 你好 |
| 09:50:49 | `msgPfCjKDm9eA...` | 1（单聊） | 确认 |
| 09:50:58 | `msgcINLwXyaoU...` | 1（单聊） | 确认 |
| 09:50:58 | `msguboLzqmuWc...` | 1（单聊） | 确认 |
| 09:50:58 | `msgtCgfyYSA4m...` | 1（单聊） | 确认 |
| 09:50:59 | `msgrcIxPWF5Ng...` | 1（单聊） | 确认 |

- 共收到 6 条，msgId 各不相同，说明是多次真实发送，**不是 SDK 重复投递**。
- 发送方为测试账号本人；回调里的加密 `senderId` 已脱敏，不写入仓库。
- 结论：闭环的「平台 → 系统」一段已用真人消息验证通过。本次仍未执行「系统 → 平台」的发送动作。

## 关键词触发自动回复验证（2026-11-30 10:31）

规则：真人发「你好」时，机器人回复「你好呀，我是多平台智能连接机器人」；其他消息只记录、不回复。

- 原路回复通道：Stream 回调中的 `sessionWebhook`，通过 SDK `reply_text()` 回到同一个单聊会话；不查通讯录、不群发、不向其他人发消息。
- 10:31:49 收到用户单聊消息 `你好`（`conversationType=1`，msgId 已脱敏）。
- 10:31:51 自动回复发出，钉钉返回 `{"errcode": 0, "errmsg": "ok"}`。
- 收到触发消息数 1，发出回复数 1，未见重复投递或重复回复。
- 结论：闭环的「真人发消息 → 系统识别 → 平台原路回复」已真实跑通。

> 第一次监听窗口（10:21:05–10:31:05）未收到任何消息，未触发回复；重开窗口后才收到并回复。测试依赖监听进程在线，Stream 不补发离线期间的消息。

## 限制与安全提醒

- `docs/多平台连接器-信息.txt` 目前是**未跟踪文件**，里面有可用的 `AppSecret` 等凭证。**不要 `git add` / 提交**；测试完成后建议轮换这些密钥。
- SDK 日志里会出现一次性 ticket（短效），已在本记录中脱敏；原始日志只在系统临时目录，未进仓库。
- `netstat` 按 PID 过滤没有匹配到 443 的 ESTABLISHED 行（进程启动方式可能导致匹配偏差），但 SDK 自身报告 `State.OPEN` 且无异常，这是连接成功的直接判据。
- 本测试未改动 demo 源码、Harness 状态或任何平台配置。

## 复现方式

```bash
python -m venv /tmp/umm-stream-test/venv
/tmp/umm-stream-test/venv/Scripts/python -m pip install "dingtalk-stream>=0.24.0"
/tmp/umm-stream-test/venv/Scripts/python -u /tmp/umm-stream-test/stream_test.py
```

脚本只读取凭证文件中的 `AppKey` / `AppSecret`，不打印密钥、不发送消息，运行约 15 秒后自动退出。
