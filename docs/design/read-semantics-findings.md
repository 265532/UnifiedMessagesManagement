# 已读/会话同步语义核实报告（PROD-04）

核实方法：官方文档核实（钉钉开放平台、飞书开放平台，核实时点 2026-12-14）+ 代码路径核实（connectors/dingtalk_adapter.py、connectors/feishu_adapter.py、src/runtime/outbox.py、src/runtime/ingress.py）。**本报告未真机实测**，文档结论不等于真机行为；真机核实须 Owner 另行批准真实发送后以证据归档。文档来源见附录。

## 钉钉

**回复后平台侧行为**：机器人回复经 batchSend（单聊）/ groupMessages（群聊）进入会话；平台侧会话未读的消除取决于用户打开会话的客户端行为，机器人回复不会代用户消除未读，官方文档未提供「代用户标记已读」的写接口。

**已读回执能力（机器人发出消息）**：官方文档核实存在 GET `https://api.dingtalk.com/v1.0/robot/oToMessages/readStatus`（批量查询人与机器人会话机器人消息是否已读），参数 robotCode + processQueryKey，**发送后 24 小时内可查**，超期不可查；权限要求「企业内机器人发送消息权限」；响应 sendStatus（SUCCESS/RECALLED/PROCESSING）+ messageReadInfoList（userId、readStatus=READ/UNREAD）。群聊另有「查询企业机器人群聊消息用户已读状态」接口，人与人会话另有 POST `/v1.0/robot/privateChatMessages/query` 已读列表。文档明确「机器人单聊消息端上没有已读提示」，即已读信息只能经 API 查询。

**代码核实**：connectors/dingtalk_adapter.py 的 send() 返回含完整平台响应（result["response"]），processQueryKey 仅经 outbox.describe_dingtalk 进入状态描述文本，**未作为结构化字段留存**；全仓（connectors/、src/runtime/、src/core/）无 readStatus/read_users 调用。

**边界（如实登记）**：代 mark 已读不支持；已读回执查询支持但受 24 小时窗口与权限约束；processQueryKey 结构化留存缺失属实现缺口（PROD-01 补齐），不是平台能力缺失。统一入口 displayed 态仅代表本入口已展示，不代表平台侧用户已读。

## 飞书

**回复后平台侧行为**：回复经 im/v1/messages/{message_id}/reply 原路回到会话；未读消除同样取决于用户客户端行为，官方文档未提供代用户标记已读的写接口。

**已读回执能力（机器人发出消息）**：官方文档核实存在 GET `/open-apis/im/v1/messages/:message_id/read_users`（以发送者身份查询消息已读信息），约束：应用须开启机器人能力、机器人须仍在该会话内、**仅可查本机器人自己发送且不超过 7 天的消息**、单条查询不支持批量、限流 1000 次/分钟且 50 次/秒；权限 im:message 等任一。另有事件 `im.message.message_read_v1`（用户阅读机器人单聊消息后触发），须事件订阅；本项目飞书走 lark-oapi WS 长连接，该事件能否经 WS 收到**须真机核实，不预断**。

**代码核实**：connectors/feishu_adapter.py 仅 normalize/build_send_payload/send（reply 原路回复），出站 message_id 仅经 outbox.describe_feishu 进入状态描述文本，未结构化留存；无 read_users 调用、无 message_read 事件订阅。

**边界（如实登记）**：代 mark 已读不支持；已读回执查询与已读事件支持但受 7 天窗口、会话在群约束与权限范围约束；结构化留存与事件订阅缺失属实现缺口（PROD-01 评估补齐）。

## 结论

1. 双平台均**不支持「代替用户标记已读」**；统一入口不声称能消除平台未读。
2. 双平台均支持**机器人发出消息的已读回执查询**（钉钉 24h/processQueryKey；飞书 7d/read_users + message_read 事件），作为 PROD-01 回执主动查询的候选信号，confirmed 须附平台证据字段。
3. 统一入口语义：displayed=本入口已展示；replied=本系统已发送成功；confirmed=平台证据或人工确认，三态不混用。
4. 实现缺口如实登记：processQueryKey/出站 message_id 未结构化留存、飞书已读事件未订阅；均为 PROD-01 范围，不在本任务静默扩权。

## 附录：核实清单与限制

文档来源：钉钉开放平台「批量查询人与机器人会话机器人消息是否已读」（open.dingtalk.com/document/development/chatbot-batch-query-the-read-status-of-messages，更新于 2026-06-05）、「机器人发送、查询和撤回单聊消息」；飞书开放平台「查询消息已读信息」（open.larkoffice.com/document/server-docs/im-v1/message/read_users，更新于 2026-04-09）、「消息已读事件 im.message.message_read_v1」。代码路径：connectors/dingtalk_adapter.py send()、connectors/feishu_adapter.py send()、src/runtime/outbox.py describe_dingtalk/describe_feishu。限制：文档版本以核实时点为准，平台改版须复核；权限以测试企业实际授权为准；本报告不构成真机行为证明。后续动作：PROD-01 优先实测飞书 read_users 与钉钉 readStatus 两通道权限与返回结构，不可用或无权限如实登记并降级人工确认；结论经 Owner 批准后写入设计变更记录。