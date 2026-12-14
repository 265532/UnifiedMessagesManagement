# PROD-01 验证报告：平台回执主动查询

结论：check_prod_receipt_query 8/8 通过；verify PROD-01 经 Owner 廖俊健 批准（--human-approved-by "廖俊健"）。双平台可用性为**真机实测**且最终**双 available**：2026-12-15 全链路复跑（Owner 手机入站触发 + 批准真实回复）钉钉单聊 batchSend errcode=0/三列表全空/新 processQueryKey → readStatus http=200/sendStatus=SUCCESS；飞书群 reply code=0 → read_users code=0。同日早先降级路径（钉钉过期键 400 invalid.processQueryKey 如实 unavailable）与首试失败均归档为历史，不冒充成功。批准留痕：Owner 2026-12-15「1.是。2.批准」批准真实发送；「批准push，确认签署」轮批准全链路复跑回复；探针 --approved-by "廖俊健" 落盘。

## 命令与退出码

| 命令 | 退出码 | 用例数 | 说明 |
| --- | --- | --- | --- |
| python -m unittest tests.test_receipt_query | 0 | 9 | 成功/失败/无权限三分支 + 降级 + 留存 |
| python -m unittest discover -s tests | 0 | 235 | 全量回归无破坏 |
| python scripts/live_receipt_probe.py --approved-by "廖俊健"（首试） | 0 | 双平台 | 单聊主动发送路径失败（staffId.notExisted / open_id 缺失），如实归档 attempt1，不冒充成功 |
| python scripts/live_receipt_probe.py --approved-by "廖俊健"（降级路径） | 1 | 双平台 | 证据在输出阶段缺陷前已完整落盘；缺陷为 print 对 send=None 未防护，已修复；为避免超批准范围重复发送未重跑 |
| python scripts/live_full_rerun.py（全链路复跑，Owner 入站触发+批准回复） | 0 | 3 链路 | 群@/单聊入站→API 真实回复→replied；钉钉 readStatus SUCCESS、飞书 read_users code=0；双平台 available |
| python .harness/scripts/check_prod_receipt_query.py | 0 | 8 阈值 | 见下 |
| python .harness/scripts/harness.py verify PROD-01 --human-approved-by "廖俊健" | 0 | — | 通过证据归档 .harness/evidence/PROD-01/result.json |

## 环境

JJBOOK 本地真实 Windows（WIN-NMIL7TBQNOV），Python 3.12；真实测试企业凭据仅经本地 .env 读取；运行时服务 python -m src.runtime.serve --port 8000（钉钉 Stream + 飞书 WS 长连接已建立）；探针直连本仓库 Adapter + transports，无 Mock。

## 证据路径

- 可用性实测报告：docs/design/receipt-query-availability.md（2085 字符）
- 真机探针记录：.harness/evidence/PROD-01/live-probe-2026-12-15-success.json（全链路后新键查询）；历史：live-probe-2026-12-15.json（降级路径）、live-probe-2026-12-15-attempt1.json（首试失败）
- 全链路复跑记录：.harness/evidence/IM-04/adapter-live-run-2026-12-15-full.json、.harness/evidence/IM-03/adapter-live-run-2026-12-15-full.json
- 绑定证据：.harness/evidence/PROD-01/receipt-query.json
- 单测：tests/test_receipt_query.py
- 通道实现：src/runtime/receipt_query.py、src/runtime/transports.py、src/runtime/outbox.py、src/runtime/worker.py、connectors/*_adapter.py

## 阈值（8 项）

交付物 2/2；双平台实测 2/2（availability 二态 + live_probe 批准留痕，报告含 readStatus 与 read_users）；查询通道 2/2；结构化留存 2/2；三分支单测 2/2；降级不阻断 1/1；证据绑定 2/2（SHA-256 按落盘字节实算）；报告与红线 4/4（六字段、证据哈希登记、硬编码凭据 0、实测与批准口径）。

## 证据哈希登记

receipt-query.json SHA-256：9779ad5a92eef865331927de8b565d9110a04dd855591af75924b162762c399f

## 边界声明

飞书 message_read 事件订阅为后续可选（WS 可达性未真机核实）；群 webhook 回复无 processQueryKey 属平台语义如实登记；不以 unverified/文档冒充实测；双平台不支持代 mark 已读（PROD-04 结论）。历史降级路径与首试失败记录保留为历史归档，最终二态以全链路复跑实测为准。