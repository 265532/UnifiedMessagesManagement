# ADR-0010：PROD-22 可交互可靠性沙盘——仅演示端点（无冻结契约增量）与验证规则冻结

- 状态：**已批准（据 Owner 本会话指示记录，AI 未代拟批准）**
- 日期：2026-12-20
- 决策人：廖俊健（项目 Owner）
- 关联：ADR-0003（demo 端点契约外、仅演示入口挂载）、ADR-0007（G8 立项；PROD-20~25 契约增量另走 ADR）、
  PROD-22、PROD-07、QA-02、`docs/design/feature-completeness-and-innovation-proposal.md` I-03

## 背景

PROD-21（交班简报）已于 2026-12-20 通过并收口（53/57）。上一轮交接写明「**唯一推荐下一动作**：
PROD-22 可交互可靠性沙盘（提案 I-03「低成本、演示效果最好」；演示模式专用，不改真实入口/冻结契约，
仍 `ready=false` → 先补 ADR-0010 与验证规则并单独提交，再实施）」。Owner 随后指示「继续」。

## Owner 指示（批准依据，逐字记录）

> 「继续」

（前置上下文：上一轮交接「**推荐下一动作：PROD-22** … 演示模式专用、不触碰真实入口与冻结契约」，
以及「仍 `ready=false`，需先按同一流程补 ADR-0010 与验证规则（`ready=true`）并单独提交，再实施」。）

## 决策 1：**无冻结契约增量**（仅新增契约外 demo 端点）

沿用 ADR-0003 决策 2 / CL-01 的既有口径：demo 端点不进 `contracts/openapi.json`，仅由独立演示入口
`src/runtime/demo_serve.py` → `register_demo_routes` 挂载；真实入口 `serve.py` 不挂载（字节不改）。

| 路径（**契约外**） | 方法 | 说明 |
|---|---|---|
| `/api/v1/demo/scenarios` | GET | 列出 5 个可靠性演练场景：id/title/fault/描述/预期/对应单测 |
| `/api/v1/demo/scenarios/{scenarioId}/run` | POST | 执行一个场景（合成事件 + 沙盘 MockTransport），返回预期对照、状态流转、重试次数、降级标志、单测名 |

- **不改** `contracts/openapi.json`（仍 38 路径 / 66 schema）、不改 `UnifiedMessage`/状态机/WS/真实入口。
- 场景全部只用合成事件 + **沙盘 MockTransport**（内存记录调用、零网络请求、不读取任何真实凭据）；
  即使在演示模式下也不会向真实平台发请求。场景运行会在**独立演示库**（demo.sqlite3）产生合成消息。
- 5 个场景：`duplicate`（重复事件幂等）、`rate_limit_429`（429 指数退避重试耗尽）、
  `token_expired`（401 → Token 刷新 → 新 Token 重发成功）、`send_timeout`（超时失败可见不伪造成功）、
  `crash_recovery`（进程中断遗留 replying → 启动 `recover_interrupted` → send_failed 可重试）。
- 每个场景返回 `expected`/`actual`/`verdict`、`checks`（预期 vs 实际逐项）、`state_flow`（状态流转）、
  `attempts`/`retry_count`/`backoff_ms`、`token_refreshes`、`degraded`/`degrade_reason`、`test_refs`（对应单测名）、
  `steps`（时间线）、`message_id` 回链；全部数据由真实 store 历史与沙盘 transport 调用记录实算。

## 决策 2：PROD-22 验证规则冻结（`ready: false → true`）

- `verification.files`：
  - `src/runtime/sandbox.py`，必需内容 `["scenario", "degraded"]`；
  - `web/src/components/SandboxPanel.vue`，必需内容 `["可靠性演练"]`。
- `verification.commands`：`["python -m unittest tests.test_prod22_sandbox -v"]`。
- 阈值由专用单测 `tests/test_prod22_sandbox.py`（≥12 项）承载：5 场景的预期对照与实算字段、演示入口隔离、
  不向真实平台发送（沙盘 transport 仅内存）、契约未增、前端仅演示模式可见、HTTP 流程与鉴权。

## 不变项

- 不修改任何既有任务（PROD-01~21）的描述、阈值或已归档证据（如字节变化则按级联重绑/重验）。
- 真实平台发送、真实凭据、push/发布仍须 Owner 明确授权（本 ADR 不授权）。
- 本轮仅 PROD-22；PROD-23~25 仍 `ready=false`，不因本 ADR 自动解锁。

## 审批留痕

```yaml
status: approved
approved_by: 廖俊健
recorded_at: 2026-12-20T19:50:00+08:00
decision_ref: 2026-12-20 Owner 对话指示「继续」（接续上一轮交接「推荐下一动作：PROD-22 … 先补 ADR-0010 与验证规则（ready=true）并单独提交，再实施」）
scope: PROD-22 仅演示端点（/api/v1/demo/scenarios 与 /run，契约外无 openapi 增量）与验证规则冻结（ready=true）
pending: PROD-23~25 的契约增量与验证规则另行决定；真实平台发送/凭据/push 另行批准
```
