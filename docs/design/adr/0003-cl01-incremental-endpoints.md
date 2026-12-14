# ADR-0003：CL-01 契约增量端点（confirm / stats）与演示端点不进契约

| 项 | 内容 |
| --- | --- |
| 状态 | **已采纳（approved）**——Owner 2026-12-14 明确批准，允许按下述范围改动 `contracts/openapi.json` |
| 日期 | 2026-12-14（起草并批准） |
| 起草 | Arch Agent（依据 CL-01 DoD、QA-03 遗留缺口①、2026-12-14 方案评审结论） |
| 决策人 | 廖俊健（队长 / 唯一真人批准人）——2026-12-14 10:33（GMT+8）在对话中明确指令「批准 ADR-0003」 |
| 适用范围 | `contracts/openapi.json` 的增量路由；CL-01 演示端点的契约外口径 |
| 关联文档 | `docs/design/cl-01-demo-enhancement-plan.md`（v2）、`docs/testing/e2e-walkthrough.md` 第 6 节 |

## 背景

G2 已冻结 `contracts/`。CL-01 DoD 要求「处理统计与分类建议可追踪」，QA-03 走查发现「平台回执确认入口未接线」（`replied → confirmed` 在真实链路只能由补偿器或人工触发）。闭合这两项需要新增产品端点：

- `POST /api/v1/messages/{messageId}/confirm`：调用 `FeedbackTracker.confirm_ack`，WS 广播 `message.status_changed`；
- `GET /api/v1/stats`：按平台/状态聚合 + 闭环完成率 + 分类建议（suggestions，逐条带 message_id）。

按 AGENTS.md 第 4 节与 Arch-Agent 规则，**G2 后对冻结契约的任何变更（含新增路由）都必须记录 ADR 并经审批**，不存在"增量豁免"。

## 决策（Owner 已批准）

1. `contracts/openapi.json` **仅新增**上述两条路由；既有 11 条路由（auth/login、auth/logout、auth/me、messages、messages/{messageId}、process、reply、retry、todos、webhooks/{platform}、health）的路径与语义不变。
2. demo 系列端点（`/api/v1/demo/inject|duplicate|reset|mode`）**不进冻结契约**：仅由独立演示入口 `src/runtime/demo_serve.py` 挂载，口径记录于 CL-01 方案 v2 与 demo 模块 docstring；真实入口 `serve.py` 不挂载、不改动。
3. 演示模式使用独立演示库与 MockTransport，不连接真实平台、不向真实用户发消息；reset 只清演示库。
4. 本 ADR 批准是改动契约的硬前置；`passes` 仍只由 `harness.py verify` 写入。

## 后果与级联预算（批准即知悉）

`contracts/openapi.json` 被 DS-05、IM-03、IM-04、IM-05、IM-06 的证据哈希绑定；叠加 `websocket-events.md`（QA-03）与 `app.py`（QA-02）、前端接线（IM-05/06），预期级联失效 10 任务：DS-05、DS-06、IM-03、IM-04、IM-05、IM-06、QA-02、QA-03、QA-04、DP-01。恢复顺序与人工批准点（IM-03、IM-04、QA-04、gate G4）见方案 v2 §3.3。

不变项：`serve.py`、`connectors/*`、`docker-compose.yml`、`web/package.json`、`store.py`、`message.schema.json`、`state_machine.py`、`state-machine.md`、README 与初赛提交包**零改动**；QA-04 提交清单不重生成、remote 签署不动；IM-03/04 重验沿用 2026-12-07 真机证据，不冒充重新真机收发。

## 审批留痕（据 Owner 本人声明记录，AI 未代拟批准）

```yaml
status: approved
approved_by: 廖俊健
approved_at: 2026-12-14T10:33:17+08:00
decision_ref: 2026-12-14 Owner 在对话中明确指令「批准 ADR-0003」
```

> 本签署据 Owner 本人当轮明确声明记录（沿用 QA-04 remote 签署先例）。批准范围以本 ADR「决策」四条为限；实施仍须按方案 v2 §3.3 级联预算执行，`passes` 只由 `harness.py verify` 写入。