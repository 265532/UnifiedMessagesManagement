# IM-07 可选增强范围说明：选择「AI 摘要」路线

- 任务：IM-07「可选第三平台或 AI 摘要」（Could，G5，Dev-Connector，depends_on IM-06，human_required=false）
- 决策（2026-12-17，Super/答辩收尾）：**选择 AI 摘要路线**；**不实现第三平台**（企业微信 Adapter 未实现，不在本次范围，不对外宣称已支持）。理由：PROD-06 已实现 AI 摘要服务、四类降级与供应商切换，是现成且可验证的能力；第三平台需要新的 Adapter、凭据与真机证据，超出可选任务的剩余窗口。
- 范围（复用既有实现，不改产品代码）：
  - AI 摘要端点 `POST /api/v1/messages/{messageId}/summary` 与 `ai_calls` 指标；
  - 供应商/模型注册与运行时 `PUT /api/v1/ai/active` 切换；
  - 四类降级：provider_error / timeout / missing_key / budget_exceeded → 规则式摘要；
  - 摘要只读消息（不改 status/version、不触发 outbox 发送），不阻断主闭环。
- 明确不做：不实现企业微信/第三平台 Adapter；不申请或调用真实供应商；不改 API 契约（沿用 ADR-0004 四条 AI 路由）、不改数据库结构（ai_calls 为运行时增量表）；不改前端。
- 交付物与验证：
  - 探针 `scripts/im07_ai_summary_probe.py`（演示模式，独立演示库 + MockTransport）实跑成功摘要、missing_key 降级、只读前后对比与 metrics；
  - 证据 `.harness/evidence/IM-07/ai-summary.json`；报告 `docs/testing/im07-ai-summary-report.md`；
  - 验证器 `.harness/scripts/check_im07_optional.py`（8 项阈值，--min-cases 4）。
- 边界：演示模式不连接真实平台；AI 摘要为 Mock 供应商离线验证，不是真实供应商实测；deepseek/doubao 仅候选登记；本任务为可选验收，未新增平台事实，不改变 PROD-06 的边界与既有证据。
