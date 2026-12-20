# PROD-22 设计：可交互可靠性沙盘

- 任务：`.harness/feature_list.json` → PROD-22（G8 / phase 8 / **Could**，Dev-FE，human_required=false，依赖 PROD-07）
- 契约依据：**ADR-0010**（`docs/design/adr/0010-reliability-sandbox.md`，Owner 2026-12-20 指示「继续」；
  沿用 ADR-0003 决策 2：demo 端点**契约外**、仅演示入口挂载）。**无 `contracts/openapi.json` 增量**（仍 38 路径 / 66 schema）。
- 提案来源：`docs/design/feature-completeness-and-innovation-proposal.md` I-03「可交互可靠性沙盘」
- 实施日期：2026-12-20
- 关联：`src/runtime/sandbox.py`、`src/runtime/demo.py`、`web/src/components/SandboxPanel.vue`、
  `web/src/App.vue`、`web/src/styles.css`、`tests/test_prod22_sandbox.py`

## 1. 目标与 DoD

1. **仅演示入口挂载**：按钮触发 重复事件 / 429 限流 / Token 过期 / 超时 / 崩溃恢复 五个场景；
2. **实时展示** 状态流转、重试次数、降级标志与「预期 vs 实际」对照，**附对应单测名**；
3. **合成事件 + MockTransport**，不向真实平台发请求。

## 2. 仅演示入口（契约外，不改 openapi / 真实入口）

| 路径（契约外） | 方法 | 说明 |
|---|---|---|
| `/api/v1/demo/scenarios` | GET | 场景清单（5 个）：id/title/fault/description/expected/test_refs |
| `/api/v1/demo/scenarios/{scenarioId}/run` | POST | 执行一个场景，返回预期对照/状态流转/重试/降级/步骤/单测名 |

- 仅 `register_demo_routes`（demo_serve）注册；真实入口 `serve.py` 不挂载 → 真实入口请求这两条路径为 404。
- 前端 `SandboxPanel.vue` 与 `DemoControls.vue` 一样用 `fetch(API_BASE + /demo/...)` 直连（**不进 `client.js` 契约路由表**）。
- 场景运行在**独立演示库**（demo.sqlite3）产生一条 `【演示】` 合成消息；`demo.reset()` 会一并清空。

## 3. 五个场景与预期（`src/runtime/sandbox.py`）

| id | 故障 | 触发 | 预期行为 | 实算字段 |
|---|---|---|---|---|
| `duplicate` | 重复事件 | 同一 `platform_event_id` 的合成事件投递两次（真实 ingress 去重） | 仅首次 accepted；重投 duplicate；消息 +1、状态历史不追加 | `state_flow=[received,stored]`、attempts 0、degraded false |
| `rate_limit_429` | 429 限流 | 沙盘 transport 恒回 `{http_status:429, errcode:429}`；Adapter `max_attempts=5`、`sleeper` 记录退避 | 500ms 起步 2 倍指数退避（500/1000/2000/4000ms），5 次尝试后 → `send_failed`（可重试，不伪造成功） | attempts 5 / retry 4 / backoff_ms / degraded true |
| `token_expired` | Token 过期 | 第 1 次带 `expired_token` → 401；TokenCache 失效刷新 → `new_token` 重发 | 401 → 立即刷新 Token → 新 Token 重发成功 → `replied`（2 次尝试 / 1 次刷新，未降级） | attempts 2 / retry 1 / token_refreshes 1 / degraded false |
| `send_timeout` | 网络超时 | 沙盘 transport 抛 `TimeoutError` | `send_failed` + 原因含 TimeoutError；结果未知不自动重发、不伪造成功 | attempts 1 / retry 0 / degraded true |
| `crash_recovery` | 崩溃恢复 | 回复受理后停 `replying`（模拟发送线程随进程退出）→ 调 `repo.recover_interrupted()` | replying → `send_failed`（可重试）；不进入 replied/confirmed | attempts 0 / degraded true / `pre_recovery_status` / `recovered_total` |

实现要点：
- 每个场景的 transport / token provider 都是**场景内新建的内存函数**（记录调用、返回预置响应、抛预置异常），
  不使用 `demo_serve` 的 `MockTransport`，不导入真实凭据、不发起任何网络请求（单测用 `socket.connect` 抛错证明零 socket）。
- 429 / token / 超时走**真实的** `OutboxSender.send` + `DingTalkAdapter.send`（真实重试/退避/刷新/失败落库），
  因此 `state_flow` 来自 `message_status_history` 的真实记录，`message.error_message` 与 outbox 状态也由真实代码写入。
- `crash_recovery` 调真实 `repo.recover_interrupted()`（与 serve 启动恢复同一路径）；它会把演示库里所有 `replying`
  消息落为 `send_failed`（与真实启动恢复语义一致），返回 `recovered_total` 如实呈现。
- 每个场景结果统一字段：`demo`、`synthetic`、`scenario`、`title`、`fault`、`description`、`run_at`、`message_id`、
  `expected`、`actual`、`verdict`（`pass`/`mismatch`）、`checks[{name,ok,expected,actual}]`、`state_flow`、`steps`、
  `attempts`、`retry_count`、`backoff_ms`、`token_refreshes`、`degraded`、`degrade_reason`、`final_status`、`test_refs`、
  `transport`（「SandboxMockTransport（仅内存记录调用，零网络请求）」）。
- `verdict` = 所有 `checks` 为真才 `pass`；`degraded` 表示该场景是否进入失败/降级路径（429 耗尽、超时、崩溃恢复为 true；
  幂等去重与 Token 自愈为 false），`degrade_reason` 说明原因。

## 4. 对应单测名（`test_refs`，逐条可解析）

- duplicate → `tests/test_cl01_demo.py::DemoPipelineTests.test_duplicate_replays_same_platform_event_id`、
  `tests/test_qa_core_faults.py::ServiceFaultInjectionTests.test_duplicate_event_injection`
- rate_limit_429 → `tests/test_qa_platform_faults.py::RateLimitTests.test_dingtalk_429_backs_off_then_ends_in_send_failed`、
  `…test_feishu_429_is_retried_with_backoff_and_reported_as_send_failed`
- token_expired → `…::TokenExpiryTests.test_401_triggers_refresh_and_resend_with_new_token`、
  `…test_dingtalk_token_refreshes_before_300s_remaining`
- send_timeout → `…::NetworkTimeoutTests.test_dingtalk_timeout_is_visible_and_not_faked_as_success`
- crash_recovery → `tests/test_mysql_backend.py::MySQLIntegrationTests.test_store_constraints_and_worker_paths_on_mysql`、
  `tests/test_prod22_sandbox.py::SandboxRunnerTests.test_crash_recovery_scenario`

单测 `test_test_refs_point_to_real_existing_test_cases` 会检查每个 ref 的文件存在、类名与方法名确实出现在源码中。

## 5. 前端（仅演示模式可见）

- `App.vue`：新增 `demoMode` ref 与 `probeDemoMode()`（`fetch(API_BASE + "/demo/mode")`，200 且 `demo===true` 才为真；
  真实入口 404 → false）；`views` 改为 computed：`demoMode ? [...BASE_VIEWS, SANDBOX_VIEW] : BASE_VIEWS`；
  `SANDBOX_VIEW = { key: "sandbox", label: "可靠性演练", icon: "bolt" }`（**不占 Alt+1..8**，`help.js` 不变）。
  rail 的「运维」组在演示模式追加沙盘按钮；「配置」组用 `views.slice(6, 8)` 保持运维/设置位置稳定。
  `<SandboxPanel v-else-if="state.activeView === 'sandbox'" @select="selectMessage" />`。
- `SandboxPanel.vue`：加载 `/demo/scenarios` → 5 个场景按钮（busy 防重入）；点击 → POST run → 展示：
  verdict（「符合预期」/「与预期不符」）、预期行为 vs 实际结果两栏、状态流转 `state_flow`、尝试/重试、退避 ms、
  Token 刷新、降级标志（已降级/未降级 + 原因）、最终状态、逐项预期对照（✓/✗ + 预期 + 实际）、实时步骤、
  对应单测（文件 · 用例）、「查看本次合成消息 #id」（emit select → 回消息值班台并选中）。
- `styles.css`：`.sandbox-*`（复用既有令牌/卡片/按钮；5 列 → ≤1100 3 列 → ≤620 1 列）。

## 6. 红线与诚实边界

- **仅演示入口**：端点只由 `register_demo_routes` 注册；`serve.py` 无 sandbox/demo 字样；`openapi.json` 无 `/demo/` 路径
  （保持 38 路径 / 66 schema）；`client.js` 无 demo 路由。真实入口 `/api/v1/demo/scenarios` 为 404（单测验证）。
- **不向真实平台发请求**：所有场景 transport 为场景内内存函数；单测 patch `socket.socket.connect` 抛错仍全通过；
  演示适配器的 `MockTransport.requests` 全程保持空（未触碰）。
- **不写真实库**：只在演示库（`RuntimeRepo` 指向 demo.sqlite3 / 内存）上执行；`demo.reset()` 可清空。
- 「实时展示」= 按钮触发后在页面即时呈现本次运行的全部实算字段与步骤（非事件流推送）；沙盘结果不落库，
  重复点击会新增一条合成消息（演示库可 reset）。
- 故障注入是**模拟**（transport 返回 429/401/超时），不等于真实平台故障现场验收；真实平台发送与凭据仍须人工批准。
- 未改既有状态机/重试策略/429 退避/Token 刷新实现；沙盘只调用它们并读取结果。
- 沙盘不属于 `G8` 必需 13 项（PROD-07~19）；G8 仍 13/19 必需通过口径，追加 PROD-20~22 后显示 16/19。
