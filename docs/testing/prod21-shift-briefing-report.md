# PROD-21 交班简报 / 值班日报验证报告

- 任务：PROD-21（Phase 8 / G8，**Could**，Dev-Core，human_required=false，依赖 PROD-08）
- 实施日期：2026-12-20
- 契约依据：`docs/design/adr/0009-shift-briefing.md`（Owner 对话「继续下一动作」；4 路径 / 6 schema 增量）
- 设计说明：`docs/design/shift-briefing-design.md`
- 绑定验证（冻结后）：`src/runtime/briefing.py`（含 `briefing`、`handover`）、
  `web/src/components/BriefingPanel.vue`（含 `交班简报`）、`web/src/api/client.js`（含 `createBriefing`）；
  命令 `python -m unittest tests.test_prod21_briefing -v`

## 1. 交付物

| 交付物 | 说明 |
|---|---|
| `src/runtime/briefing.py` | 窗口校验 + 实算（`build_counts`）+ AI 摘要（四类降级退纯数据）+ `briefings` 快照表 + Markdown/CSV 渲染 + 人工交班 + `clear_briefings` |
| `src/runtime/app.py` | 4 条 ADR-0009 路径（5 个方法）：`POST/GET /api/v1/briefings`、`GET /api/v1/briefings/{id}`、`GET .../export`、`POST .../handover`；`create_app` 装配 `BriefingService` |
| `src/runtime/demo.py` | 演示库 reset 清空 `briefings`（message id 复用防回链错位） |
| `contracts/openapi.json` | +4 paths（34→38）、+6 schemas（60→66）：BriefingGenerateRequest / BriefingCounts / BriefingSummary / BriefingSnapshot / BriefingList / BriefingHandoverRequest |
| `web/src/components/BriefingPanel.vue` | 交班简报视图：时间窗预设/自定义、生成、KPI、AI 摘要/纯数据版、高频分类、各口径回链、复制 Markdown、导出 .md/.csv、确认交班、历史快照 |
| `web/src/components/MessageWorkbench.vue` | 回链 focus 过滤：`focusIds`/`focusLabel`、缺失消息按 id 补拉、回链横幅、清除；`filterMessages` 语义不变 |
| `web/src/App.vue`、`web/src/ui/help.js` | 第 8 个主视图「交班简报」、`briefingFocus`/`focusFromBriefing`、`@drill` 接线；Alt+1..8 与快捷键说明同步 |
| `web/src/api/client.js` | `briefings` 系列 4 路由 + 5 方法；`expand` 支持 `{briefingId}`；`request` 支持 `text` 文本响应（导出） |
| `web/src/styles.css` | `.briefing-*` 与 `.briefing-focus`（复用令牌/按钮，≤900/620px 响应式） |
| `tests/test_prod21_briefing.py` | **42** 项离线单测（窗口/统计/生成/降级/交班/导出/契约/前端/HTTP） |
| `docs/design/adr/0009-shift-briefing.md`、`docs/design/shift-briefing-design.md`、本报告 | ADR、设计、验证记录 |
| 验证规则冻结 | `feature_list.json` PROD-21 `verification.ready=true`（独立提交 `97f33cf`） |

## 2. DoD 对照

| DoD | 结论 | 依据 |
|---|---|---|
| 按班次时间窗汇总新增/办结/待处理/失败/超时/完成率/首响与办结时长，附 AI 摘要（失败退纯数据） | PASS | 窗口闭区间 + 8 项口径由 store 实算；首响/办结时长取自 `status_history` 的 `replying`/`confirmed` 首次时间；实机：新增 3 / 已办结 1 / 待处理 1 / 失败 0 / 回执超时 1 / 待回执 1 / 完成率 33% / 首响均值 10.0 分钟 / 办结均值 20.0 分钟；缺密钥 → 纯数据版 |
| 简报快照落库，数字可回链消息列表；支持复制 Markdown 与导出 | PASS | `briefings` 表（冻结 `snapshot_json`，之后状态变化不回写）；`links` 六口径 message_id；点击「新增」→ 回链过滤 3 条 + 横幅；「复制 Markdown」得到含指标/回链的 Markdown；导出 .md（浏览器下载 `briefing-1.md`）与 .csv（`text/csv`、BOM、`count,new,3`…） |
| 只统计不代替人工确认 | PASS | 生成/交班前后消息 `status`/`version` 与历史、outbox 计数不变（单测 + HTTP + 实机）；`handover` 仅人工 POST 记录 `by/at/note`；快照 `disclaimer` 明示；源码不调用 `accept_reply`/`confirm_ack`/`update_status`/`reply` |
| 新增离线单测 ≥12 项（冻结阈值） | PASS | `tests/test_prod21_briefing.py` **42** 项通过 |
| 契约与验证规则（ADR-0009） | PASS | 38 路径 / 66 schema；新路由受会话保护；窗口/`limit`/`format`/`note` 422 校验；`feature_list` ready=true |

## 3. 实跑结果（2026-12-20）

| 命令 | 退出码 | 结果 |
|---|---|---|
| python -m unittest tests.test_prod21_briefing -v | 0 | **42** 项通过 |
| python -m unittest discover -s tests -p "test_*.py" | 0 | **725** 用例 OK（12 跳过=MySQL 环境门） |
| python -m unittest discover -s .harness/scripts -p "test_*.py" | 0 | 43 用例 OK |
| node --test（前端 12 个纯逻辑文件） | 0 | **146/146** |
| npm run build / npm run lint（cwd=web） | 0 | 构建成功；lint 0 |
| python .harness/scripts/check_web.py | 0 | 8/8 |
| python .harness/scripts/check_cl01.py --min-steps 7 --min-test-count 8 | 0 | 8/8 |
| python .harness/scripts/check_prod_archive_view.py | 0 | 8/8（重绑后） |
| python .harness/scripts/check_prod_ai_provider.py | 0 | 8/8 |
| python .harness/scripts/check_prod_desktop_notify.py | 0 | 8/8 |
| python .harness/scripts/check_enh_ui.py | 0 | 8/8（重绑后） |
| 隔离演示库 + 无头 Chrome/CDP（`.runtime/p21_browser.mjs`，临时） | 0 | **22/22**，4 张截图 |
| harness.py validate / ci | 0 | 通过 |
| harness.py verify PROD-21 | 0 | 通过并归档 `.harness/evidence/PROD-21/result.json` |

## 4. 实机 22 项（真实键鼠，隔离演示库 + MockTransport，端口 8026）

演示库预先（仅隔离 DB）准备：A 已确认（发生在 -46min、首次 replying -36min、confirmed -26min）、B 已回复 + 回执超时（-41min / -31min / timeout -6min）、C 待处理（-20min）。

1. 真实键盘登录 → 跳过 PROD-19 首次引导；Alt+6 打开「交班简报」视图；
2. 点「生成交班简报」（默认最近 8 小时）→ 快照：新增 3 / 已办结 1 / 待处理 1 / 失败 0 / 回执超时 1 / 待回执 1，完成率 33%，首响均值 10.0 分钟（2 条），办结均值 20.0 分钟（1 条）；
3. AI 摘要标记「AI 生成」且有正文；高频分类覆盖财务报销 / 账号权限 / 故障报修；回链消息列出 `#1 #2 #3`；
4. `/api/v1/briefings` 快照落库一致（total 1、new 3、closed 1、summary.source ai）；生成前后消息状态/version 不变；
5. 点击「新增」数字 → 回链消息列表按 message_id 过滤 **3 条** + 「来自交班简报的回链：简报「最近 8 小时」· 新增（3 条）」横幅；
6. 「清除回链筛选」→ 横幅消失、恢复常规视图；
7. 「复制 Markdown」→ 剪贴板内容含 `# 交班简报`、`## 核心指标`、`## 回链消息`、「不代替人工确认」；提示「已复制 Markdown」；
8. 「导出 .md」→ 提示 + 浏览器下载 `briefing-1.md`；API 文本含 `| 新增 | 3 |` 与 `#1`；
9. 导出 CSV → `text/csv`、`section,item,value`、`count,new,3`、`links,closed,1`；
10. 输入交班备注「夜班已接手，待办 1 条」→「确认交班」→ 显示「已由 p21-admin 于 … 确认交班 · 备注：…」；快照 `handover.by/at/note` 写入；消息状态/version 仍不变；
11. 切 deepseek（缺密钥）→ 重新生成 → 「纯数据版」+「AI 摘要不可用（未配置密钥）· 已退回纯数据版」；历史快照 2 条；切回 mock；
12. 全程 0 条意外控制台报错。

## 5. 级联与门禁

- 失效闭包 **34** 项（SEED 15：CL-01、DS-05、ENH-01、IM-03、IM-04、IM-05、IM-06、PROD-05、PROD-06、PROD-07、PROD-08、PROD-12、PROD-14、PROD-20、QA-02）。
- 两轮重验（round1 诚实失败归档解锁 validate → round2 全过）；round2 顺序：
  `DS-05 → IM-03 → IM-04 → PROD-05 → PROD-06 → PROD-07 → DS-06 → PROD-08 → PROD-09 → PROD-12 → PROD-17 → PROD-18 →
  QA-02 → IM-05 → PROD-10 → PROD-11 → PROD-13 → PROD-14 → PROD-15 → PROD-16 → PROD-19 → PROD-20 → IM-06 →
  QA-03 → QA-04 → gate G4 → IM-07 → CL-01 → DP-01 → DP-02 → CL-02 → DP-03 → CL-03 → CL-04 → ENH-01`
  （G4–G8 人工批准人：廖俊健）。
- 重闭 **G2/G3/G4/G5/G6/G7/G8**；G8=15/19（13 Must + PROD-20 + PROD-21）。
- 证据重绑：
  - **ENH-01** 4 键（`styles`/`app`/`workbench`/`client`）LF 重绑 + 「PROD-21 重验登记」（`regression_current` **38 路由 / 725 单测**）；
  - **PROD-05** 组件（`MessageWorkbench.vue`）哈希重绑 + 「PROD-21 重验登记」（`filterMessages` 语义未变）。
- 路由数 pin 更新：34 → **38**（`test_prod14_batch.py`、`test_prod18_notifications.py`、`test_prod16_export.py`、`test_prod20_advisor.py`）；
  帮助快捷键说明 1–7 → **1–8**（`help.js`、`help.test.js`、`test_prod19_help_pwa.py`）。
- 未触碰后端发送链路/真实平台适配器；未新增前端依赖；`contracts` 变更仅 ADR-0009 批准的 4 路径 + 6 schema。

## 6. 口径声明与已知限制

- 全部离线单测 + Mock 供应商 + 隔离演示库无头 Chrome/CDP 实机；**非真实模型效果评测、非真实平台联调、未向真实用户发送消息、
  未使用真实凭据**。实机中演示消息的状态/历史时间由隔离演示库直接准备（仅 `.runtime/p21-demo.sqlite3`），不代表生产数据。
- 分类为 PROD-20 的关键词规则分类（启发式）；首响/办结时长基于 `status_history` 的首次 `replying` / `confirmed`，
  缺历史记录的消息不计入均值；`first_response_count` / `closed_duration_count` 如实给出样本数。
- AI 摘要为 Mock 的确定性文本；降级时 `text=""`、`source="rule"`，界面退回纯数据版（不是隐藏或伪造摘要）。
- 快照是生成时刻的冻结视图，之后状态变化不回写；要最新数据需重新生成。
- 未做 PDF 导出/定时自动日报/邮件推送；回链过滤仅覆盖已加载与按 id 补拉的消息；PROD-22~25 仍未解锁。
