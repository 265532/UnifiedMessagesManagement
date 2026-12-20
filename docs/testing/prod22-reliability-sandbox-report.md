# PROD-22 可交互可靠性沙盘验证报告

- 任务：PROD-22（Phase 8 / G8，**Could**，Dev-FE，human_required=false，依赖 PROD-07）
- 实施日期：2026-12-20
- 契约依据：`docs/design/adr/0010-reliability-sandbox.md`（Owner 对话「继续」；**无冻结契约增量**，仅演示端点）
- 设计说明：`docs/design/reliability-sandbox-design.md`
- 绑定验证（冻结后）：`src/runtime/sandbox.py`（含 `scenario`、`degraded`）、
  `web/src/components/SandboxPanel.vue`（含 `可靠性演练`）；命令 `python -m unittest tests.test_prod22_sandbox -v`

## 1. 交付物

| 交付物 | 说明 |
|---|---|
| `src/runtime/sandbox.py` | `SCENARIO_META` / `TEST_REFS` / `SandboxRunner`（5 场景：重复事件、429 退避、Token 过期刷新、发送超时、崩溃恢复）+ `list_scenarios()` |
| `src/runtime/demo.py` | 仅演示入口注册 `GET /api/v1/demo/scenarios`、`POST /api/v1/demo/scenarios/{scenario_id}/run`（契约外，ADR-0003/0010） |
| `web/src/components/SandboxPanel.vue` | 演示模式「可靠性演练」视图：5 场景按钮、预期 vs 实际、状态流转、尝试/重试/退避/Token 刷新/降级标志、逐项对照、实时步骤、对应单测名、合成消息回链 |
| `web/src/App.vue` | `demoMode` 探测（`/api/v1/demo/mode`）、`views` computed + 演示模式追加 `SANDBOX_VIEW`（第 9 视图，不占 Alt+1..8）、rail 运维组按钮、`<SandboxPanel @select>` |
| `web/src/styles.css` | `.sandbox-*` 样式（复用令牌；响应式） |
| `tests/test_prod22_sandbox.py` | **29** 项离线单测（场景目录/单测名可解析、5 场景实算、零 socket、零演示 transport 调用、仅演示入口、契约未变、前端接线、HTTP 流程） |
| `docs/design/adr/0010-reliability-sandbox.md`、`docs/design/reliability-sandbox-design.md`、本报告 | ADR、设计、验证记录 |
| 验证规则冻结 | `feature_list.json` PROD-22 `verification.ready=true`（独立提交 `77da3d3`） |

## 2. DoD 对照

| DoD | 结论 | 依据 |
|---|---|---|
| 仅演示入口挂载：按钮触发重复事件/429/Token 过期/超时/崩溃恢复场景 | PASS | 5 个 `.sandbox-btn` 按钮（实机 25/25）；路由只在 `register_demo_routes`；真实入口（无 demo）请求 `/api/v1/demo/scenarios*` 均 404；`serve.py` 无 sandbox/demo 字样；`openapi.json` 无 `/demo/` 路径 |
| 实时展示状态流转、重试次数、降级标志与预期对照，附对应单测名 | PASS | 实机：429 → `received → stored → displayed → processed → replying → send_failed`、尝试/重试 `5 / 4`、退避 `500 / 1000 / 2000 / 4000`、`已降级`、5 条逐项对照（✓）、8 步实时步骤、`test_qa_platform_faults.py · RateLimitTests…` 单测名；Token → `2 / 1`、刷新 1、未降级、`replied`；超时 → `1 / 0`、`send_failed`、TimeoutError；崩溃 → `replying→send_failed`、已降级；重复 → `received → stored`、`0 / 0`、未降级 |
| 合成事件 + MockTransport，不向真实平台发请求 | PASS | 场景只用内存 transport；单测 patch `socket.socket.connect` 抛错仍全过；演示适配器 `MockTransport.requests` 全程 `[0, 0]`；场景结果 `transport=SandboxMockTransport（仅内存记录调用，零网络请求）`；`demo` + `synthetic` 标记为 true |
| 新增离线单测 ≥12 项（冻结阈值） | PASS | `tests/test_prod22_sandbox.py` **29** 项通过 |
| 契约与验证规则（ADR-0010） | PASS | 无 openapi 增量（38 路径 / 66 schema 不变）；`feature_list` ready=true；演示端点受会话保护（401） |

## 3. 实跑结果（2026-12-20）

| 命令 | 退出码 | 结果 |
|---|---|---|
| python -m unittest tests.test_prod22_sandbox -v | 0 | **29** 项通过 |
| python -m unittest discover -s tests -p "test_*.py" | 0 | **754** 用例 OK（12 跳过=MySQL 环境门） |
| python -m unittest discover -s .harness/scripts -p "test_*.py" | 0 | 43 用例 OK |
| node --test（前端 12 个纯逻辑文件） | 0 | **146/146** |
| npm run build / npm run lint（cwd=web） | 0 | 构建成功；lint 0 |
| python .harness/scripts/check_web.py | 0 | 8/8 |
| python .harness/scripts/check_cl01.py --min-steps 7 --min-test-count 8 | 0 | 8/8 |
| python .harness/scripts/check_prod_archive_view.py | 0 | 8/8 |
| python .harness/scripts/check_prod_ai_provider.py | 0 | 8/8 |
| python .harness/scripts/check_prod_desktop_notify.py | 0 | 8/8 |
| python .harness/scripts/check_enh_ui.py | 0 | 8/8（重绑后） |
| 隔离演示库 + 无头 Chrome/CDP（`.runtime/p22_browser.mjs`，临时） | 0 | **25/25**，6 张截图 |
| harness.py validate / ci | 0 | 通过 |
| harness.py verify PROD-22 | 0 | 通过并归档 `.harness/evidence/PROD-22/result.json` |

## 4. 实机 25 项（真实键鼠，隔离演示库，端口 8027）

1. 真实键盘登录（demo_serve）；跳过 PROD-19 首次引导；
2. 演示模式探测成功 → rail 出现「可靠性演练」（共 9 个入口：8 常规 + 沙盘）；`Alt+6` 仍是交班简报（沙盘不占快捷键）；
3. 打开「可靠性演练」→ 5 个场景按钮；页面声明「仅演示模式 + 合成事件 + 沙盘 MockTransport 零网络请求」；
4. 点 429 场景 → verdict「符合预期」+ 预期行为/实际结果；`5 / 4` 尝试重试、`500 / 1000 / 2000 / 4000` 退避、`已降级`、`send_failed`；
   状态流转 `received → stored → displayed → processed → replying → send_failed`；单测名 `tests/test_qa_platform_faults.py` + `RateLimitTests`；
   逐项对照 5 条 + 实时步骤 8 条；
5. 点 Token 过期 → 2 次尝试 / Token 刷新 1 / 未降级 / 最终 `replied`；
6. 点发送超时 → `send_failed`、已降级、`TimeoutError` 可见、`1 / 0`（不自动重发）；
7. 点进程中断恢复 → `replying` → `send_failed`、已降级、符合预期；
8. 点重复事件 → `received → stored`、`0 / 0`、未降级、含 duplicate 检查；
9. 点「查看本次合成消息 #5」→ 回消息值班台并选中该合成消息（`#5`）；
10. API 复核：`/demo/scenarios` 200（5 场景）；5 次运行产生 5 条 `【演示】` 合成消息；health 200；全程 0 意外控制台报错。

## 5. 级联与门禁

- 失效闭包 **13** 项（SEED `{IM-05, ENH-01, CL-01}`）：CL-01/02/03/04、DP-01/02/03、ENH-01、IM-05/06/07、QA-03、QA-04。
- 两轮重验（round1 诚实失败归档解锁 validate → round2 全过）；round2 顺序：
  `IM-05 → IM-06 → QA-03 → QA-04 → gate G4 → IM-07 → CL-01 → DP-01 → DP-02 → CL-02 → DP-03 → CL-03 → CL-04 → ENH-01`
  （G4–G8 人工批准人：廖俊健）。
- 重闭 **G2/G3/G4/G5/G6/G7/G8**；G8=16/19（13 Must + PROD-20 + PROD-21 + PROD-22）。
- ENH-01 2 键（`styles`/`app`）LF 重绑 + 「PROD-22 重验登记」（`regression_current` **38 路由 / 754 单测**）。
- `Alt+1..8`、`help.js`、`client.js`、`contracts/openapi.json`、`app.py` 均未改（无路由 pin 变更）；`tests/test_prod19_help_pwa.py`
  的对 App.vue 断言从 `views[action.index]` 更新为 `views.value[action.index]`（views 改 computed）。
- 未触碰后端发送链路/真实平台适配器/真实入口；未新增前端依赖。

## 6. 口径声明与已知限制

- 全部离线单测 + 沙盘内存 MockTransport + 隔离演示库无头 Chrome/CDP 实机；**故障为模拟注入，不等于真实平台故障现场验收**；
  未向真实用户发送消息、未使用真实凭据、未向真实平台发请求。
- 沙盘运行会在演示库产生合成消息（含 `send_failed`/`replied` 等状态）；`demo.reset()` 可清空；沙盘结果自身不落库。
- 「实时展示」= 点击按钮后即时返回并渲染本次运行的实算结果与步骤（非后台推送/动画回放）。
- `crash_recovery` 调用真实 `repo.recover_interrupted()`，会把演示库中所有 `replying` 消息落为 `send_failed`（与真实启动恢复一致），
  返回 `recovered_total` 如实呈现。
- 沙盘不是 G8 必需项（G8 必需仍 13 项 PROD-07~19）；PROD-23~25 仍未解锁。
