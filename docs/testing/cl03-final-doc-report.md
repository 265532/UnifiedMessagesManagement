# CL-03 决赛完整文档核查报告

- 任务：CL-03（决赛完整文档，RA-Agent，human_required=false，质量门 G6）
- 版本：2.8（2026-12-19）。2.8 同步运行时数据库切换为 MySQL 8.0（ADR-0006：compose 的 api/worker 默认连接 mysql 服务，SQLite 仅用于离线单测与演示入口，Redis 尚未接入），更新 §2/§4/§5/§8 存储现状、运行时表、环境变量与测试基线（282 产品单测 / 43 Harness 单测）并重渲染为 7 页。2.7（2026-12-18）完成一次真实 AI 服务接入与端点级验收，§6 同步所用服务/调用方式/集成位置与分层边界。2.0 在 PROD-01~06 全部实施并 verify 通过后重写文档，作废 1.0 中已过期表述；2.1 因 ENH-01 重档重构同步三栏值班台与双主题描述、测试基线与治理留痕；2.2 在 ENH-01 verify 通过（check_enh_ui 8/8）、G4/G5 经 Owner 批准重闭后同步任务状态 35/38 与留痕表述；2.3 文档同步修正版本头基线（2.0→2.3、34/38→35/38），补记 2026-12-17 真机 Chrome 只读联调与两处样式修复后的 ENH-01 重验（2.1/2.2 为报告修订号，当时 md 版本头未更新）；2.4 统一门禁表述（G0–G4、G7 闭；G5 已过门 4/5）并补记 10:49 服务器日志的 confirm/PUT ai/active 写请求；2.5 同步 CL-02 演示录屏、CL-04 模拟答辩与本地兜底通过、G6 4/4 闭合、37/38 状态及答辩发现，md/pdf 重渲染为 7 页；2.6 同步 IM-07 可选 AI 摘要通过（38/38、G5 5/5）并重渲染；2.7 同步 2026-12-18 真实 AI 服务接入（§6 分层边界、所用服务/调用方式/集成位置）并重渲染。
- 环境：JJBOOK 本机 Windows，**Python 3.12.10**（与 `deploy/*.Dockerfile` 的 `python:3.12-slim` 部署目标对齐），Chrome headless `--print-to-pdf` 渲染；仓库 harness/bootstrap @ f50df96 起笔（2.3–2.6 文档同步）。
- 格式裁决：Owner 2026-12-14 批准 Markdown 源 + 渲染 PDF 双交付，实测 PDF 页数 ≤15。
- 修订时任务基线：35/38 通过，G0~G4 与 G7 全闭；G5 已过门（4/5，仅 IM-07 可选待验）；G6 2/4（CL-02/CL-04 待人工；本报告落盘后 CL-03 重验，见 §2 说明）。

## 1. 交付物与证据路径

| 交付物 | 路径 |
|---|---|
| Markdown 源 | docs/final/决赛完整文档.md |
| 渲染 PDF | docs/final/决赛完整文档.pdf |
| 证据 JSON | .harness/evidence/CL-03/final-doc.json |
| 渲染脚本（可复现） | scripts/render_final_doc.py |
| 本报告 | docs/testing/cl03-final-doc-report.md |

证据 JSON 自身 SHA-256：`b243b4ea2e981ba9c5796b1a57266af91e9c391f92df0d09d366bc6c91d97288`

文档哈希（与证据 JSON 内登记一致，按实际落盘字节计算，未做换行归一化）：
- md：`90c61f115c43e3ba724c47e2f08c0fb54810be9a14bf3bfa65e92749d2f712ff`
- pdf：`b08efb2a9d8af28e8a393e7408a1df511dd77a62ee0ad821a7a879edefe4a393`

## 2. 命令与退出码（全部实跑）

| 命令 | 退出码 | 结果 |
|---|---|---|
| python .harness/scripts/harness.py validate | 0 | Harness 结构校验通过 |
| python .harness/scripts/harness.py scan-secrets | 0 | 密钥扫描通过 |
| python -m unittest discover -s tests | 0 | Ran 282 tests, OK（含 2 项 MySQL 集成用例，设置 UM_TEST_MYSQL_URL 后启用） |
| python -m unittest discover -s .harness/scripts -p "test_*.py" | 0 | Ran 43 tests, OK |
| python scripts/render_final_doc.py --md docs/final/决赛完整文档.md --pdf docs/final/决赛完整文档.pdf | 0 | pages=7，交叉核验一致，PDF 580493 字节 |
| python .harness/scripts/check_final_doc.py --max-pages 15 --min-chars 6000 | 0 | PASS 8/8（本报告落盘后复跑，见 §4） |

用例数：产品单测 **282** 项、Harness 单测 **43** 项、前端显示偏好 `node --test` **14** 项，均 OK；验证器 8 项阈值全过。

治理留痕（如实）：修订 md/pdf/证据后，CL-03 自身登记的文件哈希发生漂移，首次 `verify CL-03` 因其 `validate` 命令返回 1 而**如实归档失败记录**（`.harness/evidence/CL-03/result.json`），`passes` 置 false；随后 `validate` 恢复 0，本表记录的是该状态下重跑的退出码。CL-03 的唯一下游 CL-04 本就 `passes=false`，G6 尚无通过归档，故该次修订**未触发已通过任务的级联失效**。2.2 同步的触发源是 ENH-01 重档重构：Owner 授权冻结 check_enh_ui 8 阈值并单独提交规则笔后实施壳层重构，实现采用最小级联接缝（未改 MessageWorkbench.vue 与 api/client.js），实算仅 IM-05 与 CL-01 两份证据哈希失配；本文档 md 与 PDF 同步修订后，CL-03 自身哈希亦漂移，按依赖顺序重验。

2.8 文档同步留痕（2026-12-19）：Owner 要求项目从 SQLite 迁移到正式数据库 MySQL。完成统一连接封装（SQLite 离线 / MySQL 运行时）、compose 配置与真实 MySQL 8.0 验证（282 产品单测全绿、模拟输入与 API/worker 冒烟通过），补 ADR-0006 并同步决赛文档存储边界、存储现状、运行时表、环境变量与测试基线；`check_final_doc.py` 存储边界口径同步改为「运行时 MySQL 已切换、SQLite 仅离线/演示、Redis 尚未接入」。md/pdf/证据/报告哈希漂移，按依赖顺序重验并同步级联与门禁（人工批准人沿用 Owner 既有授权口径）。

2.7 文档同步留痕（2026-12-18）：Owner 提供真实 AI 凭据后完成一次真实 DeepSeek 调用与端点级探针验收（非 Harness 证据，见 `docs/testing/2026-12-18-AI真实供应商接入记录.md`）；决赛文档 §6 补所用服务/调用方式/集成位置与分层边界，答辩 Q&A 与模拟答辩报告同步补记，PDF 重渲染为 7 页。产品代码、契约、任务 passes 与验证规则均未改动；README 为 IM-01 文件证据，本轮不改动。CL-03 因 md/pdf/证据/报告哈希漂移，按依赖顺序重验并同步 CL-04 与 G6。

2.6 文档状态同步留痕（2026-12-17 深夜）：IM-07 可选 AI 摘要通过后同步 38/38 与 G5 5/5；CL-03 重渲染 7 页并重验，CL-04/G6 随 README 级联重验/重闭（人工批准人廖俊健）。

2.5 文档状态同步留痕（2026-12-17 晚）：CL-02、CL-04 通过后同步 37/38 与 G6 4/4 闭合、登记答辩发现（cursor 未过滤、dead 运行时未闭环、DP-02 旧演练等）；CL-03 因 md/pdf/证据/报告哈希漂移先失败后重验，级联 CL-04 与 G6 同步重验/重闭（人工批准人廖俊健）。

2.3–2.4 文档同步留痕（2026-12-17）：本次触发源是 README 文档修订——README 属 IM-01 文件证据，实算 16 个已通过任务失效（含 IM-03/IM-04/QA-04/DP-02 四项人工任务），先如实归档失败记录（含 G3/G4/G5 失败归档），再按依赖顺序重验 16 项、重闭 G3/G4/G5（人工批准人廖俊健）；CL-03 的 md/pdf/证据/报告同步更新后随序列重验；审阅补正（门禁表述、10:49 写请求日志）触发 CL-03 二次修订并重验。35/38 不变。


## 3. 八项阈值与实测

| # | 阈值 | 实测 | 判定 |
|---|---|---|---|
| 1 | md ≥6000 字符且含 CL-03；PDF 魔数与 %%EOF 完整 | md 15535 字符；PDF 580493 字节，结构完整 | PASS |
| 2 | 实测页数 1~15 | 7 页（Pages /Count=7 与可见 /Type /Page 页对象数=7 交叉核验一致） | PASS |
| 3 | 6 必备章节标题齐全且各节正文 ≥200 字符 | 闭环/架构交互/接口/表结构/部署指南/AI 集成 全部命中；另含产品化增强、质量与治理证据共 8 节 | PASS |
| 4 | 总字符 ≤30000；重复段落占比 ≤10%（代理口径） | 15535 ≤30000；重复段落 0% | PASS |
| 5 | 证据 JSON 哈希与实测页数绑定 | md/pdf SHA-256 与落盘字节一致；pages=7 与实测一致；method/sections 齐全 | PASS |
| 6 | 如实边界：运行时 MySQL 已切换、SQLite 仅离线/演示、Redis 尚未接入；已回复不等于平台已确认 | §2/§4 声明运行时数据库为 MySQL 8.0、SQLite 仅保留用于离线单测与演示入口、应用尚未使用 Redis；§1 声明飞书 message_read 未订阅、群 webhook 无 processQueryKey，属遗留缺口，须人工确认 | PASS |
| 7 | AI 章节含切换/降级/如实状态 | §6 含 3 供应商 4 模型运行时切换（`restarted=false`）、四类降级规则式兜底、PROD-06 已实施但仅 Mock 离线验证的边界 | PASS |
| 8 | 报告六字段 + 证据哈希登记 + 凭据 0 命中 + 口径声明 | 本报告含命令/退出码/用例数/环境/证据路径/阈值；硬编码凭据 0 处 | PASS |

## 4. 口径声明（实测与代理）

- **实测**：PDF 页数由 `check_final_doc.measure_pdf_pages` 纯标准库实测（Pages /Count 与可见页对象交叉核验），非字符数估算；单测数量、命令退出码、文件哈希均为实跑/实算结果。
- **代理**：「无冗余堆叠」以总字符上限与重复段落占比为量化代理口径，最终判断属人工评审；章节正文长度同为代理指标。
- 渲染可复现：`python scripts/render_final_doc.py`（标准库 MD→HTML + Chrome headless `--print-to-pdf`，A4，`@page` margin 16mm/15mm，10.5pt）。PDF 为文档源的渲染件，内容以 Markdown 源为准；证据哈希按渲染后实际字节计算，报告落盘后不再重渲染。
- 历史基线：规则冻结阶段（a544d25）首跑如实 FAIL 1/8（仅凭据项过），夹具自测 9/9；1.0 版（2026-12-14）为 4 页 / 6543 字符 / 226 单测；2.0 为 6 页 / 10369 字符；2.7 为 7 页 / 14386 字符 / 567136 字节；本报告记录的是 2.8 修订后交付物齐备的复跑结果（7 页 / 15535 字符 / 580493 字节）。
- 文档事实基线已逐项对照仓库源文件核实：**17 条路由 / 32 个 schema**（`contracts/openapi.json`，含 ADR-0004 新增四条 AI 路由）、**11 态**（`contracts/schema.sql` CHECK 约束）、**7 张冻结表**（schema.sql）、`ai_calls` 为 `src/runtime/ai/service.py` 建的运行时增量表（不在冻结 schema.sql 内，MySQL 切换后与 SQLite 同构）、WS 事件类型与 cursor 语义（`src/runtime/ingress.py`、`outbox.py`、`app.py`、`hub.py`）、环境变量名（`.env.example`、`src/core/db.py`、`src/runtime/auth.py`、`src/runtime/ai/registry.py`）、会话策略（`SESSION_IDLE_MINUTES` 缺省 30、`SESSION_TTL=8h` 常量）、任务与门禁计数（`harness.py status`）。

## 5. 边界与遗留风险（如实，不得在答辩中夸大）

- **存储**：运行时使用 MySQL 8.0（2026-12-19 切换接入；compose 的 api/worker 通过 `UM_DB_BACKEND=mysql` 连接 mysql 服务，运行时表启动自动创建）；SQLite 仅保留用于离线单测与独立演示入口 demo_serve；Redis 容器随部署包运行但应用**尚未使用 Redis**。真实 MySQL 8.0 上实测 282 项产品单测全绿（含 2 项集成用例）、本机 Compose 部署与 API/worker 冒烟通过；按最新包未重跑纯净 Linux 从零演练。
- **回执**：PROD-01 主动查询已真机实测可用，但飞书 `message_read` 事件未订阅、群 webhook 无 `processQueryKey`，「已回复」**不等于**「平台已确认」，仍需人工确认，属遗留缺口。
- **已读**：双平台均不支持代用户标记已读（PROD-04 为文档 + 代码路径核实，未真机验证）。
- **AI**：PROD-06 为离线单测 + Mock 供应商 + 假 client 故障注入，**不是真实供应商实测**；DeepSeek/豆包仅候选登记，未申请账号、未做选型评测、未发起任何真实调用；`avg_latency_ms=0.0` 是 Mock 本地计算不足 1ms 的实测取整值，真实供应商响应时间未测量。
- **前端**：2026-12-17 10:35–10:48 真机 Chrome 有头窗口 + CDP 只读联调已确认登录、三栏布局、消息点选、状态时间线、归档空态、AI 面板只读与主题切换；该时段未执行写操作。**10:49 服务器日志另见**：message 8 的 process/reply/retry 均 409 → confirm 200，message 7 的 process 409 → confirm 200，随后两次 PUT /api/v1/ai/active 200；真实库 #7/#8 于 10:49 转为 confirmed（reason manual-confirm-7/8），ai_calls 仍 0。这些请求来源未留名，不计作只读联调或验收结论；PROD-03 通知权限弹窗、PROD-05 非空归档筛选、PROD-06 摘要生成等写路径仍需人工复核；ENH-01 重档重构另有离线单测 + Vite 生产构建 + headless 结构/像素验证，静态样式稿不等于产品实现闭环。
- **部署**：DP-02 两次演练在 WSL2 完成，不等于比赛指定服务器；且演练针对 PROD 增量前的提交包，**PROD 完成后未重跑从零演练**（本轮 Owner 授权范围明确为沿用既有证据重验）。
- **发送**：本轮修订未向任何真实企业或真实用户发消息；真机收发证据沿用 2026-12-07 三条链路（IM-03/IM-04 归档）。
- **交付状态**：CL-02 演示视频（350.1 秒 demo 模式，SHA-256 `1242133a…`）、CL-04（15 题模拟答辩 + 本地兜底探针）与 IM-07 可选 AI 摘要均已通过；G6 4/4 闭合，全仓 38/38（G5 5/5）；决赛硬截止 2026-12-20。