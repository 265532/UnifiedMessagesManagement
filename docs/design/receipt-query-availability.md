# PROD-01 平台回执主动查询可用性实测报告

任务：PROD-01（平台回执主动查询）。批准留痕：Owner 廖俊健 2026-12-15 对话明确批准两项真实发送（「1.是。2.批准」）；探针执行 `python scripts/live_receipt_probe.py --approved-by "廖俊健"`，退出码 0。首试（单聊主动发送路径）因收件标识限制失败，记录保留于 `live-probe-2026-12-15-attempt1.json`，不冒充成功。

## 1. 候选 API（官方文档核实，见 PROD-04 findings）

- 钉钉：`GET /v1.0/robot/oToMessages/readStatus`，参数 `robotCode` + `processQueryKey`；**24h 窗口**；需企业内机器人发送消息权限；返回 `sendStatus` 与 `messageReadInfoList`（READ/UNREAD）。群聊已读另有接口，不在本任务范围。
- 飞书：`GET /open-apis/im/v1/messages/{message_id}/read_users`（`user_id_type=open_id`）；机器人须在会话内、自发送消息 **7d 窗口**、不批量、限频 1000/min 与 50/s；另有事件 `im.message.message_read_v1`（WS 可达性未真机核实，登记为后续可选）。
- 双平台均**不支持代 mark 已读**（PROD-04 结论，Owner 已批准）；本通道只读。

## 2. 实现接缝（已落盘，单测 9/9、全量 235/235 绿）

`src/runtime/receipt_query.py` make_query 三分支（成功/失败/无权限）+ 降级；`src/runtime/transports.py` `get_json` 与 `receipt_query` 通道（飞书 99991668 换 token 重试一次）；双 Adapter `query_receipt`；`outbox.receipt_key_from_result` 发送成功后经 `repo.merge_content_json` 结构化留存 receipt_key（guard 异常不影响发送）；`worker.py` 装配查询回调接入 FeedbackTracker 超时补偿。查询失败/缺键/缺通道一律降级为 None，保持 replied 并由补偿器登记 receipt_timeout，**不阻断主闭环、不伪造回执**。

## 3. 真机实测结果（2026-12-15，真实测试企业，本仓库 Adapter）

**全链路复跑（Owner 手机入站触发 + 批准真实回复）**：飞书群@、钉钉群@、钉钉单聊三条测试消息经 ingress/normalize 入库 → 统一入口 API 真实回复 → 平台回执 → 只读回执查询。

| 平台 | 路径 | 发送 | 查询 | availability |
| --- | --- | --- | --- | --- |
| 钉钉 | 单聊入站 → batchSend 回复（errcode=0、三接收者列表全空、新 processQueryKey）→ readStatus | errcode=0 / http=200 | http=200 / sendStatus=SUCCESS / unread=1（Owner 尚未读，符合预期） | available |
| 钉钉 | 群@入站 → sessionWebhook 原路回复 | errcode=0 / http=200 | 群 webhook 无 processQueryKey，不在单聊 readStatus 范围 | 发送成功（查询不适用） |
| 飞书 | 群@入站 → reply 原路回复 → read_users | code=0 / msg=success / http=200 | code=0 / http=200 / read_count=0 | available |

**降级路径历史（同日早先，Owner 未在线时）**：飞书原路回复 Owner 旧单聊消息 + read_users code=0 → available；钉钉以 12-07 过期 processQueryKey 只读探测 readStatus → http=400 / invalid.processQueryKey → 当时如实 unavailable（业务错误而非鉴权错误）。全链路复跑已取得 ≤24h 新键并实测成功，**最终二态：双平台 available**。首试单聊主动发送失败（staffId.notExisted / open_id 缺失）归档 attempt1，不冒充成功。

## 4. 边界与后续

- 飞书 message_read 事件订阅实测：登记为后续可选（WS 可达性未真机核实），不阻塞本任务。
- 群聊已读查询（钉钉另有接口）不在本任务范围；群 webhook 回复无 processQueryKey 属平台语义，如实登记。
- 已读语义仅用于回执确认与失败可见，不做任何代读/写操作。
- 凭据仅经本地 .env 读取；证据脱敏：收件人与回执键仅存 SHA-256 前 32 位，已读列表仅存计数，token 不落盘。
- 全链路复跑脚本 scripts/live_full_rerun.py（幂等跳过已处理态、乐观锁 version、client_request_id 幂等）；探针 scripts/live_receipt_probe.py。