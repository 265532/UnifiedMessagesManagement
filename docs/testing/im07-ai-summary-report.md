# IM-07 可选增强验收报告：AI 摘要（复用 PROD-06）

- 任务：IM-07（可选第三平台或 AI 摘要，Could，G5，Dev-Connector，due 2026-12-05，human_required=false）
- 路线：**AI 摘要**；**第三平台（企业微信）未实现**，不选、不宣称。范围说明见 `docs/design/im07-ai-summary-scope.md`。
- 日期：2026-12-17；环境：Windows 本机，Python 3.12.10，Chrome headless 无关（本任务未改前端）。
- 证据路径：`.harness/evidence/IM-07/ai-summary.json`；探针 `scripts/im07_ai_summary_probe.py`；验证器 `.harness/scripts/check_im07_optional.py`。
- 结论：通过。AI 摘要成功路径、missing_key 降级、只读主闭环与指标实算均有实测证据；回归全绿，G4 已通过；不改产品代码/契约/依赖。

## 1. 范围与实现复用

IM-07 选择 AI 摘要路线，直接验收 PROD-06 已交付的能力（未改任何产品源码）：

- `POST /api/v1/messages/{messageId}/summary` 调 `AiService.summarize`，默认 `mock/fast`；
- `PUT /api/v1/ai/active` 改内存激活项，同进程立即生效；
- 四类降级：`provider_error` / `timeout` / `missing_key` / `budget_exceeded` 均回落规则式摘要（正文前 80 字），返回 `degraded=true, source=rule, error_kind`；
- 摘要只读消息，不改 `status`/`version`、不写 outbox；每次调用写入 `ai_calls`，`/api/v1/ai/metrics` 实算 calls/degraded_calls/success_rate/degrade_rate/avg_latency_ms。
- 第三平台未实现：无企业微信 Adapter、无对应凭据与真机证据，不写入任何已通过声明。

## 2. 实测（探针）

`python scripts/im07_ai_summary_probe.py --out .harness/evidence/IM-07/ai-summary.json`（隔离 demo_serve + 独立演示库 + MockTransport）：

- 注入一条钉钉演示消息（message_id=1，status=stored，version=1，outbox=0）；
- 成功摘要：HTTP 200，`degraded=false`、`source=ai`、`provider=mock`、`model=mock/fast`，summary 46 字符（【摘要】前缀）；
- 切换 `deepseek/deepseek-chat`（无 key）→ 再摘要：`degraded=true`、`source=rule`、`error_kind=missing_key`，摘要以「【规则式摘要】」开头；随后恢复 `mock/fast`；
- 只读验证：摘要前后 `status` 仍 stored、`version` 仍 1、`outbox_events` 前后均 0；`status_mid/version_mid/outbox_mid` 同样不变；
- 指标：`calls=2`、`degraded_calls=1`、`success_rate=0.5`、`degrade_rate=0.5`、`avg_latency_ms=0`（Mock 本机取整，非真实延迟）；
- provider 切换：before=mock/fast → after=deepseek/deepseek-chat → restored=mock/fast。
- 四类降级由单测 `tests/test_ai_provider.py` 覆盖：provider_error、timeout、missing_key、budget_exceeded（同时 `src/runtime/ai/service.py` 中四个 error_kind 常量核对）。

## 3. 回归与不阻塞 G4

- 产品单测 273 项、Harness 单测 33 项全部通过；主闭环自动化回归无失败（`main_loop_exit_code=0`）。
- `gate_state.json` 中 G4 passed=true；本任务为 Could（非门禁必需），不改变既有 G0–G7 结论（37/38，仅 IM-07 待验 → 通过后 38/38）。
- 未改产品代码、契约、依赖、前端；不影响任何已通过任务证据。

## 4. 证据绑定

- `ai-summary.json.sha256` 登记 `report`、`scope`、`probe` 的 LF 规范 SHA-256 并通过校验；`scope` 与 `probe` 在本文中明确引用。
- 证据文件：`.harness/evidence/IM-07/ai-summary.json`；`.harness/result.json` 由 verify 生成（`.harness/evidence/IM-07/result.json`）。
- 修复/复跑命令：`python scripts/im07_ai_summary_probe.py --out .runtime/im07-ai-summary-verify.json`（verify 命令之一；写 .runtime 不覆盖证据）。

## 5. 边界

- 演示模式（隔离演示库 + MockTransport），**不连接真实平台**；未向任何真实企业或用户发送消息。
- AI 摘要为 **Mock 供应商离线验证**，不是真实供应商实测；deepseek/doubao 仅候选登记，未申请账号、未评测、未发起真实调用。
- **第三平台（企业微信）未实现**：IM-07 选 AI 摘要路线，不宣称第三平台已支持。
- 预算 200 为进程内计数（重启归零、多实例不共享）；async 路由中同步 urllib 超时风险等 PROD-06 已登记的边界，本任务沿用其口径，不因 IM-07 通过而消失。
