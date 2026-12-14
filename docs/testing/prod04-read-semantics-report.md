# PROD-04 已读/会话同步语义核实核查报告

- 任务：PROD-04（RA-Agent，human_required=false；结论变更记录经 Owner 对话批准）
- 日期：2026-12-14
- 环境：JJBOOK 本机 Windows（PowerShell 7），Python 3.13.16；仓库 harness/bootstrap @ d151542 起笔
- 证据路径：.harness/evidence/PROD-04/read-semantics.json
- 证据 JSON SHA-256：`1b3f0f5c98e5c971f09518ea442692c96f5d228b7554680bca2b2001eb99bea0`

## 1. 命令与退出码（全部实跑）

| 命令 | 退出码 | 结果 |
|---|---|---|
| python .harness/scripts/harness.py validate | 0 | Harness 结构校验通过 |
| python .harness/scripts/harness.py scan-secrets | 0 | 密钥扫描通过 |
| python -m unittest discover -s tests | 0 | 226 项 OK |
| python -m unittest discover -s .harness/scripts | 0 | 33 项 OK |
| python .harness/scripts/check_prod_read_semantics.py | 0 | PASS 8/8（本报告落盘后复跑） |

用例数：产品单测 226、Harness 单测 33；验证器 8 项阈值；夹具自测 9/9（规则冻结阶段）。

## 2. 八项阈值与实测

| # | 阈值 | 实测 | 判定 |
|---|---|---|---|
| 1 | 核实报告 ≥1500 字符含 PROD-04；证据可解析 | 2744 字符；证据 JSON 可解析 | PASS |
| 2 | 钉钉/飞书独立章节各 ≥200 字符 | 双章节齐全且正文充足 | PASS |
| 3 | 官方文档核实 + 代码路径核实 + 未真机声明 | 文档来源 URL 登记；connectors/、src/runtime/outbox.py 路径核实；明确未真机实测 | PASS |
| 4 | 双平台 read_mark_supported 三态 + basis；含已读讨论 | 双平台 unsupported + basis；已读回执查询能力另登记 | PASS |
| 5 | 非 supported 如实登记边界 | 双平台边界与实现缺口如实登记 | PASS |
| 6 | 变更记录含 PROD-04/RA/Owner 批准 | 批准：廖俊健（2026-12-14 对话确认「批准写入」） | PASS |
| 7 | findings/change_record SHA-256 绑定；method/platforms 齐全 | 哈希按落盘字节实算一致 | PASS |
| 8 | 报告六字段 + 证据哈希 + 凭据 0 + 口径声明 | 本报告齐全；硬编码凭据 0 处 | PASS |

## 3. 口径声明（文档核实与真机）

- 本任务为**文档核实 + 代码路径核实**，**未真机实测**；文档结论不等于真机行为。真机核实（含飞书 message_read 事件经 WS 可达性、钉钉 readStatus 权限实测）须 Owner 另行批准真实发送后归档证据，归 PROD-01 实施范围。
- 关键结论：双平台不支持代用户标记已读；机器人发出消息的已读回执可查（钉钉 24h/processQueryKey；飞书 7d/read_users + message_read 事件）；processQueryKey/出站 message_id 未结构化留存、飞书已读事件未订阅，属实现缺口非能力缺失。
- 历史基线：规则冻结阶段（d151542）首跑如实 FAIL 0/8，夹具自测 9/9；本报告为交付物齐备后复跑。