# 设计变更记录：已读/会话同步语义（PROD-04）

起草：RA-Agent（2026-12-14）。核实报告：docs/design/read-semantics-findings.md。

## 结论摘要

1. 钉钉/飞书均不支持「代替用户标记已读」；统一入口不声称消除平台未读。
2. 双平台支持机器人发出消息的已读回执查询（钉钉 readStatus 24h 窗口；飞书 read_users 7d 窗口 + message_read 事件），列为 PROD-01 回执主动查询候选信号，confirmed 附平台证据字段。
3. 状态语义固定：displayed=本入口已展示；replied=本系统发送成功；confirmed=平台证据或人工确认。
4. 实现缺口登记：processQueryKey/出站 message_id 未结构化留存、飞书已读事件未订阅，归 PROD-01 补齐。

## 影响范围

状态机语义说明、前端状态文案、决赛文档边界表述须与本报告一致；不新增状态、不改契约。

## 批准

状态：approved。批准：廖俊健（2026-12-14 深夜据对话确认记录，AI 未代拟）。