# Harness 进度与交接

> 本文件只记录导航信息，不替代事实源。实时任务状态运行 `python .harness/scripts/harness.py status` 查看；唯一任务状态见 `feature_list.json`，唯一验收结论见验证命令与 `evidence/`。
> 2026-12-17 之前的完整交接历史已归档到 `.harness/history/progress-archive-2026-12-17.md`。平时只读本页；需要追溯时再查归档或 Git 历史。

## 当前交接（2026-12-20：PROD-24 问消息（自然语言检索问答）落地并收口，56/57；G0–G8 全闭，G8=18/19）

- **写本文时状态**：`status` **56/57**；`validate` / `ci` 绿；**G0–G8 全闭**（`gate_state.json` 全 `passed=true`，G8=18/19：13 Must + PROD-20/21/22/23/24）；剩余 **1 项 Could：PROD-25 跨平台同事件合并**（`verification.ready=false` 未冻结）。
- **owner 本轮裁决**：沿用既有批准线（廖俊健）与 commit+push 授权（「继续下一步」）；按上一轮先决条件先冻结 PROD-24 规则 + ADR-0012（`3a93797`）再实施。
- **完成 PROD-24（问消息 · 自然语言检索问答；ADR-0012 契约增量 1 路径 / 6 schema，只读）**：① 新增 `src/runtime/ask.py`：自然语言解析（平台词 飞书/钉钉/feishu/dingtalk、状态词 待处理/已回复/已确认/已处理/回复中/失败/死信/忽略…、日期词 今天/昨天/最近N天/最近一周/本周/显式 YYYY-MM-DD 或区间、关键词=去停用词后剩余片段取最长+keywords）、`search_messages` 复用 F-01 `repo.list_messages`（platform/status/q/date_from/date_to）、`AskService.ask` → `filters/filters_used/search_mode(structured|keyword|keyword_fallback)/matched/answer/conclusions/references/created_at`；AI 摘要沿用 PROD-06 四类降级；**降级时丢弃平台/状态/日期、仅按 keyword 重搜**（keyword_fallback）+ 规则式回答；`matched=0` 不调模型给引导；不写 ai_calls（不改 PROD-06 摘要指标口径）；② 契约（43→44 路径 / 77→83 schema）：`POST /api/v1/ask`（已登录 admin/agent 同权）；新 schema AskRequest/AskFilters/AskAnswer/AskConclusion/AskReference/AskResult；`app.py` 装配 `AskService`；无新表/无新审计动作；③ 前端：`web/src/components/AskPanel.vue`（输入+4 示例 chip、检索方式标签、解析条件、AI/规则式回答 + 降级原因、结论 `#message_id` 可点击、引用消息可点击、只读声明）+ `App.vue` 第 11 视图 `ASK_VIEW`「问消息」（rail「自动化」组：规则自动化→问消息→（演示）可靠性演练；`views` computed=`[...BASE_VIEWS,RULE_VIEW,ASK_VIEW]`+演示 sandbox；Alt+1..8 不变）+ `client.js` `ask` 路由/方法 + `styles.css` `.ask-*`；未新增依赖；④ 新增 `tests/test_prod24_ask.py` **32 项**；`docs/design/adr/0012-ask-messages.md`、`docs/design/ask-messages-design.md`、`docs/testing/prod24-ask-messages-report.md`。
- **红线验证**：`ask.py` 无写表/改状态/发送调用（源码扫描 + 消息/历史/outbox 快照 + 审计计数 + ai_calls 计数）；HTTP 匿名 401、agent 200（沿用会话权限）；实机全程消息 `stored/1` 不变、审计数不变。
- 回归：产品单测 **823** 项 OK（12 跳过=MySQL 环境门；新增 32 项）；Harness 43；前端 12 文件 **146/146**；`npm run build` / `npm run lint` 0；`check_web`/`check_cl01`/`check_prod_archive_view`/`check_prod_ai_provider`/`check_prod_desktop_notify`/`check_enh_ui` 均 8/8；**无头 Chrome/CDP 实机 14/14**（真实键鼠：登录→rail 11 入口（自动化组 规则自动化/问消息/（演示）可靠性演练）→打开问消息→点示例「昨天飞书关于发票的消息有哪些？」→解析 平台=飞书·日期 12-19·关键词发票→结构化筛选→AI 回答→命中 1 条 `#2`→结论 `#2` 回链原文→返回问「发票」→关键词搜索命中 2→切 deepseek 缺密钥再问→关键词搜索（模型降级）+规则式回答+命中 2（丢条件）→恢复 mock→「最近 3 天关于打印机」→结构化筛选命中 1 `#4`→「火星基地」→命中 0 无结论给引导→消息/审计只读不变→0 意外控制台报错）。
- 收口：级联闭包 **36** 项（SEED 15：CL-01、DS-05、ENH-01、IM-03、IM-04、IM-05、IM-06、PROD-06、PROD-07、PROD-08、PROD-12、PROD-14、PROD-20、PROD-21、QA-02；含 PROD-23 下游）；round2 顺序 `DS-05 → IM-03 → IM-04 → PROD-06 → PROD-07 → DS-06 → PROD-08 → PROD-09 → PROD-12 → PROD-17 → PROD-18 → PROD-22 → QA-02 → IM-05 → PROD-10 → PROD-11 → PROD-13 → PROD-14 → PROD-15 → PROD-16 → PROD-19 → PROD-20 → PROD-21 → PROD-23 → IM-06 → QA-03 → QA-04 → @G4 → IM-07 → CL-01 → DP-01 → DP-02 → CL-02 → DP-03 → CL-03 → CL-04 → ENH-01`（G4–G8 廖俊健）；重闭 G2/G3/G4/G5/G6/G7/G8；ENH-01 3 键（styles/app/client）LF 重绑 + 「PROD-24 重验登记」（`regression_current` 44 路由 / 823 单测）；路由 pin 43→44 / schema 77→83（test_prod14/16/18/20/21/22/23）；test_prod22 views 断言 `demoMode && views.length > 10`。
- 提交：`3a93797` chore(harness) 冻结 PROD-24 验证规则 + ADR-0012；本笔 PROD-24 实现 + 契约/前端/测试/文档 + 级联重验 + 门禁重闭 + 进度（`git log -1` 可查）。
- **唯一推荐下一动作**：**PROD-25 跨平台同事件合并**（最后一项 Could；依赖 PROD-08；提案 I-06：内容归一化 + 时间窗识别近似重复 → 聚合统一事件并保留来源；处理一次联动关联消息；支持手动合并/拆分与撤销；**契约/schema 增量须另走 ADR-0013**，先冻结规则再实施）。若完成则 57/57 全绿。
- 边界与遗留：问消息解析为规则式（非通用 NLP/未接向量检索）；关键词=去停用词后最长片段，`keywords` 仅供参考；日期按 occurred_at 前 10 位（本地日期）比较、"今天" 用服务器 UTC 日期；降级丢平台/状态/日期仅按关键词（无关键词时退化为全量）；引用≤10/结论≤5（matched 总数）；无多轮追问/问答历史；不写 ai_calls；未做真实模型评测/真实平台联调；PROD-19~23 边界沿用；2 个 `.miora` 文件仍未纳入版本控制。

## 上一轮交接（2026-12-20：PROD-23 规则自动化中心（无代码规则）落地并收口，55/57；G0–G8 全闭，G8=17/19）

- **写本文时状态**：`status` **55/57**；`validate` / `ci` 绿；**G0–G8 全闭**（`gate_state.json` 全 `passed=true`，G8=17/19：13 Must + PROD-20/21/22/23）；剩余 2 项 Could（PROD-24 问消息、PROD-25 跨平台合并，`verification.ready=false` 未冻结）。
- **owner 本轮裁决**：沿用既有批准线（廖俊健）与 commit+push 授权（「继续下一步」）；按上一轮先决条件先冻结 PROD-23 规则 + ADR-0011（`d75cfac`）再实施。
- **完成 PROD-23（规则自动化中心 · 无代码规则；ADR-0011 契约增量 5 路径 / 11 schema / 3 审计动作）**：① 新增 `src/runtime/rules.py`：条件 5 维（platform / keyword 忽略大小写包含 / sender 包含 / message_type / time_from-time_to 按 occurred_at 自身时区、支持跨零点）+ 动作 4 种（tag 打标≤20 / todo / notify / star，至少 1 项）+ `RuleStore`（create/update/list/get/preview/run/marks）+ `rules`/`rule_hits`/`rule_marks` 三表（SQLite/MySQL 双 DDL）+ `clear_rules`；`preview` 只读（最多 50 条摘要）；`run` 幂等写 hits/marks 并返回 matched/new_hits/hit_count/applied；`hit_count` 由 rule_hits 实算；② `audit.py` 增 `rule.create`/`rule.update`/`rule.run`；`app.py` 5 条路由（GET/POST `/api/v1/rules`、PATCH `/api/v1/rules/{ruleId}`、POST `.../preview`、POST `.../run`、GET `/api/v1/rules/marks`；写操作 admin，预览/读任意登录）；`demo.py` reset 清规则三表；③ 契约 38→43 路径 / 66→77 schema + AuditLogEntry.action +3 + 新 tag `Rules`；④ 前端：`web/src/components/RuleCenter.vue`（新建规则表单、规则列表含启停/预览/执行/命中计数、预览结果、执行结果、内部标记含 #message_id 回链、最近规则审计）+ `App.vue` 第 10 视图 `RULE_VIEW`「规则自动化」（rail「自动化」组，始终可见；演示模式该组还含沙盘；`views` computed = `[...BASE_VIEWS, RULE_VIEW]` + 演示 sandbox；Alt+1..8 不变）+ `client.js` rules 系列 5 路由/7 方法（`{ruleId}` 展开、`listAudit`）+ `styles.css` `.rule-*`；未新增依赖；⑤ 新增 `tests/test_prod23_rules.py` **37 项**；`docs/design/adr/0011-rule-automation.md`、`docs/design/rule-automation-design.md`、`docs/testing/prod23-rule-automation-report.md`。
- **红线验证**：只做内部动作——`rules.py` 不调用 `accept_reply`/`confirm_ack`/`update_status`、不写 messages/outbox、不发平台请求；单测 + HTTP + 实机前后 3 条消息 `stored/1` 不变（状态历史/outbox 快照亦不变）；「待办/通知」为 `rule_marks.todo`/`notify` 内部标记（不改 PROD-13 待办状态、不写 PROD-18 通知中心/WS）；打标/星标只在规则中心「内部标记」区（可按 id 回链）。
- 回归：产品单测 **791** 项 OK（12 跳过=MySQL 环境门；新增 37 项）；Harness 43；前端 12 文件 **146/146**；`npm run build` / `npm run lint` 0；`check_web`/`check_cl01`/`check_prod_archive_view`/`check_prod_ai_provider`/`check_prod_desktop_notify`/`check_enh_ui` 均 8/8；**无头 Chrome/CDP 实机 20/20**（真实键鼠：登录→rail 10 入口（自动化组 规则自动化+沙盘）→打开规则中心→填表创建「报销打标」（关键词报销→打标财务报销+星标）→预览只读 1 条 `#1`（marks=0/hits=0）→执行（匹配1/新增1/累计1/标记1）→命中计数1、内部标记 `#1 打标 财务报销 ★ 星标`、审计 rule.create/rule.run→再执行幂等（新增0/累计1）→停用→启用（rule.update×2）→点标记 `#1` 回链选中→消息 stored/1 不变→API 复核→0 意外控制台报错）。
- 收口：级联闭包 **35** 项（SEED 16：CL-01、DS-05、ENH-01、IM-03、IM-04、IM-05、IM-06、PROD-06、PROD-07、PROD-08、PROD-10、PROD-12、PROD-14、PROD-20、PROD-21、QA-02）；round2 顺序 `DS-05 → IM-03 → IM-04 → PROD-06 → PROD-07 → DS-06 → PROD-08 → PROD-09 → PROD-12 → PROD-17 → PROD-18 → PROD-22 → QA-02 → IM-05 → PROD-10 → PROD-11 → PROD-13 → PROD-14 → PROD-15 → PROD-16 → PROD-19 → PROD-20 → PROD-21 → IM-06 → QA-03 → QA-04 → @G4 → IM-07 → CL-01 → DP-01 → DP-02 → CL-02 → DP-03 → CL-03 → CL-04 → ENH-01`（G4–G8 廖俊健）；重闭 G2/G3/G4/G5/G6/G7/G8；ENH-01 3 键（styles/app/client）LF 重绑 + 「PROD-23 重验登记」（`regression_current` 43 路由 / 791 单测）；路由 pin 38→43 / schema 66→77（test_prod14/16/18/20/21/22）；test_prod22 对 App views 断言同步更新。
- 提交：`d75cfac` chore(harness) 冻结 PROD-23 验证规则 + ADR-0011；本笔 PROD-23 实现 + 契约/前端/测试/文档 + 级联重验 + 门禁重闭 + 进度（`git log -1` 可查）。
- **唯一推荐下一动作**：**PROD-24 问消息：自然语言检索问答**（提案 I-05；依赖 PROD-08、PROD-20 均已通过；自然语言→结构化筛选→只读摘要+message_id 回链，模型不可用退关键词搜索；需新增契约与 ADR-0012 → 先冻结规则再实施）。最后一主项：PROD-25 跨平台同事件合并（契约/schema 增量较大，须另走 ADR）。
- 边界与遗留：规则由显式「预览/执行」触发（未接入入站自动触发/定时任务）；`enabled` 为状态标记（不阻止显式执行）；「待办/通知」为内部标记（不写 PROD-13 待办、不写 PROD-18 通知中心/WS）；打标/星标仅在规则中心可见，不改消息卡展示/状态；未做规则删除、优先级/冲突消解、正则/NLP；未做真实平台/真实供应商联调；PROD-19~22 边界沿用；2 个 `.miora` 文件仍未纳入版本控制。

## 上一轮交接（2026-12-20：PROD-22 可交互可靠性沙盘落地并收口，54/57；G0–G8 全闭，G8=16/19）

- **写本文时状态**：`status` **54/57**；`validate` / `ci` 绿；**G0–G8 全闭**（`gate_state.json` 全 `passed=true`，G8=16/19：13 Must + PROD-20/21/22）；剩余 3 项 Could（PROD-23~25，`verification.ready=false` 未冻结）。
- **owner 本轮裁决**：沿用既有批准线（廖俊健）与 commit+push 授权（「继续」）；按上一轮交接先决条件，先冻结 PROD-22 规则 + ADR-0010（`77da3d3`）再实施。
- **完成 PROD-22（可交互可靠性沙盘；仅演示端点，ADR-0010，**无冻结契约增量**）**：① 新增 `src/runtime/sandbox.py`：`SCENARIO_META`/`TEST_REFS`/`SandboxRunner`/`list_scenarios`，5 场景——`duplicate`（重复事件幂等）、`rate_limit_429`（500/1000/2000/4000ms 退避 5 次尝试 → send_failed）、`token_expired`（401 → Token 刷新 → 新 Token 重发 replied）、`send_timeout`（TimeoutError → send_failed 不自动重发）、`crash_recovery`（replying → `repo.recover_interrupted()` → send_failed）；每个场景返回 `expected/actual/verdict/checks`、`state_flow`（真实 status_history）、`attempts/retry_count/backoff_ms/token_refreshes`、`degraded/degrade_reason`、`steps`、`test_refs`、`message_id`、`transport=SandboxMockTransport`；② `demo.py` 仅演示入口注册契约外端点 `GET /api/v1/demo/scenarios`、`POST /api/v1/demo/scenarios/{scenario_id}/run`（无 openapi 改动，仍 38 路径 / 66 schema；真实入口 404）；③ 前端：`web/src/components/SandboxPanel.vue`（5 场景按钮 + 预期 vs 实际两栏 + 状态流转/尝试重试/退避/Token 刷新/降级标志 + 逐项对照 ✓/✗ + 实时步骤 + 单测名 + 合成消息回链）；`App.vue` 增 `demoMode` 探测（`/api/v1/demo/mode`）与 `views` computed（演示模式追加第 9 视图 `SANDBOX_VIEW`「可靠性演练」，**不占 Alt+1..8**）、rail 运维组按钮、`<SandboxPanel @select="selectMessage">`；`styles.css` `.sandbox-*`；未新增依赖；④ 新增 `tests/test_prod22_sandbox.py` **29 项**（场景目录/单测名可解析 3、Runner 12、前端 5、HTTP 9）；`docs/design/adr/0010-reliability-sandbox.md`、`docs/design/reliability-sandbox-design.md`、`docs/testing/prod22-reliability-sandbox-report.md`。
- **红线验证**：仅演示入口挂载（serve.py 无 sandbox/demo 字样；openapi 无 `/demo/`；真实 app 请求 404；`client.js` 无 demo 路由）；合成事件 + 场景内内存 MockTransport（socket.connect patch 抛错仍全过；演示适配器 `MockTransport.requests` 全程 [0,0]）；只在演示库执行且 `demo.reset()` 可清；沙盘结果不落库。
- 回归：产品单测 **754** 项 OK（12 跳过=MySQL 环境门；新增 29 项）；Harness 43；前端 12 文件 **146/146**；`npm run build` / `npm run lint` 0；`check_web`/`check_cl01`/`check_prod_archive_view`/`check_prod_ai_provider`/`check_prod_desktop_notify`/`check_enh_ui` 均 8/8；**无头 Chrome/CDP 实机 25/25**（真实键鼠：演示入口登录→rail 出现「可靠性演练」（9 入口）→Alt+6 仍交班简报→5 场景按钮→429（5/4、退避 500/1000/2000/4000、已降级、send_failed、状态流转、单测名、5 项对照/8 步）→Token（2/1、刷新 1、replied）→超时（1/0、TimeoutError、send_failed）→崩溃恢复→重复事件→「查看本次合成消息 #5」回链→5 条【演示】消息→0 意外控制台报错）。
- 收口：级联闭包 **13** 项（SEED `{IM-05, ENH-01, CL-01}`）：IM-05 → IM-06 → QA-03 → QA-04 → @G4 → IM-07 → CL-01 → DP-01 → DP-02 → CL-02 → DP-03 → CL-03 → CL-04 → ENH-01（G4–G8 廖俊健）；重闭 G2/G3/G4/G5/G6/G7/G8；ENH-01 2 键（styles/app）LF 重绑 + 「PROD-22 重验登记」（`regression_current` 38 路由 / 754 单测）；`help.js`/`client.js`/`openapi.json`/`app.py` 未改（无路由 pin 变更）；`test_prod19_help_pwa` 对 App 的 views 断言更新为 `views.value[action.index]`。
- 提交：`77da3d3` chore(harness) 冻结 PROD-22 验证规则 + ADR-0010；本笔 PROD-22 实现 + 沙盘前端/测试/文档 + 级联重验 + 门禁重闭 + 进度（`git log -1` 可查）。
- **唯一推荐下一动作**：**PROD-23 规则自动化中心（无代码规则）**（提案 I-04；条件→动作仅内部动作：打标/待办/通知/星标，规则预览/启停/命中计数/审计；需新增契约与 ADR-0011 → 先冻结规则再实施）。其余 Could：PROD-24 问消息 / PROD-25 跨平台合并。
- 边界与遗留：沙盘故障为模拟注入（429/401/超时由内存 transport 返回），不等于真实平台故障现场验收；「实时展示」为点击即时呈现（非推送流）；`crash_recovery` 调真实 `recover_interrupted()` 会作用于演示库所有 replying 消息（如实返回 recovered_total）；沙盘结果不落库、运行会新增合成消息（reset 可清）；未做真实平台/真实供应商联调；PROD-19~21 边界沿用；2 个 `.miora` 文件仍未纳入版本控制。

## 上一轮交接（2026-12-20：PROD-21 交班简报 / 值班日报落地并收口，53/57；G0–G8 全闭，G8=15/19）

- **写本文时状态**：`status` **53/57**；`validate` / `ci` 绿；**G0–G8 全闭**（`gate_state.json` 全 `passed=true`，G8=15/19：13 Must + PROD-20 + PROD-21）；剩余 4 项 Could（PROD-22~25，`verification.ready=false` 未冻结）。
- **owner 本轮裁决**：沿用既有批准线（廖俊健）与 commit+push 授权（「继续下一动作」）；按上一轮交接先决条件，先冻结 PROD-21 规则 + ADR-0009（`97f33cf`）再实施。
- **完成 PROD-21（交班简报 / 值班日报；ADR-0009 契约增量 4 路径 / 6 schema）**：① 新增 `src/runtime/briefing.py`：时间窗校验（缺省最近 8 小时、闭区间 occurred_at、UTC 归一、≤31 天、起止成对）+ 实算（new/closed/pending/failed/timeout/awaiting_receipt/completion_rate/首响均值/办结均值/高频分类/by_platform/by_status/links）+ AI 摘要（沿用 PROD-06 四类降级，失败 `source=rule`、`text=""` 退纯数据版）+ `briefings` 快照表（冻结 snapshot_json）+ `render_markdown`/`render_csv`/`export_briefing_file` + 人工 `handover`（只记 by/at/note）+ `clear_briefings`；② 契约（34→38 路径 / 60→66 schema）：`POST/GET /api/v1/briefings`、`GET /api/v1/briefings/{briefingId}`、`GET /api/v1/briefings/{briefingId}/export?format=markdown|csv`、`POST /api/v1/briefings/{briefingId}/handover`；新 schema BriefingGenerateRequest/BriefingCounts/BriefingSummary/BriefingSnapshot/BriefingList/BriefingHandoverRequest；`app.py` 接线；`demo.py` reset 清 `briefings`；③ 前端：新增 `web/src/components/BriefingPanel.vue` 与第 8 个主视图「交班简报」（`App.vue` 增 view、`briefingFocus`、`focusFromBriefing`、`@drill`；`help.js` Alt+1..8 与 8 视图说明）；`MessageWorkbench.vue` 增 `focusIds`/`focusLabel` 回链过滤（缺失 id 补拉 `getMessage` + 横幅 + 清除，`filterMessages` 语义不变）；`client.js` 增 4 路由/5 方法（`{briefingId}` 展开、导出 text 模式）；`styles.css` `.briefing-*`/`.briefing-focus`；未新增依赖；④ 新增 `tests/test_prod21_briefing.py` **42 项**（窗口 3 / 统计 4 / 生成 7 / 降级 6 / 交班与导出 6 / 契约前端 7 / HTTP 9）；`docs/design/adr/0009-shift-briefing.md`、`docs/design/shift-briefing-design.md`、`docs/testing/prod21-shift-briefing-report.md`。
- **红线验证**：生成/交班前后消息 `status`/`version`、状态历史计数与 outbox 计数不变（单测快照 + HTTP + 实机 stored/confirmed 前后一致）；`briefing.py` 不调用 `confirm_ack`/`update_status`/`reply`、不写 messages/outbox；「确认交班」仅人工 POST 记边界；快照 `disclaimer` 明示「只统计，不代替人工确认」。
- 回归：产品单测 **725** 项 OK（12 跳过=MySQL 环境门；新增 42 项）；Harness 43；前端 12 文件 **146/146**；`npm run build` / `npm run lint` 0；`check_web`/`check_cl01`/`check_prod_archive_view`/`check_prod_ai_provider`/`check_prod_desktop_notify`/`check_enh_ui` 均 8/8；**无头 Chrome/CDP 实机 22/22**（真实键鼠：登录→Alt+6 简报→生成（新增 3/已办结 1/待处理 1/回执超时 1/待回执 1/33%/首响 10.0 分钟/办结 20.0 分钟）→ AI 摘要→点击「新增」回链过滤 3 条→清除→复制 Markdown→导出 .md 下载 + .csv→确认交班（by/at/note，消息不变）→切 deepseek 缺密钥重新生成→纯数据版→历史 2 条→0 意外控制台报错）。
- 收口：级联闭包 **34** 项（SEED 15：CL-01、DS-05、ENH-01、IM-03、IM-04、IM-05、IM-06、PROD-05、PROD-06、PROD-07、PROD-08、PROD-12、PROD-14、PROD-20、QA-02）；round2 顺序 `DS-05 → IM-03 → IM-04 → PROD-05 → PROD-06 → PROD-07 → DS-06 → PROD-08 → PROD-09 → PROD-12 → PROD-17 → PROD-18 → QA-02 → IM-05 → PROD-10 → PROD-11 → PROD-13 → PROD-14 → PROD-15 → PROD-16 → PROD-19 → PROD-20 → IM-06 → QA-03 → QA-04 → @G4 → IM-07 → CL-01 → DP-01 → DP-02 → CL-02 → DP-03 → CL-03 → CL-04 → ENH-01`（G4–G8 廖俊健）；重闭 G2/G3/G4/G5/G6/G7/G8；**ENH-01 4 键（styles/app/workbench/client）重绑 + PROD-05 组件重绑**，两报告均登记「PROD-21 重验登记」（`regression_current` 38 路由 / 725 单测）；路由 pin 34→38（test_prod14/test_prod18/test_prod16/test_prod20）；help 快捷键 1–7→1–8（help.js/help.test.js/test_prod19）。
- 提交：`97f33cf` chore(harness) 冻结 PROD-21 验证规则 + ADR-0009；本笔 PROD-21 实现 + 契约/前端/测试/文档 + 级联重验 + 门禁重闭 + 进度（`git log -1` 可查）。
- **唯一推荐下一动作**：**PROD-22 可交互可靠性沙盘**（提案 I-03「低成本、演示效果最好」；演示模式专用，不改真实入口/冻结契约，仍 `ready=false` → 先补 ADR-0010 与验证规则并单独提交，再实施）。其余 Could：PROD-23 规则自动化 / PROD-24 问消息 / PROD-25 跨平台合并。
- 边界与遗留：分类为 PROD-20 关键词规则分类（启发式）；首响/办结时长取自 `status_history` 首次 `replying`/`confirmed`，缺历史者不计均值（count 如实）；AI 摘要 Mock 为确定性文本、降级退纯数据版；快照为冻结视图（后续状态不回写）；未做 PDF/定时日报/邮件推送；未做真实平台/真实供应商联调；PROD-19/20 边界沿用；2 个 `.miora` 文件仍未纳入版本控制。

## 上一轮交接（2026-12-20：PROD-20 AI 值班参谋（处置建议卡）落地并收口，52/57；G0–G8 全闭，G8=14/19）

- **写本文时状态**：`status` **52/57**；`validate` / `ci` 绿；**G0–G8 全闭**（`gate_state.json` 全 `passed=true`，G8=14/19：13 项 Must + PROD-20 已过）；剩余 5 项 Could（PROD-21~25，`verification.ready=false` 未冻结）。
- **owner 本轮裁决**：沿用既有批准线（廖俊健）与 commit+push 授权（「继续下一步」）；按上一轮交接先决条件，先冻结 PROD-20 验证规则 + ADR-0008（`d8fd65f`），再实施。
- **完成 PROD-20（AI 值班参谋 · 处置建议卡；ADR-0008 契约增量 3 路由 / 5 schema）**：① 新增 `src/runtime/advisor.py`：规则分类（关键词打分五桶 财务报销/账号权限/故障报修/客户咨询/其他）、紧急度 high/medium/low、3 条建议动作、可直接采纳的回复草稿、待办条目、规则研判；`AdvisorService.generate/adopt/metrics` + `advice_cards` 侧表（SQLite/MySQL 双 DDL）；四类降级沿用 PROD-06 口径（budget_exceeded / missing_key / timeout / provider_error），降级全部退回 `rule`；共用 registry 预算 `consume()`；不写 `ai_calls`（建议指标独立实算）；② 契约（31→34 路径 / 55→60 schema）：`POST /api/v1/messages/{messageId}/advice`、`POST /api/v1/advice/{adviceId}/adopt`（kind=draft|todo）、`GET /api/v1/ai/advice-metrics`；新 schema AdviceItem/AdviceTodoItem/AdviceCard/AdviceAdoptRequest/AdviceMetrics；`app.py` 接线；`demo.py` reset 清 `advice_cards`；③ 前端：`web/src/components/AdviceCard.vue`（生成处置建议；分类/紧急度/来源徽标；研判；建议动作；回复草稿「采纳草稿到回复框」；待办「转为待办备注」→ 既有 `PATCH /api/v1/todos/{messageId}` 写内部 note；采纳率展示；每条带 `#message_id` 回链与 rule/AI 标注）；`ConversationReply.vue` 挂载并 `applyAdviceDraft` 仅填 `text`（人工再点发送）；`App.vue` 给 ConversationReply 补 `@select` 接线；`client.js` 增 `adviseMessage/adoptAdvice/adviceMetrics` 与 `adviceId` expand；`styles.css` `.advice-*`；未新增依赖；④ 新增 `tests/test_prod20_advisor.py` **34 项**（规则 5 / 服务 14 / 契约与前端 6 / HTTP 9）；`docs/design/adr/0008-ai-duty-advisor.md`、`docs/design/ai-duty-advisor-design.md`、`docs/testing/prod20-ai-duty-advisor-report.md`。
- **红线验证**：生成/采纳均不改消息 `status`/`version`（快照断言 + 实机 `stored/1` 前后一致）、不写 outbox/history；建议卡源码不调用 `reply/confirm/process/retry`；采纳只是填回复框/写内部待办备注，发送仍走既有 `/reply`。
- 回归：产品单测 **683** 项 OK（12 跳过=MySQL 环境门；新增 34 项）；Harness 43；前端 12 文件 **146/146**；`npm run build` / `npm run lint` 0；`check_web`/`check_cl01`/`check_prod_ai_provider`/`check_prod_archive_view`/`check_prod_desktop_notify`/`check_enh_ui` 均 8/8；**无头 Chrome/CDP 实机 17/17**（真实键鼠：登录→选报销消息→生成卡（财务报销/高/AI 研判）→3 动作+1 待办+#1 回链→采纳草稿填回复框（提示不自动发送）→ stored/1 不变→采纳率 1/1→转为待办备注写入 note→状态仍 stored/1→界面 100%→切 deepseek（缺密钥）重新生成→已降级为规则式+未配置密钥+【规则式研判】→切回 mock→0 意外控制台报错）。
- 收口：级联闭包 **32** 项（SEED 13：CL-01/DS-05/ENH-01/IM-03/IM-04/IM-05/IM-06/PROD-06/PROD-07/PROD-08/PROD-12/PROD-14/QA-02）；round2 顺序 `DS-05 → IM-03 → IM-04 → PROD-06 → PROD-07 → DS-06 → PROD-08 → PROD-09 → PROD-12 → PROD-17 → PROD-18 → QA-02 → IM-05 → PROD-10 → PROD-11 → PROD-13 → PROD-14 → PROD-15 → PROD-16 → PROD-19 → IM-06 → QA-03 → QA-04 → @G4 → IM-07 → CL-01 → DP-01 → DP-02 → CL-02 → DP-03 → CL-03 → CL-04 → ENH-01`（G4–G8 廖俊健）；重闭 G2/G3/G4/G5/G6/G7/G8；ENH-01 4 键（styles/app/reply/client）LF 重绑 + 「PROD-20 重验登记」（`regression_current` 34 路由 / 683 单测）；路由 pin 31→34（test_prod14/test_prod18/test_prod16）。
- 提交：`d8fd65f` chore(harness) 冻结 PROD-20 验证规则 + ADR-0008；本笔 PROD-20 实现 + 契约/前端/测试/文档 + 级联重验 + 门禁重闭 + 进度（`git log -1` 可查）。
- **唯一推荐下一动作**：**PROD-21 交班简报 / 值班日报**（提案 I-02「优先」）；仍 `ready=false` → 先按同一流程由 Arch/Super 补 ADR-0009 与验证规则（`ready=true`）并单独提交，再实施。其余 Could：PROD-22 可靠性沙盘 / PROD-23 规则自动化 / PROD-24 问消息（依赖 PROD-20，已解锁）/ PROD-25 跨平台合并。
- 边界与遗留：规则式分类/紧急度为关键词启发式，不代表语义准确；Mock 研判为 `【摘要】…` 占位，非真实模型评测；采纳率仅统计显式点击（不代表最终发送）；未做建议历史列表/批量建议；未做真实平台/真实供应商联调；PROD-19 的离线/缓存边界沿用；2 个 `.miora` 文件仍未纳入版本控制。

## 上一轮交接（2026-12-20：PROD-19 帮助引导/快捷键/PWA 落地并收口，51/57；G0–G8 全闭，Phase 8 必需 13 项全部通过）

- **写本文时状态**：`status` **51/57**；`validate` / `ci` 绿；**G0–G8 全闭**（`gate_state.json` 全部 `passed=true`，G8=13/13 必需任务通过、人工批准人 廖俊健）；剩余 6 项均为 Could（PROD-20~25，`verification.ready=false` 未冻结）。
- **owner 本轮裁决**：沿用既有批准线（廖俊健）与 commit+push 授权（「继续下一动作：PROD-19」，审批策略 never ask）。
- **完成 PROD-19（帮助引导、快捷键与 PWA；无后端契约增量）**：① 新增 `web/src/ui/help.js`（`ONBOARDING_STEPS` 4 步、`SHORTCUTS` 5 条：Ctrl/⌘+K 命令面板、? 帮助、Alt+1–7 切视图、Alt+R 刷新、Esc 关闭；`resolveShortcut`/`isTypingTarget`/`shouldShowOnboarding`/`markOnboardingSeen`）与 `web/src/components/HelpOverlay.vue`（onboard/shortcuts 双模式，Teleport + dialog + 步骤圆点/上一步/下一步/跳过/开始值班）；② 新增 `web/src/ui/errors.js`（`errorState`+`reportFatal` 首因保留+`installGlobalErrorHandling`：Vue errorHandler / window.error / unhandledrejection）与 `web/src/components/GlobalErrorPage.vue`（全屏兜底：错误名/来源/时间/详情 + 重新加载/返回值班台，不自动重试/不上报）；`main.js` 安装并仅 `import.meta.env.PROD` 注册 SW；③ PWA：`web/public/manifest.webmanifest`（standalone/start_url=/、192/512 真实 PNG 图标）、`web/public/icons/icon-192.png` & `icon-512.png`、`web/public/sw.js`（预缓存静态资源、导航 network-first 回退缓存 `/`、静态资源 cache-first、`/__drafts/` 草稿缓存；**`/api/`、`/ws/`、`/webhooks/` 不拦截不缓存**）、`web/index.html` 加 manifest/theme-color/icon 链接；④ 草稿：`web/src/pwa/offline.js`（localStorage `umm.draft.<id>` + Cache Storage `umm-drafts-v1` 镜像 `/__drafts/<id>` + `registerServiceWorker`）；`ConversationReply.vue` 切换消息恢复草稿、`watch(text)` 自动保存、提交成功/清空后自动删除；`App.vue` 接入 HelpOverlay/GlobalErrorPage/快捷键/顶栏「?」按钮；`styles.css` 新增 `.help-*`/`.error-*`/`.help-btn`（复用令牌，≤620px 收窄）；⑤ 新增 `tests/test_prod19_help_pwa.py` 21 项 + 前端 `help.test.js`(9)/`offline.test.js`(5)；设计 `docs/design/help-onboarding-pwa-design.md` + 报告 `docs/testing/prod19-help-pwa-report.md`。
- 回归：产品单测 **649** 项 OK（12 跳过=MySQL 环境门）；Harness 单测 **43** OK；前端 12 文件 **146/146**；`npm run build`（dist 含 manifest/sw/icons）与 `npm run lint` 0；**无头 Chrome/CDP 实机 22/22**（隔离演示库 `.runtime/p19-demo.sqlite3`，真实键鼠：首登自动引导→翻 4 步→开始值班→刷新不再弹→`?` 开快捷键弹层→Esc→顶栏「?」→Alt+2 待办→Alt+1 值班台→草稿 localStorage+Cache 镜像→刷新重选恢复→SW ready/controller→manifest 200→断网刷新缓存外壳→断网 `/__drafts/` 200 读草稿→恢复在线→window.error 触发全局错误页→返回值班台→0 意外控制台报错）；`check_web`/`check_cl01`/`check_prod_desktop_notify`/`check_prod_ai_provider`/`check_archive_view`/`check_enh_ui` 均 8/8。
- 收口：级联闭包 **13** 项（SEED `{IM-05, ENH-01, CL-01}`）：IM-05 → IM-06 → QA-03 → QA-04 → **gate G4** → IM-07 → CL-01 → DP-01 → DP-02 → CL-02 → DP-03 → CL-03 → CL-04 → ENH-01；两轮重验（round1 诚实失败归档解锁 validate → round2 全过）；G2/G3/G5/G6/G7 重闭（G4–G7 廖俊健）；**ENH-01 app/styles/reply 3 键 LF 重绑 + 报告「PROD-19 重验登记」**（`regression_current` 31 路由 / 649 单测）；未触碰后端与 `contracts/`（仍 31 路径 / 55 schema）。
- **G8 闭合**：`gate G8 --human-approved-by 廖俊健` → 通过（13/13：PROD-07~19，错误 0，归档 `.harness/evidence/G8/result.json`）；**Phase 8 必需基础层 13 项全部通过**，`gate_state` G0–G8 全 `passed=true`。
- 提交：PROD-19 + G8 闭合一笔提交并 push（harness/bootstrap）。
- **唯一推荐下一动作**：若继续，可选 **Could 6 项（PROD-20~25）**——其 `verification.ready=false`，须先按 AGENTS/ADR-0007 由 Arch/Super 补齐并冻结验证规则（`ready=true`）后再实施；否则本期可交付范围（51/57，G0–G8 全闭，必需任务 13/13）已完成，可进入最终交付复核。
- 边界与遗留：`/api/` 永不缓存 → 断网仅可读「应用外壳 + 本地草稿」，登录态/消息数据需网络（不伪造离线数据）；首次引导为 localStorage 本机标记；全局错误页只兜底界面异常不上报；SW 仅生产注册，未做真机手机 PWA 安装验收/推送/Background Sync；**模板管理界面缺口**仍待 Owner 决定（PROD-11 报告第 5 节）；未做真实平台联调、未向真实企业/用户发送消息；根目录两个 .miora 会话文件仍未纳入版本控制。

## 上一轮交接（2026-12-20：PROD-16 导出、备份与数据保留落地并收口，50/57、G0–G7 全闭；G8=12/19）

- **写本文时状态**：`status` **50/57**；`validate` / `ci` 绿；**G0–G7 全闭**（`gate_state.json` 均 `passed=true`）；G8=12/19（PROD-07~18，余 PROD-19 + Could 6 项）。
- **owner 本轮裁决**：沿用既有批准线（廖俊健）与 commit+push 授权（「交接工作，继续p16」，审批策略 never ask）。
- **交接说明**：PROD-16 的实现/设计/测试由上一会话（2026-12-20 10:45–10:50）完成但**未 verify、未级联、未写交接、未提交**；本会话接手复核并收口（`tests.test_prod16_export` 47 项、全量 628 项、node 132 项、build/lint 均通过；`verification`/DoD 未改）。
- **完成 PROD-16（ADR-0007 导出路由与留存配置）**：① 新增 `src/runtime/export.py`——messages/todos/stats 三类 CSV（`csv_safe` 中和 `= + - @ \t \r` 公式注入、LF 无 BOM、`MAX_EXPORT_ROWS=20000` 超限 422 不静默截断、待办导出**不含内部备注 note**、`export_catalog` 下发列定义）；② 新增 `src/runtime/retention.py`——`retention_config` 侧表（双后端 DDL，`UM_RETENTION_DAYS` 默认 90 / 在线 1–3650）、`ARCHIVE_STATUSES=("confirmed","dead")`（与前端归档视图一致）、`is_expired_archive`（归档态+合法日期+严格早于 UTC 截止日；活跃/时间非法保守保留）、`purge` 按 message_id 清 7 张关联表并删 messages 行（`audit_log` 永不删）、`candidates` 只读预估；③ `scripts/backup_runtime.py`——SQLite 真实 `sqlite3.Connection.backup()` 一致性快照 + 恢复命令；MySQL 只生成 `mysqldump`/`mysql` 命令模板（`executed=false`、口令只从 `MYSQL_PWD` 读、不写入输出）、`--dry-run`；④ `app.py` 新增 4 路径：`GET /api/v1/export`、`GET /api/v1/export/{kind}`、`GET/PUT /api/v1/retention`、`POST /api/v1/retention/cleanup`（导出写 `export.csv` 审计；PUT/POST 仅 admin 分别写 `retention.update` / `retention.cleanup`，删 0 条也写）；⑤ `audit.py` 增 3 动作（ACTIONS 18）；⑥ `contracts/openapi.json` 4 路径 / 4 schema / 2 tag（**31 路径 / 55 schema**）、审计枚举 18；⑦ 前端：`client.js` 4 条契约路由 + `listExports`/`exportUrl`/`retention`/`updateRetention`/`cleanupRetention`；`settings/center.js` 增 `EXPORT_OPTIONS`/`validateRetentionDays`/`retentionView`/`cleanupNotice` 并撤销「尚未开放在线修改」；`SettingsCenter.vue`「会话与数据」Tab 加三类 CSV 下载、保留天数/截止日/可清理条数、admin 表单与二次确认清理；⑧ `tests/test_prod16_export.py` **47 项**；设计说明 `docs/design/export-backup-retention-design.md` + 报告 `docs/testing/prod16-export-report.md`。
- 回归：产品单测 **628** 项 OK（12 跳过=MySQL 环境门）；Harness 单测 **43** OK；前端 10 文件 **132/132**；`npm run build` / `npm run lint` 0；真实进程冒烟（uvicorn + create_app + httpx，`.runtime/p16_live_smoke.py`）**17/17**：导出清单、三类 CSV、公式注入中和（`=SUM`→`'=SUM`）、CSV 响应头、默认 90 天 / purgeable=2、PUT 60 / 非法 422、清理只删 2 条超期归档、剩余 2 条、三类审计、匿名 401；`backup_runtime.py` 人工冒烟（临时 SQLite 副本 8192 字节 + MySQL 命令模板）通过；`check_web`/`check_cl01`/`check_prod_ai_provider`/`check_archive_view`/`check_prod_desktop_notify` 均 8/8。
- 收口：级联闭包 **30** 项（SEED 15：CL-01、DS-05、ENH-01、IM-03/04/05/06、PROD-06/07/08/10/11/12/14、QA-02）；两轮重验（round1 诚实失败归档解锁 validate → round2 全过；`@G4` 先于 IM-07、ENH-01 最后）；G2/G3/G5/G6/G7 重闭（G4–G7 廖俊健）；**ENH-01 `client` 单键 LF 重绑 + 报告「PROD-16 重验登记」**（`regression_current` 31 路由 / 628 单测）；`test_prod14_batch.py` / `test_prod18_notifications.py` 路由数 pin 27→31（注明 PROD-16 依据，未放宽）。
- 提交：PROD-16 一笔提交并 push（harness/bootstrap；`git add` 覆盖 `.harness contracts docs scripts src tests web`，含新增 `scripts/`）。
- **唯一推荐下一动作**：**PROD-19 帮助引导、快捷键与 PWA**（最后一项 Must；ready，Dev-FE，依赖 PROD-08 已过）。完成并验证后即可 `gate G8 --human-approved-by "廖俊健"`（G8 必需 13 项：PROD-07~19）并补齐最终交接；之后才考虑 Could 的 PROD-20~25（规则尚未冻结）。
- 边界与遗留：**G8 尚未闭合**（PROD-19 未实现；PROD-20~25 未就绪），不提前声称 Phase 8 完成；导出一次内存生成（20000 行上限）、清理为显式触发无后台定时、按 UTC 日期段比较 `occurred_at`、附件 blob 不随清理回收、备份无调度/异地/加密、MySQL 分支未在真实 MySQL 容器演练；**模板管理界面缺口**仍待 Owner 决定（PROD-11 报告第 5 节）；未做真实平台联调、未向真实企业/用户发送消息；根目录两个 .miora 会话文件仍未纳入版本控制。

## 上一轮交接（2026-12-20：PROD-15 入站附件下载并入主产品落地并收口，49/57、G0–G7 全闭；G8=11/19）

- **写本文时状态**：`status` **49/57**；`validate` / `ci` 绿；**G0–G7 全闭**（`gate_state.json` 均 `passed=true`）；G8=11/19（PROD-07~15、PROD-17、PROD-18）。
- **owner 本轮裁决**：沿用既有批准线（廖俊健）与 commit+push 授权（「交接工作，继续完成p13剩下的任务」，审批策略 never ask）。
- **完成 PROD-15（ADR-0007 附件下载路由）**：① 新增 `src/runtime/attachments.py`——扩展名/MIME 白名单（与 `prototype/file_transfer` 同口径，8 MiB 上限）、`safe_file_name` 净化、SHA-256 **内容寻址** blob（`<blob_dir>/<sha256>`，`UM_ATTACHMENT_DIR`，默认 `.runtime/attachments`）、`attachments` 侧表（`message_id+attachment_index` 主键，双后端 DDL）、`download_attachment`（声明校验 → 平台下载 → 大小/哈希复核 → 回读复核 → 落库；幂等缓存）、`list_message_attachments`、`clear_all`；② 平台入站：`FeishuAdapter.normalize` 识别 file/image（`file_key`/`image_key` → `platform_file_id`）、`DingTalkAdapter.normalize` 识别 file/image（`downloadCode` → `platform_file_id`），`mapping.to_unified` 保留 `content.attachments[]`；两 Adapter 新增 `download_media`；`transports.py` 新增 `get_bytes` + 两平台 `media_download` 分支（飞书资源文件；钉钉 messageFiles/download→downloadUrl）；③ `app.py` 新增 `GET /api/v1/messages/{messageId}/attachments`、`POST/GET /api/v1/messages/{messageId}/attachments/{attachmentIndex}/download`（GET 未落地时自动下载校验并落盘，响应含 `Content-Disposition`/`X-Content-SHA256`/`nosniff`）；成功下载写 `attachment.download` 审计（`audit.py` ACTIONS 15 项）；`demo.reset` 清附件；④ `contracts/openapi.json` 增 2 路径 / 2 schema（**27 路径 / 51 schema**）与审计枚举；⑤ 前端 `client.js` 新增 `listAttachments`/`downloadAttachment`/`attachmentDownloadUrl` + 2 条契约路由；`ConversationReply.vue` 原消息区附件清单（文件名/MIME/大小/「待下载」/「下载」）；`styles.css` 新增 `.conv-attachments`/`.att-*`；⑥ `tests/test_prod15_inbound_files.py` **35 项**（1 MySQL 环境门跳过）；设计说明 `docs/design/inbound-attachments-design.md`。
- 回归：产品单测 **581** 项 OK（12 跳过=MySQL 环境门）；Harness 单测 **43** OK；前端 10 个纯逻辑文件 **128/128**；`npm run build` / `npm run lint` 0；真实进程冒烟（uvicorn + create_app + MockTransport + httpx）**11/11**：清单未下载→GET 返回字节+响应头→内容寻址 blob 落盘→清单 downloaded=true→POST 幂等→`attachment.download` 审计→白名单 422→未登录 401（`.runtime/p15-live-smoke.json`）；`check_web` 8/8、`check_cl01` 8/8、`check_prod_ai_provider` 8/8、`check_archive_view` 8/8、`check_submission` 8/8。
- 收口：级联 **31** 项（含 IM-02/QA-01 因 `mapping.py`、IM-03/04 因 adapter、CL-01 因 `demo.py` 等）两轮重验；途中 **QA-04 因 manifest 绑定的 `connectors/*_adapter.py` 哈希变化失败** → 刷新 `QA-04/submission-manifest.json` 两个 connector 哈希/字节 + `submission-check-report.md`「第七轮（PROD-15）」登记（manifest SHA-256 `a801cbcd…`）→ `verify QA-04`（廖俊健）→ `gate G4` → `verify IM-07` → G2/G3/G5/G6/G7 重闭（G4–G7 廖俊健）；**ENH-01 证据 3 键（styles/reply/client）LF 重绑 + 报告「PROD-15 重验登记」**（`regression_current` 27 路由 / 581 单测）；`test_prod14_batch.py` / `test_prod18_notifications.py` 路由数 pin 25→27（注明 PROD-15 依据，未放宽）。
- 提交：PROD-15 两笔提交并 push（harness/bootstrap）：`3edec03` 主提交（源码/证据/契约/前端/测试/文档），紧随一笔补交 `connectors/feishu_adapter.py` + `connectors/dingtalk_adapter.py`（首笔 `git add` 清单漏了 `connectors/`；级联重验即按包含 Adapter 改动的工作区实跑，补交后 HEAD 与验证时字节一致，`validate`/`ci`/`history` 均绿）。**教训：`git add` 显式目录清单必须覆盖任务实际改动的全部顶层目录（本轮新增 `connectors/`）。**
- **唯一推荐下一动作**：**PROD-16 导出、备份与数据保留**（G8 ready，Dev-Core；剩余 Must 之一，due 2027-01-14）；之后 **PROD-19 帮助引导/快捷键/PWA**；三项 Must 全过后再 `gate G8`（人工批准人 廖俊健）并登记最终交接。
- 边界与遗留：PROD-16/19 尚未实现、PROD-20~25 规则未冻结（G8 未闭，不提前声称 Phase 8 完成）；平台 `media_download` 真实 HTTP 分支未做真机联调（离线 MockTransport 验证）；MIME 白名单按声明+扩展名（不做魔数嗅探）、下载先入内存再按上限拒绝；附件元数据以 `(message_id, attachment_index)` 幂等，声明变化重下会覆盖；**模板管理界面缺口**仍未决（PROD-11 报告第 5 节）；未做真实平台联调、未向真实企业/用户发送消息；根目录两个 .miora 会话文件仍未纳入版本控制。

## 上一轮交接（2026-12-20：PROD-13 待办增强落地并收口，48/57、G0–G7 全闭；G8=10/19）

- **写本文时状态**：`status` **48/57**；`validate` / `ci` 绿；**G0–G7 全闭**（`gate_state.json` 逐条 `passed=true`）；G8=10/19（PROD-07~14、PROD-17、PROD-18）。
- **交接说明**：PROD-13 的实现、证据重绑与五阶段级联已由上一会话（2026-12-20 01:0x–01:2x）完成，但**未 commit、未更新 progress、未 push**；本会话接手后复核（`validate`/`ci` 0、`gate_state` 全真、PROD-13 的 `verification`/DoD 未改、`passes` 仅 PROD-13 false→true、`tests.test_prod13_todos` 36 项通过、全量 546 项 OK），补写本交接并提交、push。
- **完成 PROD-13（待办增强：截止 / 提醒 / 备注 / 指派）**：① 新增 `src/runtime/todo_ext.py`——`todo_extensions` 侧表（SQLite/MySQL 双方言；`message_id` PK + `due_at`/`assignee`/`note`/`updated_at`/`updated_by`）、`parse_due_at`（必须带时区→UTC）、`clean_patch`（只接受 due_at/assignee/note；64/500 上限）、`is_overdue`（仅 pending 且 `due_at<=now`）、`TodoExtStore`（get/for_ids/apply/overdue_ids/decorate/clear_all）；② `repo.todos(overdue=True)` 用 `overdue_ids` 在聚合 `limit` **之前**做行级过滤（`feedback.aggregate_todos(..., keep=)`），再 `decorate` 四字段；`summary` 口径不变；③ `app.py` 新增 `PATCH /api/v1/todos/{messageId}`（require → clean_patch → assignee 须为**已启用账号用户名** → 须是待办 → upsert 侧表 → `todo.update` 审计；不改 status/version），`GET /api/v1/todos` 增 `overdue` 参数；④ `stats.py` 为超期待办另出 `todo_due` 建议（与 `pending_process` 并存）；`audit.py` 增 `ACTION_TODO_UPDATE`；`demo.reset()` 清侧表；⑤ `contracts/openapi.json`：`TodoItem` + `due_at`/`assignee`/`note`/`overdue`，新增 `TodoPatchRequest`/`TodoExtension`，`SuggestionItem.kind` + `todo_due`，`AuditLogEntry.action` + `todo.update`（**25 路由 / 49 schema**）；⑥ 前端：`client.updateTodo()` 且非 401 失败透出服务端 `message`；`TodoCenter.vue` 四档筛选（全部/待处理/已处理/**超期**）+ 元信息 + 内部备注块 + 「设置」内联表单（`datetime-local`/负责人/备注+不外发提示）；`App.vue` refresh 并行取 `listTodos("?overdue=true")` 做超期档真值与计数、`syncOverdue` 只对本次新增 `source="todo"` 条目触发桌面提醒；`desktop.js` 第四类 `todo_due`（默认开）+ 本地适配事件 `todo.due`；`center.js` 同产回执超期与待办超期条目并返回本次新增；`styles.css` 新样式；⑦ `tests/test_prod13_todos.py` 36 项（1 MySQL 环境门跳过）；报告 `docs/testing/prod13-todos-report.md`。
- 回归：产品单测 **546** 项 OK（11 跳过=MySQL/环境门）；Harness 单测 **43** OK；前端 10 个纯逻辑测试文件 **128/128**；`npm run build`（38 modules）与 `npm run lint` 均 0；隔离演示库 `.runtime/p13-demo.sqlite3` + 无头 Chrome/CDP 真实鼠标键盘实机 **27/27**、10 张截图（`p13-browser-check.json`，临时产物不入库）、0 意外控制台报错；`check_web` 8/8、`check_cl01` 8/8、`check_prod_desktop_notify` 8/8、`check_enh_ui` 8/8。
- 收口：级联 16 个绑定面任务（fail → gates1 → round2 30 项 → gates2）；PROD-03 / ENH-01 证据 LF 重绑 + 报告分别登记「PROD-13 重验登记」（ENH-01 12 键，`regression_current` 25 路由 / 546 单测；冻结基线 17/273 保留）；`@G4` 先于 IM-07、ENH-01 排最后；G2–G7 全部重闭（G4–G7 廖俊健）。**实测发现并修复 2 个真实缺口**：超期筛选改为服务端 `overdue=true` 全量档（原页内过滤漏项）；`client.js` 非 401 失败透出服务端原因（原一律「请求失败 422」）。
- 提交：PROD-13 一笔提交并 push（harness/bootstrap）。
- **唯一推荐下一动作**：**PROD-15 入站文件下载并入主产品**（G8 ready，Dev-Connector，剩余 Must 中 due 最早 2027-01-16；另 PROD-16 / PROD-19 同为 Must 待做）。
- 边界与遗留：PROD-15/16/19 尚未实现、PROD-20~25 规则未冻结（G8 未闭，不提前声称 Phase 8 完成）；**模板管理界面缺口**仍未决（PROD-11 报告第 5 节，需 Owner 决定扩范围或另开任务）；待办三档仍是页内口径（仅超期档全量服务端）；到期检测为读时判定（无后台定时推送）；真实 MySQL 方言对照用例需 `UM_TEST_MYSQL_URL`（本轮未设）；内部备注只存侧表、不进 outbox/消息详情/审计正文；未做真实平台联调、未向真实企业/用户发送消息；根目录两个 .miora 会话文件仍未纳入版本控制。

## 上一轮交接（2026-12-19：PROD-18 站内通知中心与未读计数落地并收口，47/57、G0–G7 全闭；G8=9/19）

- **写本文时状态**：`status` **47/57**；`validate` 绿；**G0–G7 全闭**（已逐条核对 `gate_state.json` 的 `passed=true`，不只看 status）；G8=9/19（PROD-07~12、PROD-14、PROD-17、PROD-18）。
- **owner 本轮裁决**：人工批准沿用廖俊健；**本轮只提交、未 push**——ADR-0007 要求 push 另行明确批准，此前轮次的 push 授权不延伸到本轮。
- **完成 PROD-18（站内通知中心与未读计数，Dev-FE，依赖 PROD-07；契约零增量，仍 24 路径 / 47 schema）**：① 新增 `web/src/notify/center.js`——四类提醒（新消息 / 失败 / 超期 / 回执）纯逻辑，**直接 `import { EVENT_TO_REMINDER } from "./desktop.js"` 与桌面通知共用同一张映射表**；去重键 WS 用 `kind:message_id:cursor`、超期用 `receipt_overdue:message_id`，同键幂等保序、条目上限 100；已读键集合落 `localStorage["umm.notify.read"]`（上限 400，脏数据/存储不可用降级空集不抛错）；② 新增 `web/src/components/NotificationCenter.vue`——分类 Tab（各带计数）+ 列表 + 空态 + 「全部已读」（未读 0 时置灰）；③ `App.vue` 顶栏铃铛接线：**唯一一处 `createStream(`**，`handleNotifyEvent` 内同时调 `notifyFromEvent`（桌面）与 `notifyCenter.onEvent`（站内）；`openNotification` 先 `markRead` 再 `selectMessage`（reducer 的 `select` 自带切 reply 视图）；打开铃铛与 `refresh()` 都 `syncOverdue()`；`onLogout` 走 `reset()` 清条目与已读，避免跨账号串读；④ `styles.css` 新增 `.pop-notify`/`.nc-*`（全部复用既有令牌，≤620px 收窄）；⑤ 新增 `web/src/notify/center.test.js` 15 项、`tests/test_prod18_notifications.py` 21 项；报告 `docs/testing/prod18-notifications-report.md`。
- **「超期」口径（关键设计约束）**：消息 schema **没有回执截止字段**，PROD-13（待办 `due_at`）尚未实现，因此**不自造截止时间**——超期只认服务端 `src/runtime/stats.py` 既有的 `suggestions.kind == "receipt_follow_up"`（`replied` + `receipt_timeout`），复用既有只读 `GET /api/v1/stats`，不新增路由。四项 Python 用例用真实 store + `FeedbackTracker.compensate_timeout` 产出真实 `receipt_timeout` 记录，再由 HTTP `/stats` 复核，守住「未超时不产生超期」「回执确认后超期消失」「其他建议类别不混入」「读 stats 不改 status/version、不写 message.* 审计」。
- **F-11 落地口径**：站内通道**完全不看桌面开关与权限**——`center.js` 不引用 `permissionOf`/`new Notification(`/`Notification.permission`/`requestPermission`/`notifyPrefs`/`loadPrefs`（有专门断言）。实机第 3、8 项证明桌面三类全关且 `Notification.permission=default` 时站内未读仍 +1。
- **事件驱动边界（本轮澄清，非缺陷）**：通知条目只由本次会话的 WS 事件 + 服务端超期建议构成；**首屏未读 = 超期建议数，历史消息不追认为新消息**。原因是 `stream.js` 的补拉帧不含 `cursor`，`dedupeByCursor` 全部过滤，补拉实际不产生事件（`docs/design/websocket-events.md` 亦规定消息类事件统一为 `data.message`）。据此改正验证脚本预期，**未为此改动受 ENH-01 哈希绑定的 `stream.js`**。条目随会话存活、**已读跨会话持久化**，故刷新后同一条不重复提醒；历史消息仍可在消息流/异常与恢复/状态回流视图查到。回执类**仅** `status ∈ {replied, confirmed}` 才刷通知，避免每次状态流转都产生噪音。
- 回归：产品单测 **510** 项 OK（10 跳过=MySQL 环境门）；Harness 单测 **43** OK；`node --test` 通知逻辑 **15/15**、前端 10 文件合计 **125/125**；`npm run build`（38 modules）与 `npm run lint` 均 0；`check_web` 8/8、`check_enh_ui` 8/8、`check_prod_desktop_notify` 8/8（桌面通知语义无回归）；隔离演示库 `.runtime/p18-demo.sqlite3`（9 条播种，2 条回执超时）+ 无头 Chrome/CDP 真实鼠标键盘实机 **18/18**、10 张截图（临时产物已清理不入库）、0 意外控制台报错；服务端真值由带登录 Cookie 的独立 Node fetch 复核，网络记录确认非 GET 的 `/api/v1/` 只有 `auth/login`、`auth/logout`、`messages/batch`（均为既有已批准端点，前端零新增写路径）。失败分支由临时验证服务对含「【失败演示】」的回复返回错误码触发，是真实 `send_failed` 流转，不是前端伪造。
- 收口：级联实算 SEED `{ENH-01, IM-05, PROD-18}` → 失效闭包 **15** 项（含 `ready=false` 的 PROD-23，排除），13 项已通过任务重验。顺序：13 项按依赖序诚实失败归档 → G3–G6 失败归档 → `validate` 转绿 → 自底向上重验 IM-05 → IM-06 → CL-01 → DP-01 → QA-03 → DP-02（廖俊健）→ QA-04（廖俊健）→ **gate G4** → IM-07 → CL-02（廖俊健）→ DP-03 → CL-03 → CL-04（廖俊健）→ **ENH-01 最后** → 重闭 G3/G4/G5/G6。**顺序教训沿用：IM-07 检查器要求 G4 `passed=true`，必须排在 gate G4 之后；ENH-01 的 cascade 11 项须全 true，故排最后。** ENH-01 证据 12 键 LF 重绑（本轮实变 styles/app 两键）+ 8 条登记命令重跑退出 0 + 报告「PROD-18 重验登记」（证据 SHA `76bb7140…`）；`regression` 保留冻结的 17 路由 / 273 单测基线，本轮真实数字另记 `regression_current`（24 路由 / 510 单测 / 退出 0）。
- **本轮新教训：`verification.files` 未绑定 ≠ 语义无关，要按检查器实际断言判断。** PROD-03 桌面通知的 `verification.files` 只绑 design/module/test，**不绑 `wiring`（App.vue）**，其验证器仅要求 `App.vue` 仍含 `notifyFromEvent` 与 `createStream`；本轮二者均保留，故 PROD-03 不在闭包内、无需重绑证据，但仍补跑 `check_prod_desktop_notify.py` 8/8 确认无回归。改 `App.vue` 时先读各检查器断言再决定闭包，别只按文件路径推断。
- **唯一推荐下一动作**：**PROD-13 待办增强（截止 / 提醒 / 备注 / 指派）**（G8 ready，Dev-Core，due 2027-01-12 为剩余任务中最早）。它同时是 **PROD-20 / PROD-23 的共同前置**，解锁下游收益最大；落地后可把本轮「超期只认服务端 `receipt_follow_up`」升级为真实 `due_at` 口径。若 owner 更想延续 web 绑定面复用本轮级联路径，替代选择是 PROD-19 帮助引导/快捷键/PWA，但一次只选一个。
- 边界与遗留：**push 仍待 owner 明确批准**；**模板管理界面缺口**仍未决（`reply-templates-design.md` 划归设置中心，PROD-11 冻结 DoD 只列五 Tab，已登记在 PROD-11 报告第 5 节，需 Owner 决定扩范围或另开任务）；通知条目不做跨会话持久化（已读持久化）；未做真实平台联调、未做真实桌面通知弹窗验证（无头环境权限 default，本轮只验「未授权时站内仍可用」的降级方向）、未向真实企业/用户发送消息；真实库 `.runtime/unified.sqlite3` 未触碰；outbox 积压与失败计数的在线清理归 PROD-16；根目录两个 .miora 会话文件仍未纳入版本控制。

## 上一轮交接（2026-12-19：PROD-14 批量操作与多选落地并收口，46/57、G0–G7 全闭；G8=8/19）

- **写本文时状态**：`status` **46/57**；`validate` 绿；**G0–G7 全闭**（`gate_state.json` 均 `passed=true`）；G8=8/19（PROD-07~12、PROD-14、PROD-17）。
- **owner 本轮裁决**：人工批准沿用廖俊健；「批量忽略」口径明确选择**服务端忽略标记**（不改 status/version）；**本轮只提交、未 push**——ADR-0007 要求 push 另行明确批准，此前轮次的 push 授权不延伸到本轮。
- **完成 PROD-14（批量操作与多选，Dev-FE，依赖 PROD-08）**：① 新增 `src/runtime/batch.py`——`message_ignores(message_id PK, actor, ignored_at)` 追加式标记表（双后端 DDL、共享 repo 锁）+ `clean_request`（动作白名单 / 正整数 id / 去重保序 / ≤100 条 / note 字符串）+ `run_batch` 按条执行并捕获 `(KeyError, ValueError, RuntimeError)` 隔离单条失败；② `app.py` 新增 **ADR-0007 已批准的 `POST /api/v1/messages/batch`**（本轮唯一新增路由）：`require` 鉴权 → 422 校验 → 逐条执行 → 写动作逐条审计 `message.batch` → 真实变更才广播（process 走 `message.status_changed`，retry 走 `message.reply_accepted` 并交既有 outbox 异步发送）；③ `audit.py` 新增 `message.batch`（ACTIONS 13 项）；④ `demo.py` 的 `reset()` 一并 `clear_all()` 忽略标记（演示库 id 会复用，旧标记不能挂到新消息上，有专门单测）；⑤ 契约登记 batch 路径 + `BatchRequest`/`BatchItemResult`/`BatchResult` 三 schema（24 路径 / 47 schema），`UnifiedMessage`/`MessagePage` 与状态枚举未动；⑥ 前端 `client.batchMessages`、新增 `web/src/batch/select.js` 纯逻辑（多选/全选/分片/可变更判定/结果汇总/忽略分区）+ 13 项 node 单测、`MessageWorkbench.vue` 每行多选框 + **吸顶 `.batch-dock`** + 逐条结果回显 + 「已忽略」chip 与「取消忽略」逆动作、`styles.css` 新增 `.batch-*`/`.msg-check`/`.tag.mark-ignored`（复用既有令牌）；⑦ `tests/test_prod14_batch.py` 25 项；报告 `docs/testing/prod14-batch-report.md`。
- **「批量忽略」口径（关键设计约束）**：冻结状态机里的 `ignored` 只由 `received` 到达、语义是「重复或非法事件被忽略」（去重结果），**不承载用户动作**。故用户主动忽略只写标记表，`status`/`version`/`status_history` 一律不变；活跃列表默认隐藏已忽略、「已忽略」chip 可找回、已忽略视图只给「取消忽略」；process/retry 真正推进时顺带清除标记。**读侧不新增路由**：忽略集合走同一批量端点的只读 `status` 动作（不写审计、不广播）。
- 回归：产品单测 **489** 项 OK（10 跳过=MySQL 环境门）；Harness 单测 **43** OK；`node --test` 批量逻辑 **13/13**、前端 9 文件合计 **110/110**；`npm run build`（36 modules）与 `npm run lint` 均 0；`check_web` 8/8、`check_enh_ui` 8/8、`check_prod_archive_view` 8/8、`check_prod_ai_provider` 8/8；隔离演示库 `.runtime/p14-demo.sqlite3`（8 条播种，活跃 7 条）+ 无头 Chrome/CDP 真实鼠标键盘实机 **16/16**、13 张截图（临时产物已清理不入库）、0 意外控制台报错；服务端真值由独立 Node fetch 复核，网络记录确认非 GET 的 `/api/v1/` 只有 `/auth/login` 与 `/messages/batch`。
- **本轮实机发现并修复两处真实缺陷**（修后重跑 16/16）：① 勾选列表靠下的消息后批量条与逐条结果滚出可视区 → 改吸顶 `.batch-dock`（`top:-12px` 对齐 `.pane-stream` 内边距），补第 15/16 两项结构断言；② 已忽略且已终态的消息没有回到活跃列表的路径（process/retry 角标 0 被禁用）→ 新增同端点 `unignore` 动作与「已忽略视图只给逆动作」规则，补第 11 项检查。
- 收口：级联实算失效闭包 **39** 项。顺序：先重验无 `validate` 依赖的漂移任务（DS-05 / PROD-07 / PROD-08 / PROD-10 / PROD-12）→ 含 `validate` 的漂移任务诚实失败归档（IM-03 / IM-04 / PROD-05 / PROD-06 / QA-02 / IM-05 / IM-06 / CL-01 / ENH-01）→ G2–G7 失败归档 → `validate` 转绿 → 自底向上重验 → **gate G4** → IM-07 → CL-02 / DP-03 / CL-03 / CL-04 → **ENH-01 最后** → 重闭 G2 / G3 / G5 / G6 / G7。**本轮新教训：PROD-05 的检查器也绑定交付物哈希（component=MessageWorkbench.vue），必须和 ENH-01 一样先重绑证据 JSON + 重跑登记命令 + 报告登记新证据 SHA，否则 round2 会在该任务失败。** PROD-05 无下游依赖，故只需补跑它本身与 G7。ENH-01 证据 12 键 LF 重绑（本轮实变 styles/workbench/client 三键）+ 10 条命令重跑退出 0 + 报告「PROD-14 重验登记」（证据 SHA `f5614d28…`）；PROD-05 证据 4 键重绑 + 8 条命令重跑退出 0 + 报告登记（证据 SHA `5b178477…`）。ENH-01 的 `regression` 保留冻结的 17 路由 / 273 单测基线，本轮真实数字另记 `regression_current`（24 路由 / 489 单测 / 退出 0），两者不混淆。
- **唯一推荐下一动作**：**PROD-18 站内通知中心与未读计数**（G8 ready，Dev-FE，due 2027-01-10 为剩余任务中最早；与本轮同属 web 绑定面，可复用本轮级联路径与实机验收脚本骨架）。若 owner 更看重解锁下游，PROD-13 待办增强是 PROD-20 / PROD-23 的共同前置，可作为替代选择，但一次只选一个。
- 边界与遗留：**push 仍待 owner 明确批准**；**模板管理界面缺口**仍未决（`reply-templates-design.md` 划归设置中心，PROD-11 冻结 DoD 只列五 Tab，已登记在 PROD-11 报告第 5 节，需 Owner 决定扩范围或另开任务）；批量上限 100 条、超限服务端 422 拒绝，前端按 100 分片；批量重试只做「受理 + 交既有 outbox 异步发送」，不在前端伪造发送成功；outbox 积压与失败计数的在线清理归 PROD-16；未做真实平台联调、未向真实企业/用户发送消息；根目录两个 .miora 会话文件仍未纳入版本控制。

## 上一轮交接（2026-12-19：PROD-17 深度健康检查与运维面板落地并收口，45/57、G0–G7 全闭；G8=7/19）

- **写本文时状态**：`status` **45/57**；`validate` / `ci` 绿；**G0–G7 全闭**（`gate_state.json` 均 `passed=true`）；G8=7/19（PROD-07~12、PROD-17）。
- **owner 本轮裁决**：人工批准沿用廖俊健（本会话明确选择「沿用廖俊健」）；**本轮只提交、未 push**——ADR-0007 要求 push 另行明确批准，此前轮次的 push 授权不延伸到本轮。
- **完成 PROD-17（F-10 运维面板，纯前端只读，后端零改动）**：① 新增 `web/src/ops/health.js`——`CHECK_LABELS` 固定八项探测（数据库探测 / 存储后端 / 已装配平台 / WebSocket 连接 / Worker 心跳 / 待发送队列 / 发送失败 / 已转人工）、`heartbeatLabel` 三态（ok 正常 / stale 心跳过期 / absent 未部署 Worker，缺失为「未知」）、`opsStatus` 直读服务端 `health.status`、`backlog`/`wsClients`/`failureCount` 计数（NaN/负数/非数字按 0）、`recentFailures(stats, limit=8)` 只取 `retry`/`manual`/`receipt_follow_up` 三类并按 `message_id` 倒序截断、不改入参；② 新增 `web/src/components/OpsPanel.vue`——数据仅 `props.client.health()` + `props.client.stats()`（`Promise.all`），KPI 四项 + 健康探测表（复用 `.set-table`）+ 最近失败与跟进列表；无 form/submit/input/select，唯一按钮「刷新」；明确声明重试与处理仍在值班台/异常中心，避免绕过状态机；③ `App.vue` 新增「运维 · 运维面板」导航与渲染分支（分组切片 值班 0–3 / 运维 3–6 / 配置 6+）；④ `styles.css` 新增 `.ops-grid`/`.ops-verdict`/`.ops-failures`（复用既有令牌，<1240px 单列）；⑤ 新增 `web/src/ops/health.test.js` 15 项、`tests/test_prod17_ops.py` 10 项；报告 `docs/testing/prod17-ops-report.md`。
- 回归：产品单测 **464** 项 OK（10 跳过=MySQL 环境门）；Harness 单测 **43** OK；`node --test` 运维逻辑 **15/15**、前端 8 文件合计 **97/97**；`npm run build`（35 modules）与 `npm run lint` 均 0；`check_web` 8/8、`check_enh_ui` 8/8；隔离演示库（10 条播种：2 stored / 4 send_failed / 1 dead / 2 replying / 1 replied）+ 无头 Chrome/CDP 真实鼠标键盘实机 **13/13**、8 张截图（临时产物已清理不入库）、0 意外控制台报错。心跳三态用隔离心跳文件 `UM_WORKER_HEARTBEAT_FILE` 实测 absent→ok→stale 全分支。
- **本轮实机发现并修复两处视觉问题**（修后重跑 13/13）：卡片标题与导航同名重复 → 卡片改为「深度健康检查」、可见文案保留「只读运维视图」；更新时间原样输出 ISO → 改 `formatTime` 显示、`fullTime` 收进 title。两条断言已写入 `tests/test_prod17_ops.py` 防回归。
- 收口：ENH-01 证据 12 键 LF 重绑（本轮实变 styles/app 两键）+ 10 条登记命令全部重跑退出 0 + 报告「PROD-17 重验登记」（证据 SHA `3b96a3b2…`）；级联实算失效 **12** 项后按序重验：PROD-17 先过 → IM-05/ENH-01 首轮失败归档（validate 哈希漂移，属预期）→ G3–G6 失败归档 → validate 转绿 → IM-05 → IM-06 → QA-03 → QA-04（廖俊健）→ **gate G4** → IM-07 → gate G3 → DP-01 → DP-02（廖俊健）→ DP-03 → gate G5 → CL-01 → CL-02（廖俊健）→ CL-03 → CL-04（廖俊健）→ gate G6 → ENH-01。**顺序教训沿用：IM-07 的检查器要求 G4 `passed=true`，必须排在 gate G4 之后；ENH-01 的 cascade 11 项须全 true，故排在最后。** G7 所需 PROD-01~06 本轮字节未变，保持通过无需重闭。
- **唯一推荐下一动作**：**PROD-14 批量操作与多选**（G8 ready，Dev-FE，due 2027-01-06 为剩余任务中最早；与本轮同属 web 绑定面，可复用本轮级联路径）。若 Owner 更看重编号顺序，则取 PROD-13 待办增强（Dev-Core）。
- 边界与遗留：**模板管理界面缺口**仍未决（`reply-templates-design.md` 划归设置中心，PROD-11 冻结 DoD 只列五 Tab，已登记在 PROD-11 报告第 5 节，需 Owner 决定扩范围或另开任务）；outbox 积压与失败计数的在线清理归 PROD-16；未改后端、未新增依赖与契约路由、未新增写路径；未做真实平台联调、未向真实企业/用户发送消息；根目录两个 .miora 会话文件仍未纳入版本控制。

## 上一轮交接（2026-12-19：PROD-11 统一设置中心落地并收口，44/57、G0–G7 全闭；G8=6/19）

- **写本文时状态**：`status` **44/57**；`validate` 绿；**G0–G7 全闭**（`gate_state.json` 均 `passed=true`）；G8=6/19（PROD-07~12）。
- **owner 本轮裁决**：人工批准沿用廖俊健（本会话明确选择「沿用廖俊健」）；**本轮只提交、未 push**——ADR-0007 要求 push 另行明确批准，PROD-08 轮的 push 授权不延伸到本轮。
- **完成 PROD-11（F-04 统一设置中心，只读聚合为主、复用既有路由）**：① 新增 `web/src/settings/center.js`——`SETTINGS_TABS` 五 Tab、`platformRows(health)` 由 `health.checks.adapters` 推导「已配置/未配置」（目录外 Adapter 也如实列出）、`ACCOUNT_FIELDS`/`SESSION_FIELDS` 白名单（口令明文与摘要永不进视图模型）、`isReadOnly(role)` 仅 admin 可写、`notifyRows`/`retentionFacts`、`validateNewAccount`/`accountPatch` 按契约长度与枚举校验；② 新增 `web/src/components/SettingsCenter.vue`——平台接入 / AI 供应商 / 通知偏好 / 会话与数据 / 账号五 Tab；admin 的 AI Tab 复用 `AiProviderPanel`，agent 降级为只读表格；账号 Tab 仅 admin 渲染列表与新建/编辑表单，agent 不请求仅 admin 的 `/api/v1/users`；数据保留只读展示 health 事实并声明「尚未开放在线修改」（归 PROD-16）；③ `client.js` 复用 PROD-09 既有三条 users 契约路由新增 `listUsers/createUser/updateUser`，`expand()` 支持 `{user_id}`；④ `App.vue` 新增「配置 · 设置中心」导航与渲染分支、`session` 由 `client.me()` 注入壳层、顶栏用户芯片改用真实显示名；⑤ `styles.css` 新增 `.set-tabs/.set-table/.set-form/.set-grid`（全部复用既有令牌）；⑥ 新增 `web/src/settings/center.test.js` 18 项、`tests/test_prod11_settings.py` 11 项；报告 `docs/testing/prod11-settings-report.md`。
- 回归：产品单测 **454** 项 OK（10 跳过=MySQL 环境门）；Harness 单测 **43** OK；`node --test` 设置中心 **18/18**、ENH-01 五文件 **56/56**；`npm run build`（33 modules）与 `npm run lint` 均 0；`check_web` 8/8、`check_enh_ui` 8/8；隔离演示库 + 无头 Chrome/CDP 真实鼠标键盘实机 **12/12**、8 张截图（`.runtime/p11-ui-verify.json`、`.runtime/p11-shots/`，临时产物不入库）、0 意外控制台报错（含值班员只读与口令不回显两项负向验证）。
- 收口：ENH-01 证据 12 键 LF 重绑 + 报告「PROD-11 重验登记」（证据 SHA `c0b8bacb…`）；级联实算失效 **12** 项后按序重验：PROD-08/PROD-12 先过 → PROD-06/IM-05 首轮失败归档（validate 哈希漂移，属预期）→ G3–G7 失败归档 → validate 转绿 → IM-05 → IM-06 → QA-03/ENH-01/DP-01/CL-01/PROD-06 → QA-04/DP-02（廖俊健）→ DP-03/CL-02（廖俊健）/CL-03 → CL-04（廖俊健）→ **gate G3–G7 重闭** → IM-07 → PROD-11。**顺序教训沿用：IM-07 的检查器要求 G4 `passed=true`，必须排在 gate G4 之后。**
- **唯一推荐下一动作**：**PROD-17 深度健康检查与运维面板**（G8 ready，Dev-FE，due 2027-01-04 为剩余任务中最早；与本轮设置中心的只读 health 聚合同源，可顺势扩为运维面板）。若 Owner 更看重编号顺序，则取 PROD-13 待办增强（Dev-Core）。
- 边界与遗留：**模板管理界面缺口**——`reply-templates-design.md` 把模板管理界面划归设置中心，但 PROD-11 冻结 DoD 只列五个 Tab，本轮未实现模板管理 Tab，需 Owner 决定扩范围或另开任务（已登记在 PROD-11 报告第 5 节）；数据保留在线配置归 PROD-16；未改后端、未新增依赖与契约路由；未做真实平台联调、未向真实企业/用户发送消息；根目录两个 .miora 会话文件仍未纳入版本控制。

## 上一轮交接（2026-12-19：PROD-12 自定义回复模板库落地并收口，43/57、G0–G7 全闭；G8=5/19）

- **写本文时状态**：`status` **43/57**；`validate` / `ci` 绿；**G0–G7 全闭**（G0–G7 均 `passed=true`）；G8=5/19（PROD-07~10、PROD-12）。
- **owner 本轮裁决**：沿用既有批准线（廖俊健）与 commit+push 授权（「继续接手 Qoder 未完成的任务」，审批策略 never ask）。
- **完成 PROD-12（ADR-0007 回复模板 CRUD）**：① 新增 `src/runtime/templates.py`——`reply_templates` 双后端 DDL（position,id 索引），空表种入原 3 条前端硬编码模板（前两条带 `{sender}` / `{message_id}`），create（position 省略=追加）/update（title/body/position/active；停用=软删，无硬删）/reorder（ids 须为全部模板 id 排列，写 position=0..n-1），`render_template` 单次扫描替换（`{sender}`、`{message_id}`，兼容 `{messageId}`，未知原样）；② `app.py` 路由：`GET /api/v1/reply-templates`（登录用户可读）、`POST /api/v1/reply-templates`、`PATCH /api/v1/reply-templates/{templateId}`、`PUT /api/v1/reply-templates/order`（写仅 admin，agent 403）；写操作入审计（新增 `template.create/update/reorder` 三动作并同步 AuditLogEntry 枚举，PROD-10 重验通过）；③ `contracts/openapi.json` 登记 Templates tag + 5 schema + 3 路径；④ `client.js` 新增 `listTemplates/createTemplate/updateTemplate/reorderTemplates` 与三条契约路由，`expand()` 支持 `{templateId}`；⑤ `ConversationReply.vue` 删除硬编码 `TEMPLATES`/`TEMPLATE_LABELS` → `onMounted` 拉 `listTemplates()`、`activeTemplates()` 过滤/排序、`<select>` 下拉 + `renderTemplate` 占位符填充；`styles.css` 新增 `.tpl-select`；新增 `web/src/reply/templates.js` + `templates.test.js`（8 项 node:test）；⑥ `tests/test_prod12_templates.py` 28 项（1 MySQL 环境门跳过）；设计说明 `docs/design/reply-templates-design.md`。
- 回归：产品单测 **443** 项 OK（10 跳过=MySQL 环境门）；Harness 单测 **43** OK；前端 `node --test` 6 文件 **64/64**；`npm run build` 通过；真实进程冒烟（`demo_serve` + uvicorn + httpx，隔离演示库）**11/11**：3 条种子、agent 读 200/写 403、新增 201、停用软删、批量排序与非法 422、模板变更入审计（`.runtime/p12-live-smoke.json`）；ENH-01 证据 3 键（styles/reply/client）LF 重绑 + 报告「PROD-12 重验登记」（`check_enh_ui` 8/8）。
- 收口：级联闭包 **23** 项（含 PROD-09/PROD-10）：DS-05 → IM-03/04 → PROD-06 → PROD-07 → DS-06 → PROD-08 → PROD-09 → QA-02 → IM-05 → PROD-10 → IM-06 → QA-03 → QA-04 → **gate G4** → IM-07 → CL-01 → DP-01 → ENH-01 → DP-02 → CL-02 → DP-03 → CL-03 → CL-04；round2 一次通过；G2/G3 与 G5–G7（廖俊健）重闭。
- 提交：PROD-12 一笔提交并 push（harness/bootstrap）。
- **唯一推荐下一动作**：**PROD-11 统一设置中心**（第 1 波 F-04，ready；账号/模板管理界面与设置 Tab 可一并落位，依赖 PROD-09 已过）。
- 边界：模板管理界面归 PROD-11；无硬删；未改消息/状态机/WS 契约；未做真机浏览器联调（沿用 headless 边界声明）；会话仍进程内存。

## 上一轮交接（2026-12-19：PROD-10 操作审计日志落地并收口，42/57、G0–G7 全闭；G8=4/19）

- **写本文时状态**：`status` **42/57**；`validate` / `ci` 绿；**G0–G7 全闭**（G0–G7 均 `passed=true`）；G8=4/19（PROD-07~10）。
- **owner 本轮裁决**：沿用既有批准线（廖俊健）与 commit+push 授权（「继续接手 Qoder 未完成的任务」，审批策略 never ask）。
- **完成 PROD-10（ADR-0007 审计查询路由）**：① 新增 `src/runtime/audit.py`——追加式 `audit_log` 双后端 DDL（action/occurred_at 索引）、`record` 仅 INSERT、`list_entries` 仅 SELECT（无改删接口）；只记五要素 `occurred_at / actor / action / object_id / result`，**不记消息正文、回复文本、口令/摘要、Cookie 或平台用户标识**；② `app.py` 接线 9 类动作：`auth.login`(ok/failed)、`auth.logout`、`message.process`(ok/conflict)、`message.reply`(accepted/conflict/duplicate)、`message.retry`(accepted/conflict)、`message.confirm`(confirmed/duplicate/conflict/rejected)、`ai.active`、`user.create`、`user.update`；③ 新增 `GET /api/v1/audit`（仅 admin：agent 403 / 匿名 401）——`action` 精确过滤（未登记 422）、`date_from`/`date_to` 闭区间、`limit`(1–200)/`offset`，返回 `{items,total}` 最新在前；④ `contracts/openapi.json` 登记 Audit tag、`AuditLogEntry`/`AuditLogPage`、403/422；⑤ 新增 `tests/test_prod10_audit.py` 22 项（1 项 MySQL 环境门跳过）；设计说明 `docs/design/audit-log-design.md`。
- 回归：产品单测 **415** 项 OK（9 跳过=MySQL 环境门）；Harness 单测 **43** OK；`ci` 通过；真实进程冒烟（`demo_serve` + uvicorn + httpx，隔离演示库，无真实凭据）**11/11**：登录/新增用户入审计、agent 查询 403、未知动作与非法日期 422、日期过滤、响应不含口令/正文（`.runtime/p10-live-smoke.json`）。
- 收口：级联重验 DS-05 → IM-03/04 → PROD-06 → PROD-07 → DS-06 → PROD-08 → QA-02 → IM-05 → IM-06 → QA-03 → QA-04 → **先 `gate G4`** → IM-07 → CL-01 → DP-01 → ENH-01 → DP-02 → CL-02 → DP-03 → CL-03 → CL-04；round2 **一次通过**（把 G4 重闭排在 QA-04 之后、IM-07 之前，避开上轮 IM-07 顺序坑）；G2/G3 与 G5–G7（廖俊健）重闭；G4 已在 round2 重闭。
- 提交：PROD-10 一笔提交并 push（harness/bootstrap）。
- **唯一推荐下一动作**：**PROD-12 自定义回复模板库**（第 1 波 F-05，ready；依赖 PROD-07 已过；后端 `src/runtime/templates.py` + 回复框下拉接线，触碰 web 绑定文件须实算级联闭包）。
- 边界：未改消息/WS 契约；审计追加式仅应用层（未加 DB 触发器，不冒充防篡改）；不改只读查询行为；会话仍进程内存。

## 上一轮交接（2026-12-19：PROD-09 多用户与角色落地并收口，41/57、G0–G7 全闭；G8=3/19）

- **写本文时状态**：`status` **41/57**；`validate` / `ci` 绿；**G0–G7 全闭**（G0–G7 均 `passed=true`）；G8=3/19（PROD-07、PROD-08、PROD-09）。
- **owner 本轮裁决**：沿用既有批准线（廖俊健）与 commit+push 授权（「继续接手 Qoder 未完成的任务」，审批策略 never ask）。
- **完成 PROD-09（ADR-0007 契约增量）**：① 新增 `src/runtime/users.py`——users 表双后端 DDL、SHA-256 口令摘要（不回显明文/摘要）、admin/agent 角色、新增/停用启用/改密/改角色/改显示名、last-admin 保护（不能停用或降级最后一个 active admin）、引导账号幂等落库；② `auth.py` 会话写入 `user_id` + `role`，新增 `drop_user`（停用/改密/改角色后撤销该用户既有会话）；③ `app.py` 新增 `GET/POST /api/v1/users`、`PATCH /api/v1/users/{user_id}`（仅 admin），`require_admin` 越权返回 **403 `forbidden`**，`PUT /api/v1/ai/active` 改为 admin-only；登录兼容 `UM_ADMIN_*`（users 表无同名行时首次校验落 admin 行，落库后改密/停用不再吃环境变量）；④ `contracts/openapi.json` 登记 Users tag、UserRole/UserPublic/UserList/UserCreateRequest/UserUpdateRequest、Forbidden 响应，UserSession 增 `role`；⑤ 新增 `tests/test_prod09_users.py` 43 项（1 项 MySQL 环境门跳过）；⑥ 设计说明 `docs/design/users-roles-design.md`。
- 回归：产品单测 **393** 项 OK（8 跳过=MySQL 环境门）；Harness 单测 **43** OK；`ci` 通过；真实进程冒烟（`demo_serve` + uvicorn + httpx，隔离演示库，无真实凭据）**13/13**：引导管理员登录、建 agent 201、agent 用户管理/模型切换 403、仍可读消息、停用撤销会话+登录 401、启用+改密后旧口令 401 新口令 200（`.runtime/p09-live-smoke.json`）。
- 收口：级联重验 DS-05 → IM-03/04 → PROD-06 → PROD-07 → DS-06 → PROD-08 → QA-02 → IM-05 → IM-06 → CL-01 → DP-01 → ENH-01 → QA-03 → DP-02 → QA-04 → CL-02 → DP-03 → CL-03 → CL-04；**顺序教训：IM-07 的检查器要求 gate_state 中 G4 `passed=true`，必须先 `gate G4` 再 `verify IM-07`**（本轮 round2 先验 IM-07 失败一次，G4 重闭后补验通过）；G2/G3 与 G4–G7（廖俊健）重闭；G1 未受影响保持 true。
- 提交：PROD-09 一笔提交并 push（harness/bootstrap）。
- **唯一推荐下一动作**：**PROD-10 操作审计日志**（G8 已解锁；`audit_log` 追加式记录 + 仅 admin 查询；契约增量按 ADR-0007「审计查询路由（仅 admin）」）。
- 边界：未改消息/WS 契约；未加登录限速/CSRF（沿用 auth.py 既有边界声明）；用户管理前端页归 PROD-11；会话仍为进程内存（Redis 不在本任务范围）。

## 上一轮交接（2026-12-19：PROD-08 服务端搜索与分页落地并收口，40/57、G0–G7 全闭；G8=2/19）

- **写本文时状态**：`status` **40/57**；`validate` / `ci` / `pre-commit` 绿；**G0–G7 全闭**（G5=5/5）；G8=2/19（PROD-07、PROD-08）。
- **owner 本轮裁决**：沿用既有批准线（廖俊健）与 commit+push 授权（「继续接手 Qoder 未完成的任务」，审批策略 never ask）。
- **完成 PROD-08（ADR-0007）**：① `RuntimeRepo.list_messages` 把 `cursor` 真正下推——只返回状态历史 id 大于游标的增量、游标态按历史 id 升序（默认仍最新优先）；② 新增 `q`（正文/发送人/会话名，`%`/`_` 字面量转义、大小写不敏感）/`date_from`/`date_to`（`occurred_at` 前 10 位闭区间，与归档视图同口径）/`offset` 与响应 `total`（过滤后总数，活跃+归档同查）；③ `GET /api/v1/messages` 参数校验：非法日期/逆序区间/负 cursor → 422，offset 负值归零；④ `contracts/openapi.json` 登记（参数 + `total` + cursor minimum 0）；⑤ `client.js` 新增 `searchMessages`；`MessageWorkbench.vue` 关键词/日期生效时走服务端搜索 + 「加载更多」offset 分页，状态/平台/视图/排序仍本地叠加，过期响应丢弃、错误回显；⑥ 新增 `tests/test_prod08_search.py` 46 项。
- 回归：产品单测 **350** 项 OK（7 跳过全部为 `UM_TEST_MYSQL_URL` 环境门，其中 5 项为 PROD-08 新增 MySQL 方言对照；此前已用真实 MySQL 8.0 容器跑过同一批用例 0 跳过全过）；Harness 单测 **43** OK；`node --test` 五文件 **56/56**；`npm run build` 通过；隔离演示库（120 条合成消息）+ 无头 Chrome/CDP 实机 **8/8**、6 张截图（`.runtime/p08-ui-verify.json`、`.runtime/p08-shots/`，临时产物不入库）、0 意外控制台报错。
- 收口：级联重验 DS-05 → IM-03/04/05/06 → QA-02/03 → CL-01 → DP-01 → IM-07 → DP-02 → CL-02 → CL-03 → DP-03 → CL-04 → PROD-05 → PROD-06 → ENH-01 → PROD-08；G4 → G5/G6/G7 以廖俊健重闭。ENH-01/PROD-05 证据按 LF 规范化重绑并登记「PROD-08 重验登记」。**教训：PROD-05 证据/报告在首次 verify 之后又被改写导致 validate 失败；补 `verify PROD-05`（首轮失败归档 → validate 转绿 → 二轮通过）后恢复——改绑定文档后必须最后再 verify 一次。**
- **补漏：核查 gate_state 发现 G1/G2/G3 自 UI P0 级联（f66435f）起一直是失败归档（`validate` 不报失败门，只查通过归档一致性；此前交接「G0–G7 全闭」只对了 G0/G4–G7）→ 本轮 `gate G1`/`G2`/`G3` 重闭，G0–G7 现已全部 `passed=true`。今后收口须核对 `gate_state.json` 的 passed 而非只看 `status` 或 validate。**
- 提交：PROD-08 一笔提交并 push（harness/bootstrap）。
- **唯一推荐下一动作**：**PROD-09 多用户与角色（admin / agent）**（ready；契约增量按 ADR-0007：用户管理路由与角色语义、登录兼容 `UM_ADMIN_*` 引导账号）。
- 边界：store/WS 零改动；契约增量仅 ADR-0007 批准范围；根目录两个 .miora 会话文件仍未纳入版本控制。

## 上一轮交接（2026-12-19：UI 降噪 P2 落地并收口，39/57、G0–G7 全闭；下一步 PROD-08）

- **写本文时状态**：`status` **39/57**；`validate` 绿；**G0–G7 全闭**（G5=5/5）；G8=1/19（PROD-07）。
- **owner 本轮裁决**：「批准并commit push，继续下一步p1继续p2继续p2」——沿用批准线（廖俊健）与 commit+push 授权。
- 完成：P2 按设计文档 4.6 / 第六节——登录 facts 精简为 2 项 + 副标题一句化；修复首访未登录误报「会话已失效 / 连接断开」的语义 bug（401 banner 仅登录态内失效时出现）；≤1023 双栏上下等分可滚动、≤620 演示条横滚；平台字标提至 12px（全局最小字号达标）；对比度实算暗 6.25 / 亮 5.38（≥4.5）。设计文档决策记录 17–19 已补。
- 回归：node --test 56/56；build 通过；Python 3.12.10 全量 304 用例 0 失败（2 跳过=MySQL 环境门）；1280/1024/390 三档 + 亮色 + 移动登录页实机截图 0 控制台报错；验收 grep 可见文案无工程词泄漏（命中均为代码标识符/注释/tooltip）。
- 收口：ENH-01 证据 12 键重绑 + 报告「UI 降噪 P2 重验登记」；两轮 verify 全过（IM-05/IM-06/QA-03/ENH-01/DP-01/CL-01 → DP-02/CL-02 人工 → DP-03/CL-03 → CL-04/QA-04 人工 → IM-07）；G4–G7 重闭（廖俊健）。**顺序教训：CL-04 依赖 CL-03，重验序必须排在 CL-03 之后**（本轮首轮排早导致一次依赖失败，补验即过）。
- 提交：P2 一笔提交并 push（harness/bootstrap），顺带推送上一会话未 push 的 IM-07 收口提交 c03391c。
- **唯一推荐下一动作**：**PROD-08 服务端搜索与分页（含 cursor 补拉修复）**（G8 已解锁；契约增量按 ADR-0007，触碰 openapi 须实算级联闭包）。
- 边界：store/WS/契约零改动；根目录两个 .miora 会话文件仍未纳入版本控制。

## 上一轮交接（2026-12-19：IM-07 可选任务收口，G0–G7 全闭 39/57；下一步 PROD-08）

- **写本文时状态（13:0x 实测）**：`status` **39/57**；`validate` 绿；**G0–G7 全闭**（G5 由 4/5 补到 5/5）；G8=1/19（PROD-07）。
- **背景核对**：owner 在本会话授权「沿用廖俊健重验 4 个人工任务 → 重闭 G4/G5/G6 → UI 与 PROD-07 分两笔提交」。核对 git 历史发现该收口已由 Qoder 会话在 owner 批准下完成：PROD-07 独立提交 `973da47`、UI P0 `a4be24a`、人工批准重登记与 G4–G7 重闭 `f66435f`、UI P1 `c6f45ad`，且已 push（HEAD=origin/harness/bootstrap）。故本会话不重复重验人工任务、不重复提交 UI/PROD-07。
- **本会话本轮改动**：① 补齐唯一遗留可选任务 **IM-07**（其检查器依赖 G4 通过，G4 重闭后 8/8 通过）→ `verify IM-07` 通过 → `gate G5`（廖俊健）重闭 5/5。② 修复 PROD-07 HTTP 受理用例的原生竞态崩溃：`tests/test_prod07_reliability.py` 的 `ReplyVersionHttpTests` 改用 no-op outbox（原真实 OutboxSender 的守护发送线程会在内存库连接 teardown 后访问该连接，诱发 0xC0000005，pre-commit 全量 discover 间歇崩溃）；改后 prod07 模块 5/5、全量 discover 3/3 稳定，`verify PROD-07` 重验通过。产品代码无改动。
- **唯一推荐下一动作**：实施 **PROD-08 服务端搜索与分页（含 cursor 补拉修复）**（G8 已解锁；契约增量按 ADR-0007，触碰 openapi 须实算级联闭包）。
- **边界**：本轮 IM-07 收口提交仅本地，未 push（push 须另行批准）；根目录两个 .miora 会话文件仍未纳入版本控制。

## 上一轮交接（2026-12-19：UI 降噪 P1 落地；owner 已批准人工任务并授权 commit+push，全链收口完毕）

- **owner 本轮裁决**：「批准并commit push，继续下一步p1」——即对 11:47 追问的回复：沿用既有授权口径（廖俊健）收口人工任务，并批准提交与推送。
- 完成：P1 按已批准设计文档第四节落地——消息卡两行化 + 悬停「摘要」+ 快捷筛选 chip（归档数进 seg 角标）；中栏状态机唯一主按钮（标记已处理降 ghost，终态 0 primary）；模板短标签；右栏三 Tab（v-show 保持 #context-ai teleport 常驻）；通知/显示设置 popover；连接胶囊去 cursor；「实时通道」卡删除；演示条单行 28px、解释进 tooltip；KPI 副注进 tooltip；步骤条三态配色。设计文档决策记录 11–16 已补。
- 收口：QA-04/DP-02/CL-02/CL-04 以廖俊健批准重验 → DP-03/CL-03 → G4–G7 重闭；P0+P1 与 PROD-07 遗留已分三笔提交并 push（harness/bootstrap，含此前未推送的 5 个历史提交）；P1 证据重绑（ENH-01 12 键 / PROD-05 4 键）+ 报告「UI 降噪 P1 重验登记」后 14 任务二轮全过、门禁重闭。
- 回归：node --test 56/56；build 通过；Python 3.12.10 全量 304 用例 0 失败（2 跳过=MySQL 环境门）；隔离演示环境暗/亮双主题实机截图 0 控制台报错。**注意：本机 PATH 的 python 是工具链 3.13（缺 fastapi），跑 harness/服务必须用 Python312 或 py -3.12**（见 docs/项目启动指南.md）。
- 当前 state：38/57；G0–G7 闭（G5=4/5 缺 IM-07 可选未实施）；G8=1/19（PROD-07）。
- 唯一推荐下一动作：P2 清单（登录页 facts 精简、亮色与 1280/1024/390 三档响应式截图回归）；或 G8 已解锁任务 PROD-08/09/12/17/18。
- 边界：store/WS/契约零改动；根目录两个 .miora 会话文件未纳入版本控制。

## 上一轮交接（2026-12-19：PROD-07 与 UI 降噪 P0 均已实现，待 owner 批准人工任务后统一收口提交）

- **写本文时状态（11:47 实测）**：`status` **32/57**；`validate` **绿**；G0–G3、G7 闭，G8=1/19（PROD-07 已 verify 通过）；G4=3/4、G5=2/5、G6=1/4。数字为写时快照。
- **两个会话的改动都在工作区、均未 commit**：
  - 本会话（PROD-07 可信闭环收口，ADR-0007）：`src/runtime/repo.py`（send_attempts 计量 / 重试耗尽转 dead / /reply 可选 version 乐观锁 / outbox_backlog）、`src/runtime/app.py`（reply version 校验 / health 报告 worker_heartbeat、outbox_pending、send_failed、dead）、`src/runtime/worker.py` + 新增 `src/runtime/heartbeat.py`（每轮写心跳）、`docker-compose.yml`（worker 去整包 env_file、最小权限、心跳 healthcheck）、新增 `tests/test_prod07_reliability.py`（22 项全过；全量 304 项 OK）。`verify PROD-07` 通过；QA-04 提交清单 docker-compose.yml 哈希与报告清单哈希已按实际字节刷新。
  - Qoder 会话（UI 降噪 P0，见其下方交接）：`web/src` 13 个文件 + `web/src/ui/time.js`/`time.test.js`；已重绑 ENH-01/PROD-05/PROD-06 证据并重验非人工链，validate 转绿。
- **唯一阻塞**：人工批准任务 **QA-04 / DP-02 / CL-02 / CL-04** 待 owner 批准（AI 不得代填批准人）；其下游 IM-07 / DP-03 / CL-03 与门禁 G4/G5/G6 随之待闭。因 ENH-01/PROD-05/PROD-06/IM-05/CL-01 证据已绑定 Qoder 尚未提交的 web 新内容，**在 web 改动提交前无法干净提交 harness 状态**（否则检出后 validate 会因哈希不一致失败）。
- **owner 已裁决**：等 Qoder 自行收尾提交；本会话不代提交其 web 改动、不绕过失败门禁、不代填批准人。11:47 追问「授权本会话沿用廖俊健收口 / 去 Qoder 会话批准」未获回复（owner 暂离）。
- **唯一推荐下一动作**：owner 回来后二选一 —— ① 授权本会话沿用既有授权口径（廖俊健）verify QA-04/DP-02/CL-02/CL-04 → IM-07/DP-03/CL-03 → gate G4/G5/G6，再把 UI 改动与 PROD-07 分两笔精确提交；② 在 Qoder 会话批准其人工任务并由其提交 UI，本会话随后提交 PROD-07。收口后继续 **PROD-08 服务端搜索与分页**。
- **红线遵守**：未 push；未触碰/未提交 Qoder 的 web/src；未改既有任务阈值与描述；未代填批准人。

## 上一轮交接（2026-12-19：UI 降噪 P0 落地，非人工链重验完毕，人工门待 owner）

- 完成：按已批准设计文档 `docs/design/ui/ui-optimization-plan.md`（2026-12-19 批准，原型基线 `optimized-console-prototype.html`）实施 P0：`styles.css` 令牌层全量重映射（单一青 accent、6 档字阶、暗色三层明度、发丝线、去渐变/光晕/彩色 KPI 条，类名与布局几何全保留）；新增 `web/src/ui/time.js`（今天/昨天/MM-DD HH:mm，完整 ISO 进 title）+ 4 项单测；10 个组件文案净化（删 eyebrow/副行/底注/工程词，retry/confirm/dead/幂等键/message_type/密度枚举中文化或收进 tooltip）。
- 回归：node --test 56/56；npm run build 通过；unittest 304 用例 0 失败（14 跳过）；check_enh_ui/check_cl01/check_prod_archive_view/check_prod_ai_provider/check_web 功能项全过。唯一测试改动：test_web_state 空态断言随批准文案更新为「暂无待处理消息」（意图不变，见设计文档决策 10）。
- 证据维护：ENH-01/PROD-05/PROD-06 证据 JSON 哈希按 LF 规范化重绑定（12/4/8 键），三份测试报告登记「UI 降噪 P0 重验登记」；两轮 verify 后 IM-05/IM-06/QA-03/DP-01/CL-01/ENH-01/PROD-05/PROD-06 全部重验通过，validate 绿，G7 自动重闭 6/6。
- 当前 state：32/57；G0–G3、G7 闭；G4=3/4（QA-04 人工，改动前即待批）；G5=2/5、G6=1/4 —— 级联停在人工任务 DP-02/CL-02/CL-04（AI 不得代填批准人）。
- 唯一推荐下一动作：owner 批准后依次 `verify DP-02 --human-approved-by <姓名>` → `verify CL-02 --human-approved-by <姓名>` → `verify DP-03` → `verify CL-03` → `verify CL-04 --human-approved-by <姓名>` → `gate G5`/`gate G6`（G4 的 QA-04 沿用既有待批口径）；随后按设计文档 P1 清单继续（消息卡两行化、状态机唯一主按钮、右栏 Tab 化）。
- 边界：本轮全部改动未 commit（push 须另行批准）；P1/P2 未实施；登录页 facts 数字属 P2 保留未动；store/WS/契约零改动。

## 上一轮交接（2026-12-19：基础层补全批次立项 G8 / PROD-07~25）

- **写本文时状态**：`status` **38/57**（新增 19 项未通过），G0–G7 全闭不变，G8=0/19；`validate` 0。数字仅为写时快照。
- **Owner 指示**：「按照功能补全与创新点建议 立项，先帮我补齐基础层」。
- **本轮改动**：① 按 `docs/design/feature-completeness-and-innovation-proposal.md` 登记 **PROD-07~19（13 项 Must，基础层，验证规则已冻结 ready=true）** 与 **PROD-20~25（6 项 Could，创新点，ready=false 规则临近再冻结）**，全部 phase 8 / G8；② `gates.json` 新增 G8（必需=13 项 Must，人工批准），`execution-plan.json` 新增 phase 8 与 G8 里程碑并保留 supersedes 历史；③ 新增 `docs/design/adr/0007-base-layer-feature-batch.md` 记录 Owner 批准、契约增量清单、级联预算与「立即开工基础层覆盖 P0 不扩范围口径」裁决；④ 建议稿本身随本笔入库。**未改任何既有任务、passes、阈值、证据与产品代码。**
- **边界**：决赛 12-20 硬截止与 G0–G7 交付口径不变，G8 不影响决赛提交；创新点契约增量不在 ADR-0007 批准范围；真实发送/push 仍须另行批准。
- **唯一推荐下一动作**：按依赖顺序实施 **PROD-07 可信闭环收口**（已解锁）：先写 `tests/test_prod07_reliability.py`，再改 repo/app/worker/compose，verify 后按既有恢复顺序处理级联与门禁重闭（人工批准人沿用既有授权口径 廖俊健）。
- **阻塞**：无。

## 上一轮交接（2026-12-19 上午：运行时数据库由 SQLite 切换到 MySQL 8.0）

- **写本文时状态**：`status` **38/38**，G0–G7 全闭；`validate`、`ci`、`pre-commit` 均 0；产品单测 282 项（默认 `OK (skipped=2)`，带真实 MySQL 环境变量时 282 项全过）、Harness 单测 43 项 OK。数字仅为写时快照。
- **Owner 指示**：「现在项目用的还是 SQLite，我想用正式的数据库如 MySQL」。
- **本轮改动**：① 新增 `docs/design/adr/0006-mysql-runtime-storage.md` 记录架构决策与级联预算；② 新增 `src/core/db.py` 统一封装 SQLite/MySQL（`?`→`%s` 占位符翻译、`Row` 兼容行列取值、`IntegrityError`/`OperationalError` 归一、PyMySQL `autocommit=True` 与 2006/2013 断线重试一次，支持 `mysql://` 与 `mysql+pymysql://`）；③ `store.py`/`feedback.py`/`repo.py`/`ai/service.py`/`demo.py`/`worker.py`/`serve.py`/`app.py` 接入双后端（`--database-url`、`UM_DATABASE_URL`、`UM_DB_BACKEND=mysql` + `MYSQL_*`，优先级依次递减；`/api/v1/health` 改为真实 `SELECT 1` 并返回 `database_backend`）；④ `docker-compose.yml` 固定 `mysql:8.0` 并为 api/worker 注入 `UM_DB_BACKEND=mysql` 与 `MYSQL_*`；`deploy/requirements.txt` 增加 `PyMySQL==1.1.1`、`cryptography==46.0.5`；⑤ 新增 `tests/test_mysql_backend.py`（4 项配置/方言用例 + 2 项默认跳过的 MySQL 集成用例，由 `UM_TEST_MYSQL_URL` 显式开启）；⑥ 文档与证据同步：决赛完整文档升 2.8（重渲染 PDF 7 页 / 580493 字节）、`deploy-guide.md`、`build-health-report.md`、`cl03-final-doc-report.md`、`prod06-ai-provider-report.md`、`submission-check-report.md`、`README.md`、`PROJECT_CONTEXT.md`，刷新 `CL-03/final-doc.json`、`DP-01/build-health.json`、`PROD-06/ai-provider.json`、`QA-04/submission-manifest.json`；`check_final_doc.py` 存储边界口径更新为「运行时 MySQL + SQLite 仅离线单测/demo + Redis 尚未接入」。
- **真实验证**：本机 Docker 临时起 `mysql:8.0` 容器（库 `umm_test`，端口 13306），`UM_TEST_MYSQL_URL=... python -m unittest tests.test_mysql_backend` 6/6 通过、全量 282 项全过；`serve --database-url` 连真实 MySQL 后 `/api/v1/health` 返回 `database=ok`、`database_backend=mysql`；`worker --once` 日志 `数据库后端: mysql`；`docker compose` 演练（`scripts/deploy_health_check.py`）：build/up/down 均 exit 0，4/4 健康检查、7/7 冒烟（含 health 断言 MySQL 后端）、worker 两轮补偿完成、镜像内单测 282 项 `OK (skipped=2)`，新证据 `DP-01/build-health.json` SHA-256 `dc72451a…`，`check_deploy.py`、`check_deploy_guide.py` 均 8/8。临时容器与临时脚本已清理，本机 `.env` 原字节未改（无 `UM_*`/`MYSQL_*` 行）。
- **恢复顺序**：改动导致 11 个直接绑定任务哈希失配、反向依赖闭包 20 项及 G3–G7 失效 → 先失败归档 G4–G7、首轮 verify 级联、`gate G3` 失败归档使 validate 转绿 → 二轮按依赖重验：IM-01…IM-06、QA-01…QA-04、ENH-01、DP-01…DP-03、CL-01…CL-04、PROD-06 均通过（其中人工任务 IM-03/IM-04/QA-04/DP-02/CL-02/CL-04 与人工门禁 G4/G5/G6/G7 沿用既有授权口径，人工批准人 `廖俊健`）→ `gate G4` 重闭后 `verify IM-07` 通过（该验证器要求 `gate_state.json` 中 G4 `passed=true`，必须先闭 G4 再验 IM-07）→ `gate G3/G5/G6/G7` 重闭 → `validate`/`ci`/`pre-commit` 0。未 push。
- **边界**：运行时（compose api/worker、`serve --database-url`、`worker --database-url`）走 MySQL 8.0；SQLite 仅保留给离线单测与 `demo_serve` 演示；Redis 仍未接入业务（compose 仅占位）；本机 `.env` 未写入任何 `MYSQL_*` 凭据，compose 演练使用临时净化 `.env` 并已恢复；真实验证使用合成的联调数据，未连接真实平台账号。为释放 8000 端口做 compose 演练，停止了此前遗留的本地 `serve` 进程（PID 29432）。
- **唯一推荐下一动作**：Owner 复核 `docs/design/adr/0006-mysql-runtime-storage.md` 与决赛文档 2.8 的存储口径；需要本机直连 MySQL 时用 `UM_DATABASE_URL=mysql://...` 或 `--database-url` 启动 `src.runtime.serve`/`src.runtime.worker`；是否 push 既有与本轮提交须明确批准。
- **阻塞**：无。

## 上一轮交接（2026-12-18 晚：DEF-01 登记修复、级联重验与四阶段复跑）

- **写本文时状态**：`status` **38/38**，G0–G7 全闭；`validate`、`ci` 0。数字仅为写时快照。
- **Owner 指示**：「请先登记并修复 DEF-01，改完再跑一遍」。
- **本轮改动**：① 新增 `docs/testing/defect-register.md` 正式登记 DEF-01（合法 JSON 非对象请求体 500→422）与 4 条关联观察项；② `src/runtime/app.py` 五个写端点（login/process/reply/confirm/ai-active）JSON 解析成功后增加 `isinstance(body, dict)` 校验，非对象返回 422 `validation_error`，retry/webhook 口径不受影响；③ 新增 `tests/test_def01_non_object_body.py` 回归（25 非对象组合 + 非法 JSON 基线 + retry 容忍）。
- **恢复顺序**：validate 报 QA-02/CL-01/PROD-06 哈希变化 → `gate G4/G6/G7` 失败归档 → 首轮 verify 失败并级联 QA-04/CL-02/CL-04 → validate 转绿 → 二轮 verify 三绑定任务通过 → `verify QA-04/CL-02/CL-04`（廖俊健）→ `gate G4/G6/G7`（廖俊健）→ `ci` 0。人工批准人沿用既有授权口径；未 push。
- **复跑结果**（8000 真实服务重启加载修复，`--db .runtime/unified.sqlite3`）：**boundary 55/55**（25 个 DEF-01 用例全转绿）；loop 27/35（#15 飞书群、#13 钉钉单聊完整 7 态链 confirmed；#14 钉钉群平台拒绝 `errcode=300001 session 不存在` → send_failed，连带 5 项断言 FAIL；另 3 项 version 断言口径差）；ai 11/14（3 项 `source_message_id` 字段口径差）；overview 7/7（confirmed 13 / total 20，完成率 0.65）。FAIL 全部归属登记台账观察项，无新增产品缺陷，未改脚本断言。
- **边界**：复跑为非 Harness 验收证据，不改验证规则/阈值；loop 3 条真实发送在 Owner 已批准的测试企业范围内；凭据未打印未入库；#14 保留 send_failed（会话过期，retry 无法恢复，需新入站）。服务以原命令重启，AI 注册表保持 `mock/fast`、deepseek/doubao `key_present=False`。
- **唯一推荐下一动作**：Owner 复核 `docs/testing/defect-register.md` 与复跑证据；决定是否更正脚本断言口径（观察项 1/2），以及是否 push 既有未推送提交与本轮提交（须明确批准）。
- **阻塞**：无。

## 上一轮交接（2026-12-18 傍晚：真实 AI 供应商接入与文档同步、G6 重闭完成）

- **写本文时状态**：`status` **38/38**，G0–G7 全闭；`validate`、`ci`、`pre-commit`、`scan-secrets`、`check_final_doc.py`（8/8）、`check_cl04_defense.py`（8/8）均 0。数字仅为写时快照。
- **Owner 指示**：选择「A 真实接入」路线并提供 AI 供应商凭据（只落本地 `.env` / 进程环境变量），要求「先只接入，继续执行序列」。
- **本轮改动**：不改产品代码、契约、验证规则与任务 passes。① 新增 `scripts/ai_live_probe.py` 端点级真实调用探针，实测 DeepSeek `deepseek-chat` 真实 HTTP 调用 `source=ai` / `degraded=false` / 610 ms，运行时切换 `restarted=false`，缺密钥 `doubao/doubao-pro` 得 `missing_key` 规则式降级对照，`ai_calls` 实算 `calls=2 / degraded_calls=1 / avg_latency_ms=305.0`，摘要前后 status/version/outbox 不变、激活项恢复 `mock/fast`；证据 `docs/testing/ai-live-probe-2026-12-18.json`、记录 `docs/testing/2026-12-18-AI真实供应商接入记录.md`。② 决赛文档升 2.7：§6 补齐所用服务、调用方式、集成位置与分层边界，重渲染 PDF 仍 7 页 / 567136 字节；`cl03-final-doc-report.md` 与 `CL-03/final-doc.json` 哈希同步。③ 答辩 Q&A 第 53 题、统一口径段与模拟答辩报告 §7 加 12-18 补记，`CL-04/defense.json` 的 qa/report 哈希刷新。
- **恢复顺序**：`verify CL-03`（首次因 validate 见旧哈希失败并级联 CL-04，如实归档）→ `gate G6` 失败归档（清除过期通过归档）→ `validate` 转绿 → `verify CL-03` 通过 → `verify CL-04 --human-approved-by 廖俊健`（首次因 defense.json 哈希未刷新失败，刷新后通过）→ `gate G6 --human-approved-by 廖俊健` → `ci` / `pre-commit` 0。人工批准人沿用既有授权口径；未 push。
- **边界**：PROD-06 任务验收仍为「离线单测 + Mock 供应商」，验证器第 8 项口径声明保持原样、历史证据不改写；真实调用载体是隔离 `demo_serve`（独立演示库 + MockTransport）+ 合成文本，不连接真实平台、不读平台凭据、未向真实企业或用户发消息，不是平台真机闭环、容器内调用或供应商选型评测。本记录为非 Harness 独立接入证据。README 属 IM-01 文件证据，本轮不改动。
- **唯一推荐下一动作**：Owner 复核 `docs/testing/2026-12-18-AI真实供应商接入记录.md` 与决赛文档 §6 的分层口径；若认可，再决定是否 push 那 8 笔既有未推送提交与本轮提交（须明确批准）。
- **阻塞**：无。

## 上一轮交接（2026-12-18 傍晚：CL-02 专业版场景演示重录与 G6 重闭完成）

- **写本文时状态**：`status` **38/38**，G0–G7 全闭；`validate`、`ci`、`pre-commit` 均 0，`check_demo_video.py` 8/8。数字仅为写时快照。
- **Owner 指示**：认可实战版画面后要求「需要专业点，去掉多余的 AI 味太浓的字（改掉开屏的『CL-02D·单一闭环测试』改成项目名或者别的更合适更符合真实演示场景的词句），按照真实的介绍演示场景去路，重新编排脚本」；16:13「发好了，开始录吧」。
- **本轮改动**：只重排叙事与文案，不改产品代码/验证器/阈值。开屏改「多平台连接器与统一消息管理 / 统一消息管理平台」+ 流程行「消息接收 → 集中展示 → 处理 → 原路回复 → 状态回流」，字幕前缀「统一消息管理平台 · 场景演示」，删任务号、验收口径、编号与自证式话术；8 段 `zh-CN-YunxiNeural` 正式产品介绍口吻旁白 161.04s。真实模式（8000 + 钉钉 Stream/飞书 WS）下以钉钉 #17 为单一线程，16:13:07 起录 350.0s：798 原始帧、exceptions 0、点选/标记已处理/原路回复实测成功、时间线 6 条、终点「已发送（待回执）」；平台 `errcode=0/http=200`（16:16:26 `runtime.outbox`）。新视频 3,573,612 字节、SHA-256 `73a11f30…`，证据与报告改 `mode=live`、`thread_message_id=17`。详见 `docs/testing/cl02-demo-video-report.md`。
- **恢复顺序**：`gate G6` 失败归档 → `verify CL-02`（首次因依赖 validate 见旧哈希失败并级联 CL-04，validate 随之转绿）→ 再 `verify CL-02` → `verify CL-04` → `gate G6 --human-approved-by 廖俊健` → `ci` / `pre-commit`。人工批准人沿用既有授权口径；未 push。
- **边界**：画面如实保留服务端时间线自带的平台返回码摘要（含平台 message_id 与内部幂等键），未二次遮盖、不写入证据/报告/脱敏日志；终点为「已发送（待回执）」，`feedback_events` 无本线程确认记录，不冒充 confirmed。
- **唯一推荐下一动作**：Owner 观看 `docs/testing/cl02-demo.mp4` 并给出专业版内容复核意见；如需调整，再重录并按同一顺序重验、重闭 G6。
- **阻塞**：无。

## 上一轮交接（2026-12-18 下午：CL-02 实战版视频重录与 G6 重闭完成）

- **写本文时状态**：`status` **38/38**，G0–G7 全闭；`validate`、`ci`、`pre-commit` 均 0，`check_demo_video.py` 8/8。数字仅为写时快照。
- **Owner 指示**：「不跑演示模式，连接真实平台，按照实战场景演示」→「要重录 CL-02 视频，按你说的顺序重验」→ 13:50「已发」（真实入站 id 13–16）。
- **本轮改动**：真实模式（`serve.py` 8000 + 钉钉 Stream/飞书 WS）下，以飞书单聊 id=16 为单一线程完整录制 350.0s：真实入站 → 展示 → 标记已处理 → 原路回复固定联调文案 → 服务端回推 `replied`（时间线 6 条），平台 `code=0/msg=success/http=200`。新 `docs/testing/cl02-demo.mp4` 3,652,033 字节、SHA-256 `deb0a859…`；`demo-video.json` 与视频报告改 `mode=live`，不冒充 `confirmed`。详见 `docs/testing/cl02-demo-video-report.md` 与 `docs/testing/2026-12-18-真实平台实战联调记录.md`。
- **恢复顺序**：`gate G6` 失败归档 → `verify CL-02`（首次因依赖 validate 见旧哈希而级联失效，validate 随之转绿）→ 再 `verify CL-02` → `verify CL-04` → `gate G6 --human-approved-by 廖俊健` → `ci` / `pre-commit`。人工批准人沿用既有授权口径，本版内容复核意见以 Owner 观看后结论为准；未 push。
- **边界**：画面如实保留服务端时间线自带的平台返回码摘要（含平台 message_id 与内部幂等键），未二次遮盖；该值不写入证据/报告/脱敏日志，无凭据、真实姓名或会话标识。视频终点为「已发送（待回执）」，`feedback_events` 无本线程确认记录。
- **唯一推荐下一动作**：Owner 观看 `docs/testing/cl02-demo.mp4` 并给出实战版内容复核意见；如需调整，再重录并按同一顺序重验、重闭 G6。
- **阻塞**：无。

## 上一轮交接（2026-12-18 上午：Harness v1.2 重审问题修复）

- **写本文时状态**：`status` **38/38**，G0–G7 全闭；`validate` 0、Harness 单测 43 项 OK、`py -3.12 .harness/scripts/harness.py ci` 0。
- **本轮修复提交**：`c1dde05`、`1f73592`（按重审建议顺序）：
  1. 修复 `history` 在无任务 `false→true` 跃迁时提前返回、导致“只有门禁通过”的提交不做门禁历史锚定的漏洞；新增 gate-only 篡改回归测试（提交 `c1dde05`）。
  2. 固定环境：GitHub Actions 改 Python 3.12 并安装 `deploy/requirements.txt`；`doctor` 检查 Python 3.12+ 与 fastapi/uvicorn/dingtalk_stream/lark_oapi；pre-commit 钩子先跑 doctor；README/AGENTS/Harness README 同步。PATH 的 `python`（Anaconda 3.14）缺 fastapi，`python harness.py ci` 仍会红，请用装好依赖的 3.12 环境（本机 `py -3.12`）。
  3. 经 Owner 明确批准解耦：`README.md`、`.github/workflows/harness.yml` 移出 IM-01 的哈希证据清单（`check_scaffold.py` 仍检查两者存在与关键内容）；`verify IM-01` 已按新规则通过并更新归档，未触发级联。
  4. 跨平台哈希输入：`.gitattributes` 增加 `*.md text eol=lf`，避免 Windows 检出 CRLF 导致 4 个原始字节哈希检查器（CL-03/PROD-01/PROD-02/PROD-04）失败；未改检查器文件、未触发人工任务重验。
- **验证**：`validate` 0；Harness 单测 43 OK；`py -3.12 harness.py ci` 0（约 34 秒）；`status` 38/38；`history 06fcbce..HEAD` 0。新克隆（含 Windows `core.autocrlf=true`）下 4 个原始字节哈希检查器均 8/8 通过；仅安装 `deploy/requirements.txt` 的干净 Python 3.12 venv 下 doctor、单测、ci 均通过（ci 约 41 秒）。未 push。
- **下一步**：复核本提交后由 Owner 决定是否 push；其余可选的 WP6–WP8 结构减法（派生数据、检查器合并）仍未做。

## 非 Harness 事项（2026-12-18 傍晚：文件传输功能独立原型）

- 用户新需求「加入传输文件功能」，三项澄清后裁定：双向完整闭环 + 独立原型优先 + 不赶 12-20 截止。
- 产物为纯新增目录 `prototype/file_transfer/`（`server.py`、静态前端、21 项离线单测、`demo.py`、`README.md`、本目录 `.gitignore`）；离线 MockTransport 复用既有 Adapter 的 `upload_media`/`build_send_payload`/`send`，不连真实平台、不读凭据。详见 `prototype/file_transfer/README.md`。
- 治理实测：已通过任务绑定 169 个文件，根 `.gitignore` 属 IM-01 证据故未改（改用原型目录内 `.gitignore` 排除 `.storage/`）；`validate`/`ci`/`pre-commit` 全 0，`status` 仍 38/38、G0–G7 全闭，无级联失效。**非正式立项、非验收证据**，不改变任何 `passes`。
- 顶部「当前交接」的唯一推荐下一动作不变（Owner 复核专业版 CL-02 视频）。文件传输原型若决定正式立项，须另定范围并走 ADR + 新增任务规则冻结 + 级联重验，需 Owner 明确指令。

## 非 Harness 事项（2026-12-18 11:47：真实平台实战联调完成）

- 应 Owner 要求「不跑演示模式，连接真实平台，按实战场景演示」，以真实模式（`serve.py` + 钉钉 Stream / 飞书长连接）完成 4 条真实链路：飞书单聊/群 @、钉钉单聊/群 @，Owner 本人在客户端触发，系统各原路回复一条固定联调文案。
- 结果：4 条均 `replied` / outbox `sent`；平台返回飞书 `code=0,msg=success,http=200`、钉钉 `errcode=0,http=200`；只读回执查询 3 条 `ok=true,http=200`，钉钉 `send_status=SUCCESS`。长连接断连后自动重连实测。
- 详见 `docs/testing/2026-12-18-真实平台实战联调记录.md`。**该记录不是 Harness 验收证据**，不改变任何任务 `passes`、验证规则或门禁；`status` 仍 38/38、G0–G7 全闭。局限：终点 `replied` 而非 `confirmed`、钉钉群无回执键、CL-02 视频仍为演示模式证据。
- 唯一推荐下一动作：由 Owner 决定是否要「重录实战版 CL-02 视频」——若改 `mode=live` 会牵动 `demo-video.json`、报告、CL-02/CL-04 重验与 G6 重闭，需明确指令后再动；本轮未动。

## 上一轮交接（2026-12-18 上午：CL-02 演示视频重录完成）

- **写本文时状态**：`status` **38/38**，G0–G7 门禁全闭；`ci` 0、`pre-commit` 0。数字仅为写时快照。
- **Owner 指示**：12-17 版 CL-02 视频「旁白太过机器人」，要求重新调用相关工具录制。
- **本轮改动**：完整重跑 CDP 录制工具链（350.0s / 843 原始帧 / exceptions 0），旁白改为在线神经语音 `zh-CN-YunxiNeural` + 口语化文稿（8 段，替换本地 SAPI Huihui）；新 `docs/testing/cl02-demo.mp4` 3,522,853 字节、SHA-256 `339cea2f…`；同步 `demo-video.json` 与视频报告，`check_demo_video.py` 8/8。治理按 `gate G6` 失败归档 → `verify CL-02`（廖俊健）→ `verify CL-04`（廖俊健）→ `gate G6`（廖俊健）→ `ci 0` 恢复级联。
- **边界**：人工批准人沿用 12-17 既有授权口径（廖俊健）；**新版视频内容复核意见以 Owner 观看后结论为准**；演示模式（隔离库 + MockTransport），未连真实平台；Harness v1.1 的 G6 通过归档曾与回退任务冲突，故先写失败归档再重闭，非绕过门禁。未 push。
- **唯一推荐下一动作**：Owner 观看 `docs/testing/cl02-demo.mp4` 并给出旁白/内容复核意见；如仍需调整，再重录并按同顺序重验、重闭 G6。
- **阻塞**：无。

## 上一轮交接（2026-12-17 深夜五：Harness 工程化迭代 v1.1 完成；2026-12-18 上午已 push）

- **写本文时状态**：`status` **38/38**，G0–G7 门禁全闭（G5 5/5 含可选 IM-07、G6 4/4）。全部任务已通过，无剩余产品任务；数字仅为写时快照，实时以 `status` 与 `gate_state.json` 为准。
- **Owner 指示**：「项目AI harness工程化迭代」→ 只加固 Harness 自身，不改任何任务的 `passes`、`verification`、阈值、证据文件或产品代码。
- **本轮改动**（整合既有 `chore/harness-wp14` 分支 WP1–WP4，并补门禁历史锚点）：
  - **WP1 门禁证据零盲区**：`validate` 按 `gates.json` 动态枚举归档（G7 与 G0–G6 同规则），拒绝悬空 gate_state 指针、未知门禁指针、未定义门禁归档；`gate` 新写入记录含 `git_head`；`history` 新增门禁 `passed=false→true` 锚定（head 提交内归档哈希/时间/结论/required_features 与指针、定义一致，`git_head` 位于被查历史内）。`feature-list.schema.json` 去掉 `phase<=6`/`G0–G6` 过期约束。
  - **WP2 导出模式密钥扫描降噪**：非 Git 导出忽略 `__pycache__`/`.venv`/`node_modules` 等生成缓存目录、`*.pyc/*.pyo` 与含 NUL 的二进制文件；真实文本密钥仍命中。
  - **WP3 进程内只读验证命令缓存**：同一次 CLI 进程内，`validate`、`scan-secrets`、两套 unittest 四条全局只读命令复用首次结果；不跨进程、不落盘；`--no-cache` 关闭。`ci` 本次实测 32.8s（此前同仓记录约 183s）。
  - **WP4 交接瘦身 + 测试隔离**：历史交接原文归档到 `.harness/history/progress-archive-2026-12-17.md`；`AGENTS.md` 与 `.harness/README.md` 改为引导看实时 status；`docs/harness-design.md` 升 v1.1（§10 迭代记录）；Harness 单测 `setUp` 清理 hook 注入的 `GIT_*` 变量，避免临时 Git 仓库误写真实仓库。
  - 单测 33 → 41；新增回归覆盖 G7 归档篡改、悬空指针、未知门禁、门禁历史 git_head、导出扫描缓存/二进制、只读命令缓存与关闭开关、hook 环境隔离。
- **本轮验证（实跑，Python 3.12.10 解释器）**：`unittest discover .harness/scripts` 41 OK；`validate` 0；`scan-secrets` 0；`ci` 0（32.8s）；`history <root>..HEAD` 与 `history f50df96..HEAD` 均 0；`status` 38/38。复跑入口：`C:/Users/15113/AppData/Local/Programs/Python/Python312/python.exe .harness/scripts/harness.py ci`（PATH 上的 Anaconda 3.14 无 fastapi，两个 demo 探针依赖 3.12）。
- **边界**：本轮未 `verify`/`gate` 写入任务或门禁状态（`gate_state.json`/evidence 未变）；未改 `feature_list.json`。Harness v1.1 提交 `428465a` 已按 Owner 2026-12-18「push」指示推送到 `origin/harness/bootstrap`，`git ls-remote` 与 GitHub API 复核远端为 `428465a`（Push 时 Git 自带 curl 的 DNS 落到不可达 IP；临时用 `-c http.sslBackend=schannel -c http.curloptResolve=github.com:443:140.82.114.3` 成功，未改全局/仓库配置；本交接补记随后单独提交）。`chore/harness-wp14` 分支及其 worktree 保留（其 4 个提交是 WP1–WP4 的原始版本，未 merge，改动已整合到主线）。
- **唯一推荐下一动作**：无必须动作（Harness v1.1 已推送远端）。若继续工程工作，可选（需 Owner 另定范围）：CL-04 答辩登记的产品缺口（cursor 回填、dead 重试、health 常量、worker healthcheck 等）或 Harness 第二批（哈希口径统一、schema/角色说明收尾）；当前无待办产品任务。
- **阻塞**：无。真实平台发送、真实供应商账号等外部事项仍需 Owner 单独授权。

## 会话结束检查单

1. 工作区只包含本任务相关改动，失败证据未删除。
2. 已运行必要验证，命令与退出码已写入报告。
3. 若任务通过，必须能看到对应 `last_verification`；否则不得声称完成。
4. 更新本文件的「当前交接」，写清唯一下一动作与阻塞。
5. 提交 Git；提交哈希写入会话交接模板或 Agent 报告。
