# PROD-24 问消息（自然语言检索问答）验证报告

- 任务：PROD-24（Phase 8 / G8，**Could**，Dev-Core，human_required=false，依赖 PROD-08、PROD-20）
- 实施日期：2026-12-20
- 契约依据：`docs/design/adr/0012-ask-messages.md`（Owner 对话「继续下一步」；1 路径 / 6 schema，只读）
- 设计说明：`docs/design/ask-messages-design.md`
- 绑定验证（冻结后）：`src/runtime/ask.py`（含 `ask`、`message_id`）、
  `web/src/components/AskPanel.vue`（含 `问消息`）；命令 `python -m unittest tests.test_prod24_ask -v`

## 1. 交付物

| 交付物 | 说明 |
|---|---|
| `src/runtime/ask.py` | 自然语言 → 结构化筛选（platform/status/date_from/date_to/keyword）+ 复用 F-01 `repo.list_messages` 检索 + AI 摘要（四类降级 → 关键词搜索）+ `conclusions`/`references`（均带 `message_id`）+ `AskService` |
| `src/runtime/app.py` | `POST /api/v1/ask`（已登录；`AskError`→422）；`create_app` 装配 `AskService` |
| `contracts/openapi.json` | +1 path（43→44）、+6 schemas（77→83）：AskRequest / AskFilters / AskAnswer / AskConclusion / AskReference / AskResult |
| `web/src/components/AskPanel.vue` | 「问消息」视图：输入 + 示例、检索方式、解析条件、AI/规则式回答、结论（`#message_id` 可点击）、引用消息、只读声明 |
| `web/src/api/client.js` | `ask: "/api/v1/ask"` 路由 + `ask(question)` 方法 |
| `web/src/App.vue` | 第 11 视图 `ASK_VIEW`「问消息」（rail「自动化」组：规则自动化 → 问消息 →（演示）可靠性演练）；`<AskPanel @select>`；Alt+1..8 不变 |
| `web/src/styles.css` | `.ask-*` 样式（复用令牌） |
| `tests/test_prod24_ask.py` | **32** 项离线单测（解析 6 / 服务 15 / 契约前端 6 / HTTP 5） |
| `docs/design/adr/0012-ask-messages.md`、`docs/design/ask-messages-design.md`、本报告 | ADR、设计、验证记录 |
| 验证规则冻结 | `feature_list.json` PROD-24 `verification.ready=true`（独立提交 `3a93797`） |

## 2. DoD 对照

| DoD | 结论 | 依据 |
|---|---|---|
| 自然语言转结构化筛选，对结果只读摘要回答，每条结论附 message_id 可跳回原文 | PASS | 实机：「昨天飞书关于发票的消息有哪些？」→ 解析 `平台=飞书 · 日期 2026-12-19 · 关键词「发票」` → 结构化筛选 → AI 回答 → 命中 1 条；结论 `#2` + 摘要；点 `#2` 跳回消息值班台原文（飞书/已入库/发票还没收到）；`references` 带 message_id/platform/sender/status/occurred_at/excerpt |
| 模型不可用退化为关键词搜索；只读、沿用会话权限 | PASS | 切 deepseek（缺密钥）再问同题 → `关键词搜索（模型降级）` + `规则式回答` + 「模型不可用，已退化为关键词搜索」+ 命中 2 条（丢弃平台/日期，仅按「发票」）→ 恢复 mock 后重问回结构化筛选命中 1；全程消息 `stored/1` 不变、审计数不变；agent 可问（HTTP 200）、匿名 401 |
| 新增离线单测 ≥12 项（冻结阈值） | PASS | `tests/test_prod24_ask.py` **32** 项通过 |
| 契约与验证规则（ADR-0012） | PASS | 44 路径 / 83 schema；`/api/v1/ask` 受会话保护；422 校验；无新表；`feature_list` ready=true |

## 3. 实跑结果（2026-12-20）

| 命令 | 退出码 | 结果 |
|---|---|---|
| python -m unittest tests.test_prod24_ask -v | 0 | **32** 项通过 |
| python -m unittest discover -s tests -p "test_*.py" | 0 | **823** 用例 OK（12 跳过=MySQL 环境门） |
| python -m unittest discover -s .harness/scripts -p "test_*.py" | 0 | 43 用例 OK |
| node --test（前端 12 个纯逻辑文件） | 0 | **146/146** |
| npm run build / npm run lint（cwd=web） | 0 | 构建成功；lint 0 |
| python .harness/scripts/check_web.py | 0 | 8/8 |
| python .harness/scripts/check_cl01.py --min-steps 7 --min-test-count 8 | 0 | 8/8 |
| python .harness/scripts/check_prod_archive_view.py | 0 | 8/8 |
| python .harness/scripts/check_prod_ai_provider.py | 0 | 8/8 |
| python .harness/scripts/check_prod_desktop_notify.py | 0 | 8/8 |
| python .harness/scripts/check_enh_ui.py | 0 | 8/8（重绑后） |
| 隔离演示库 + 无头 Chrome/CDP（`.runtime/p24_browser.mjs`，临时） | 0 | **14/14**，5 张截图 |
| harness.py validate / ci | 0 | 通过 |
| harness.py verify PROD-24 | 0 | 通过并归档 `.harness/evidence/PROD-24/result.json` |

## 4. 实机 14 项（真实键鼠，隔离演示库，端口 8029）

1. 真实键盘登录（demo_serve）；rail 出现「问消息」（自动化组，共 11 入口）；
2. 打开「问消息」页：声明自然语言→结构化筛选→只读摘要、只读与 message_id 回链；
3. 点击示例「昨天飞书关于发票的消息有哪些？」→ 解析出 `平台=飞书 · 日期 2026-12-19~2026-12-19 · 关键词「发票」`、`结构化筛选`；
4. `AI 回答` + 命中 1 条（`#2` = 昨天飞书发票消息）；结论 1 条带 `#2`；引用 1 条（演示同事/已入库/摘要）；
5. 点击结论 `#2` → 跳回消息值班台并选中该消息（`演示同事 · 飞书 · #2`，原文含「发票还没收到」）；
6. 返回「问消息」→ 纯关键词问题「发票」→ `关键词搜索`、命中 2 条（钉钉+飞书发票消息，`#1`、`#2`）；
7. 切 deepseek（缺密钥）→ 再问原题 → `关键词搜索（模型降级）` + `规则式回答` + 「模型不可用，已退化为关键词搜索」+ 未配置密钥 + 命中 2 条（丢弃平台/日期）；
8. 恢复 mock →「最近 3 天关于打印机的消息」→ `结构化筛选` + `AI 回答` + 命中 1 条（`#4`）；
9. 「火星基地的消息」→ 命中 0、无结论、给出「没有找到…」引导；
10. 全程消息 `status`/`version` 不变、审计条数不变（只读）；0 条意外控制台报错。

## 5. 级联与门禁

- 失效闭包 **36** 项（SEED 15：CL-01、DS-05、ENH-01、IM-03、IM-04、IM-05、IM-06、PROD-06、PROD-07、PROD-08、
  PROD-12、PROD-14、PROD-20、PROD-21、QA-02）。
- 两轮重验（round1 诚实失败归档解锁 validate → round2 全过）；round2 顺序：
  `DS-05 → IM-03 → IM-04 → PROD-06 → PROD-07 → DS-06 → PROD-08 → PROD-09 → PROD-12 → PROD-17 → PROD-18 → PROD-22 →
  QA-02 → IM-05 → PROD-10 → PROD-11 → PROD-13 → PROD-14 → PROD-15 → PROD-16 → PROD-19 → PROD-20 → PROD-21 → PROD-23 →
  IM-06 → QA-03 → QA-04 → gate G4 → IM-07 → CL-01 → DP-01 → DP-02 → CL-02 → DP-03 → CL-03 → CL-04 → ENH-01`
  （G4–G8 人工批准人：廖俊健）。
- 重闭 **G2/G3/G4/G5/G6/G7/G8**；G8=18/19（13 Must + PROD-20/21/22/23/24）。
- ENH-01 3 键（`styles`/`app`/`client`）LF 重绑 + 「PROD-24 重验登记」（`regression_current` **44 路由 / 823 单测**）。
- 路由/schema pin 更新：43→**44**、77→**83**（test_prod14/16/18/20/21/22/23）；`test_prod22_sandbox` 的 views 断言同步
  （`demoMode && views.length > 10`）。
- 未触碰后端发送链路/真实平台适配器/真实入口；未新增前端依赖。

## 6. 口径声明与已知限制

- 全部离线单测 + TestClient + 隔离演示库无头 Chrome/CDP 实机；不是真实模型效果评测或真实平台联调；未向真实用户发送消息、
  未用真实凭据。
- 自然语言解析为**规则式**（平台词/状态词/时间词/停用词 + 关键词片段），不是通用 NLP；未接入向量检索/语义排序；
  未覆盖的说法会进入关键词候选。`keyword` 取最长剩余片段（并列取先出现）；`keywords` 给出全部片段但检索只用 `keyword`。
- 日期按 `occurred_at` 前 10 位（消息本地日期）比较；"今天" 以服务器 UTC 日期为准（可注入 now）；未做时区换算。
- 模型降级时**丢弃**平台/状态/日期条件、只按关键词重搜（`filters_used` 仅 keyword）；无关键词时退化为无关键词过滤（全量）。
- 命中摘要引用最多 10 条、结论最多 5 条（`matched` 为总数）；未做多轮追问/问答历史；不写 `ai_calls`（不改 PROD-06 摘要指标）。
- 未加新表/新审计动作（只读查询）；PROD-25 仍未解锁。
