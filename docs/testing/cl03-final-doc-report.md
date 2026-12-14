# CL-03 决赛完整文档核查报告

- 任务：CL-03（决赛完整文档，RA-Agent，human_required=false）
- 日期：2026-12-14
- 环境：JJBOOK 本机 Windows（PowerShell 7），Python 3.13.16，Chrome headless 渲染；仓库 harness/bootstrap @ a544d25 起笔
- 格式裁决：Owner 2026-12-14 批准 Markdown 源 + 渲染 PDF 双交付，实测 PDF 页数 ≤15

## 1. 交付物与证据路径

| 交付物 | 路径 |
|---|---|
| Markdown 源 | docs/final/决赛完整文档.md |
| 渲染 PDF | docs/final/决赛完整文档.pdf |
| 证据 JSON | .harness/evidence/CL-03/final-doc.json |
| 渲染脚本（可复现） | scripts/render_final_doc.py |
| 本报告 | docs/testing/cl03-final-doc-report.md |

证据 JSON 自身 SHA-256：`b1f79f3acca8b55986263b5193218d3245d4db15ec98f9790c93785908f65370`

文档哈希（与证据 JSON 内登记一致，按实际落盘字节计算）：
- md：`baeeaad9ef0bcc7ad9f3ec6a2895b2a9da0684c2ea9d278030f2b2f1635189f5`
- pdf：`a2ab09dd415998703e5a66b342f082e1c20d7b4a191bc4732d77e373e5f62e4a`

## 2. 命令与退出码（全部实跑）

| 命令 | 退出码 | 结果 |
|---|---|---|
| python .harness/scripts/harness.py validate | 0 | Harness 结构校验通过 |
| python .harness/scripts/harness.py scan-secrets | 0 | 密钥扫描通过 |
| python -m unittest discover -s tests | 0 | Ran 226 tests, OK |
| python -m unittest discover -s .harness/scripts | 0 | Ran 33 tests, OK |
| python scripts/render_final_doc.py --md docs/final/决赛完整文档.md --pdf docs/final/决赛完整文档.pdf | 0 | pages=4，交叉核验一致 |
| python .harness/scripts/check_final_doc.py --max-pages 15 --min-chars 6000 | 0 | PASS 8/8（本报告落盘后复跑，见 §4） |

用例数：产品单测 226 项、Harness 单测 33 项，均 OK；验证器 8 项阈值全过。

## 3. 八项阈值与实测

| # | 阈值 | 实测 | 判定 |
|---|---|---|---|
| 1 | md ≥6000 字符且含 CL-03；PDF 魔数与 %%EOF 完整 | md 6543 字符；PDF 396204 字节，结构完整 | PASS |
| 2 | 实测页数 1~15 | 4 页（Pages /Count=4 与可见 /Type /Page 页对象数=4 交叉核验一致） | PASS |
| 3 | 6 必备章节标题齐全且各节正文 ≥200 字符 | 闭环/架构交互/接口/表结构/部署指南/AI 集成 全部命中 | PASS |
| 4 | 总字符 ≤30000；重复段落占比 ≤10%（代理口径） | 6543 ≤30000；重复段落 0% | PASS |
| 5 | 证据 JSON 哈希与实测页数绑定 | md/pdf SHA-256 与落盘字节一致；pages=4 与实测一致；method/sections 齐全 | PASS |
| 6 | 如实边界：SQLite 未切换；已回复不等于平台已确认 | 文档 §2/§4 声明 SQLite 未切换接入；§1 声明回执主动查询未实现、属遗留缺口 | PASS |
| 7 | AI 章节含切换/降级/如实状态 | §6 含界面快捷切换、异常降级规则式、未实现（PROD-06 规划） | PASS |
| 8 | 报告六字段 + 证据哈希登记 + 凭据 0 命中 + 口径声明 | 本报告含命令/退出码/用例数/环境/证据路径/阈值；硬编码凭据 0 处 | PASS |

## 4. 口径声明（实测与代理）

- **实测**：PDF 页数由 check_final_doc.measure_pdf_pages 纯标准库实测（Pages /Count 与可见页对象交叉核验），非字符数估算；单测数量、命令退出码、文件哈希均为实跑/实算结果。
- **代理**：「无冗余堆叠」以总字符上限与重复段落占比为量化代理口径，最终判断属人工评审；章节正文长度同为代理指标。
- 渲染可复现：python scripts/render_final_doc.py（标准库 MD→HTML + Chrome headless --print-to-pdf，A4）。PDF 为文档源的渲染件，内容以 Markdown 源为准。
- 历史基线：规则冻结阶段（a544d25）首跑如实 FAIL 1/8（仅凭据项过），夹具自测 9/9；本报告记录的是交付物齐备后的复跑结果。
- 文档事实基线已逐项对照仓库源文件核实：13 条路由（contracts/openapi.json）、11 态（contracts/schema.sql CHECK）、7 表（schema.sql）、WS 事件类型与 cursor 语义（src/runtime/ingress.py、outbox.py、app.py、hub.py）、环境变量名（.env.example、src/runtime/auth.py）、会话策略（SESSION_IDLE_MINUTES 缺省 30、SESSION_TTL=8h 常量）。
- 边界如实：存储 SQLite 未切换 MySQL/Redis；回执主动查询未实现；AI 摘要未实现（PROD-06 已批准设计）；部署演练为 WSL2 不等于比赛指定服务器；真机收发证据为 2026-12-07 三条链路（IM-03/IM-04 证据归档）。