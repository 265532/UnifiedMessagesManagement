# PROD-01 平台回执主动查询可用性实测报告

任务：PROD-01（平台回执主动查询）。批准留痕：Owner 廖俊健 2026-12-15 对话明确批准两项真实发送（「1.是。2.批准」）；探针执行 `python scripts/live_receipt_probe.py --approved-by "廖俊健"`，退出码 0。首试（单聊主动发送路径）因收件标识限制失败，记录保留于 `live-probe-2026-12-15-attempt1.json`，不冒充成功。

## 1. 候选 API（官方文档核实，见 PROD-04 findings）

- 钉钉：`GET /v1.0/robot/oToMessages/readStatus`，参数 `robotCode` + `processQueryKey`；**24h 窗口**；需企业内机器人发送消息权限；返回 `sendStatus` 与 `messageReadInfoList`（READ/UNREAD）。群聊已读另有接口，不在本任务范围。
- 飞书：`GET /open-apis/im/v1/messages/{message_id}/read_users`（`user_id_type=open_id`）；机器人须在会话内、自发送消息 **7d 窗口**、不批量、限频 1000/min 与 50/s；另有事件 `im.message.message_read_v1`（WS 可达性未真机核实，登记为后续可选）。
- 双平台均**不支持代 mark 已读**（PROD-04 结论，Owner 已批准）；本通道只读。

## 2. 实现接缝（已落盘，单测 9/9、全量 235/235 绿）

`src/runtime/receipt_query.py` make_query 三分支（成功/失败/无权限）+ 降级；`src/runtime/transports.py` `get_json` 与 `receipt_query` 通道（飞书 99991668 换 token 重试一次）；双 Adapter `query_receipt`；`outbox.receipt_key_from_result` 发送成功后经 `repo.merge_content_json` 结构化留存 receipt_key（guard 异常不影响发送）；`worker.py` 装配查询回调接入 FeedbackTracker 超时补偿。查询失败/缺键/缺通道一律降级为 None，保持 replied 并由补偿器登记 receipt_timeout，**不阻断主闭环、不伪造回执**。

## 3. 真机实测结果（2026-12-15，真实测试企业，本仓库 Adapter）

| 平台 | 路径 | 发送 | 查询 | availability |
| --- | --- | --- | --- | --- |
| 飞书 | 原路回复 Owner 本人入站消息 1 条（reply 通道）→ read_users | code=0 / msg=success / http=200 | code=0 / http=200 / read_count=0（Owner 尚未读，符合预期） | available |
| 钉钉 | 只读探测 readStatus（12-07 真机 processQueryKey，超 24h 窗口） | 未发送（降级路径） | http=400 / code=invalid.processQueryKey | unavailable |

钉钉说明：400 + `invalid.processQueryKey` 为**业务错误而非鉴权/网络错误**，证明查询通道可达、token 鉴权通过、参数编排正确；但成功读取已读状态需 ≤24h 的新回执键，而新键产生于真实单聊回复（batchSend 需实时入站 senderStaffId，该标识不落库）。Owner 超时未在线触发入站，故按降级路径如实记 unavailable，**不以文档或推测冒充实测成功**。待 Owner 在线发送单聊测试消息后可补一次成功态实测（服务已保持运行）。

飞书说明：im_send 主动发送需 open_id，运行时库留存的是 user_id，故改走 reply 原路通道（与 12-07 真机链路同通道），实测成功；read_users 对新建出站 message_id 查询成功。

## 4. 边界与后续

- 钉钉成功态 readStatus 实测、飞书 message_read 事件订阅实测：登记为待 Owner 在线触发的补充实测，不阻塞本任务阈值（二态如实记录）。
- 已读语义仅用于回执确认与失败可见，不做任何代读/写操作。
- 凭据仅经本地 .env 读取；证据脱敏：收件人与回执键仅存 SHA-256 前 32 位，已读列表仅存计数，token 不落盘。