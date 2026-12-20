# PROD-23 规则自动化中心（无代码规则）验证报告

- 任务：PROD-23（Phase 8 / G8，**Could**，Dev-Core，human_required=false，依赖 PROD-13、PROD-18）
- 实施日期：2026-12-20
- 契约依据：`docs/design/adr/0011-rule-automation.md`（Owner 对话「继续下一步」；5 路径 / 11 schema / 3 审计动作增量）
- 设计说明：`docs/design/rule-automation-design.md`
- 绑定验证（冻结后）：`src/runtime/rules.py`（含 `rule`、`hit_count`）、
  `web/src/components/RuleCenter.vue`（含 `规则自动化`）；命令 `python -m unittest tests.test_prod23_rules -v`

## 1. 交付物

| 交付物 | 说明 |
|---|---|
| `src/runtime/rules.py` | `clean_conditions` / `clean_actions` / `message_matches` / `message_view` + `RuleStore`（create / update / list / get / preview / run / marks）+ `clear_rules`；`rules` / `rule_hits` / `rule_marks` 三表（SQLite/MySQL 双 DDL） |
| `src/runtime/app.py` | 5 条 ADR-0011 路径（6 方法）：`GET/POST /api/v1/rules`、`PATCH /api/v1/rules/{ruleId}`、`POST .../preview`、`POST .../run`、`GET /api/v1/rules/marks`；create/update/run 写审计 |
| `src/runtime/audit.py` | 新增 `rule.create` / `rule.update` / `rule.run` 三个动作 |
| `src/runtime/demo.py` | 演示库 reset 清空 `rules` / `rule_hits` / `rule_marks` |
| `contracts/openapi.json` | +5 paths（38→43）、+11 schemas（66→77）、AuditLogEntry.action +3、新 tag `Rules` |
| `web/src/components/RuleCenter.vue` | 「规则自动化」视图：新建规则表单、规则列表（启停/预览/执行/命中计数）、预览结果、执行结果、内部标记、最近规则审计 |
| `web/src/api/client.js` | `rules`/`rule`/`rulePreview`/`ruleRun`/`ruleMarks`/`audit` 路由；`{ruleId}` 展开；7 个方法 |
| `web/src/App.vue` | `RULE_VIEW`「规则自动化」（rail「自动化」组，始终可见；演示模式该组还有沙盘）；`views` computed = `[...BASE_VIEWS, RULE_VIEW]` (+ 演示 sandbox)；`<RuleCenter @select>`；Alt+1..8 不变 |
| `web/src/styles.css` | `.rule-*` 样式（复用令牌；≤620px 收窄） |
| `tests/test_prod23_rules.py` | **37** 项离线单测（条件 9 / RuleStore 17 / 契约前端 7 / HTTP 8，含 1 项 source 红线） |
| `docs/design/adr/0011-rule-automation.md`、`docs/design/rule-automation-design.md`、本报告 | ADR、设计、验证记录 |
| 验证规则冻结 | `feature_list.json` PROD-23 `verification.ready=true`（独立提交 `d75cfac`） |

## 2. DoD 对照

| DoD | 结论 | 依据 |
|---|---|---|
| 条件（平台/关键词/发送人/类型/时段）→ 动作（打标/待办/通知/星标），只做内部动作 | PASS | 条件 5 维度（含跨零点时段）与 4 动作全部实算；实机创建「关键词=报销 → 打标财务报销 + 星标」→ 执行后 `rule_marks` 1 条、`rule_hits` 1 条；前后消息 `stored/1` 不变（3 条全部） |
| 规则预览、启停、命中计数、审计；不自动回复、不自动确认 | PASS | 预览只读（`matched_count=1`、`#1` 摘要；marks=0、hit_count=0）；执行 → 命中 1 / 新增 1 / 累计 1；再执行 → 新增 0 / 累计 1（幂等）；停用→已停用，启用→已启用；`hit_count` 由 `rule_hits` 实算；审计 `rule.create` / `rule.run` / `rule.update` 均可见且 API 复核 2 条 `rule.run`、2 条 `rule.update`；`rules.py` 不调用回复/确认/状态推进 |
| 新增离线单测 ≥12 项（冻结阈值） | PASS | `tests/test_prod23_rules.py` **37** 项通过 |
| 契约与验证规则（ADR-0011） | PASS | 43 路径 / 77 schema；5 路径受会话保护；admin 写 / 任意登录读预览；422/404 校验；`feature_list` ready=true |

## 3. 实跑结果（2026-12-20）

| 命令 | 退出码 | 结果 |
|---|---|---|
| python -m unittest tests.test_prod23_rules -v | 0 | **37** 项通过 |
| python -m unittest discover -s tests -p "test_*.py" | 0 | **791** 用例 OK（12 跳过=MySQL 环境门） |
| python -m unittest discover -s .harness/scripts -p "test_*.py" | 0 | 43 用例 OK |
| node --test（前端 12 个纯逻辑文件） | 0 | **146/146** |
| npm run build / npm run lint（cwd=web） | 0 | 构建成功；lint 0 |
| python .harness/scripts/check_web.py | 0 | 8/8 |
| python .harness/scripts/check_cl01.py --min-steps 7 --min-test-count 8 | 0 | 8/8 |
| python .harness/scripts/check_prod_archive_view.py | 0 | 8/8 |
| python .harness/scripts/check_prod_ai_provider.py | 0 | 8/8 |
| python .harness/scripts/check_prod_desktop_notify.py | 0 | 8/8 |
| python .harness/scripts/check_enh_ui.py | 0 | 8/8（重绑后） |
| 隔离演示库 + 无头 Chrome/CDP（`.runtime/p23_browser.mjs`，临时） | 0 | **20/20**，6 张截图 |
| harness.py validate / ci | 0 | 通过 |
| harness.py verify PROD-23 | 0 | 通过并归档 `.harness/evidence/PROD-23/result.json` |

## 4. 实机 20 项（真实键鼠，隔离演示库，端口 8028）

1. 真实键盘登录（demo_serve）→ 跳过首次引导；rail 出现「规则自动化」（自动化组）+ 演示沙盘，共 10 个入口；
2. 打开「规则自动化中心」：明示只做内部动作 / 不自动回复 / 不自动确认 / 不改状态 / 不写 outbox；初始无规则；
3. 填表单：规则名称「报销打标」、关键词「报销」、打标文本「财务报销」、勾选「加星标」→ 创建规则 → 列表出现
   `#1 报销打标 已启用 命中 0 条`，条件/动作摘要正确；
4. 点「预览」→ 只读：匹配 1 条消息 + `#1` 摘要；预览后 marks=0、hit_count=0（未写入）；
5. 点「执行规则」→ 匹配 1 / 新增命中 1 / 累计命中 1 / 内部标记 1；列表命中 `1 条`；内部标记显示
   `#1 · 规则 #1 报销打标 · 打标：财务报销 · ★ 星标`；审计区显示 `rule.create` 与 `rule.run`（p23-admin）；
6. 再点「执行规则」→ 新增命中 0 / 累计命中 1（幂等）；内部标记仍 1 条；
7. 点「停用」→ 已停用；点「启用」→ 已启用；审计 `rule.update` 2 条；
8. 点内部标记 `#1` → 回消息值班台并选中该消息（`演示同事 · 钉钉 · #1`）；
9. 规则创建/预览/执行/启停前后，3 条消息 `status`/`version` 不变（`1:stored:1|2:stored:1|3:stored:1`）；
10. API 复核：`rule.run` 审计 2 条；规则 `hit_count=1`、`enabled=true`；全程 0 条意外控制台报错。

## 5. 级联与门禁

- 失效闭包 **35** 项（SEED 16：CL-01、DS-05、ENH-01、IM-03、IM-04、IM-05、IM-06、PROD-06、PROD-07、PROD-08、
  PROD-10、PROD-12、PROD-14、PROD-20、PROD-21、QA-02）。
- 两轮重验（round1 诚实失败归档解锁 validate → round2 全过）；round2 顺序：
  `DS-05 → IM-03 → IM-04 → PROD-06 → PROD-07 → DS-06 → PROD-08 → PROD-09 → PROD-12 → PROD-17 → PROD-18 → PROD-22 →
  QA-02 → IM-05 → PROD-10 → PROD-11 → PROD-13 → PROD-14 → PROD-15 → PROD-16 → PROD-19 → PROD-20 → PROD-21 → IM-06 →
  QA-03 → QA-04 → gate G4 → IM-07 → CL-01 → DP-01 → DP-02 → CL-02 → DP-03 → CL-03 → CL-04 → ENH-01`
  （G4–G8 人工批准人：廖俊健）。
- 重闭 **G2/G3/G4/G5/G6/G7/G8**；G8=17/19（13 Must + PROD-20/21/22/23）。
- ENH-01 3 键（`styles`/`app`/`client`）LF 重绑 + 「PROD-23 重验登记」（`regression_current` **43 路由 / 791 单测**）。
- 路由/schema pin 更新：38→**43**、66→**77**（`test_prod14_batch`、`test_prod16_export`、`test_prod18_notifications`、
  `test_prod20_advisor`、`test_prod21_briefing`、`test_prod22_sandbox`）；`test_prod22_sandbox` 对 App.vue 的 views 断言同步更新；
  `test_prod19_help_pwa` 的 `views.value[action.index]` 断言保留。
- 未触碰后端发送链路/真实平台适配器/真实入口；未新增前端依赖。

## 6. 口径声明与已知限制

- 全部离线单测 + TestClient + 隔离演示库无头 Chrome/CDP 实机；不是真实平台/真实生产联调；未向真实用户发送消息、未用真实凭据。
- 「待办 / 通知」是 `rule_marks.todo` / `rule_marks.notify` **内部标记**：不写 PROD-13 待办状态、不写 PROD-18 站内通知中心、
  不推 WS/桌面通知；本轮未扩 WS 契约。
- 打标/星标仅在规则中心「内部标记」区可见（可按 `#message_id` 回链消息）；不改消息卡片展示、不改消息状态。
- 规则触发为显式「预览 / 执行」；未接入入站实时自动触发/定时调度；`enabled` 为状态标记（不阻止显式执行；UI 仍可点执行）。
- 未做规则删除、优先级/冲突消解、正则/NLP 条件；条件为包含匹配 + 平台/类型精确 + 时段按消息自身时区。
- PROD-24~25 仍未解锁。
