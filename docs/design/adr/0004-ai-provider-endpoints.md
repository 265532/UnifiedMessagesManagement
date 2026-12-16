# ADR-0004：PROD-06 AI 供应商管理模块契约增量（四条 AI 路由）

| 项 | 内容 |
| --- | --- |
| 状态 | **已采纳（approved）**——Owner 2026-12-16 晚在对话中明确选择「批准 ADR-0004，接受级联」 |
| 日期 | 2026-12-16（起草并批准） |
| 起草 | Arch Agent（依据 PROD-06 DoD、FR-11 三条验收标准、产品化方案 P2-1） |
| 决策人 | 廖俊健（队长 / 唯一真人批准人） |
| 适用范围 | `contracts/openapi.json` 的增量路由；PROD-06 的后端接线与前端面板 |
| 关联文档 | `docs/design/ai-provider-design.md`、`docs/design/productization-optimization-plan.md` P2-1、ADR-0003（增量端点先例） |

## 背景

G2 已冻结 `contracts/`。PROD-06 DoD 要求「供应商/模型注册 + 使用人员界面快捷切换模型（运行时生效，无需重部署）」、
「AI 异常自动降级为规则式，主闭环不阻断；摘要可回溯 message_id」、
「成功率/响应时间/降级率可测量入库；密钥仅环境变量/.env，预算护栏超限降级」。

仓库现状（实施前核实）：只有 `src/runtime/stats.py` 的规则式 suggestions，**没有任何 AI 供应商抽象、
摘要能力或 AI 指标采集**。闭合 DoD 必须新增产品端点：注册表读取、激活项切换、按 message_id 生成摘要、AI 指标读取。

按 AGENTS.md 第 4/5 节与 Arch-Agent 规则，**G2 后对冻结契约的任何变更（含新增路由）都必须记录 ADR 并经审批**，
不存在「增量豁免」。ADR-0003 的 demo 端点契约外口径**不适用**于本模块：AI 路由挂在真实入口，必须进契约。

## 决策（Owner 已批准）

1. `contracts/openapi.json` **仅新增**下列四条路由；既有 13 条路由（auth/login、auth/logout、auth/me、
   messages、messages/{messageId}、process、reply、retry、confirm、todos、stats、webhooks/{platform}、health）
   的路径与语义**零改动**：

   - `GET /api/v1/ai/providers`：供应商/模型注册表 + 密钥配置存在性 + 激活模型 + 按场景默认 + 预算护栏状态；
   - `PUT /api/v1/ai/active`：切换激活供应商/模型，只改内存激活项，同进程立即生效，`restarted` 恒为 false；
   - `POST /api/v1/messages/{messageId}/summary`：按 message_id 生成摘要，异常降级为规则式；
   - `GET /api/v1/ai/metrics`：由 `ai_calls` 表实算成功率/平均响应时间/降级率。

2. 新增 8 个 schema（AiModel、AiProvider、AiBudget、AiActiveState、AiProviderList、AiActiveRequest、
   AiSummary、AiMetrics）与 `AI` tag；既有 schema 与 `info`/`security` 零改动（脚本断言核验）。
3. 四条路由全部在 `/api/v1` 下，**受会话中间件保护**（非 PUBLIC_API_PATHS），未认证返回 401。
4. **密钥红线**：密钥只从环境变量读取（`DEEPSEEK_API_KEY` / `DOUBAO_API_KEY`），注册表只登记变量名；
   接口只返回 `key_present` 布尔，绝不返回凭据值；前端代码不出现 `api_key` 字段。
5. **真实供应商边界**：DeepSeek/豆包为**候选登记**，未评测、未申请账号、未发起任何真实调用；
   离线验证用 Mock 供应商。真实供应商账号申请与选型评测**仍须 Owner 另行授权**（方案 §10.5 口径不变）。
6. `.env.example` **本轮不改**：该文件是 IM-01/DP-01 的文件证据，改动会把级联扩大到 IM-01 及其下游；
   AI 环境变量字段名改由 `docs/design/ai-provider-design.md` 登记。这是级联预算选择，不是隐瞒配置项。
7. 本 ADR 批准是改动契约的硬前置；`passes` 仍只由 `harness.py verify` 写入。

## 后果与级联预算（批准即知悉，实算非估计）

`contracts/openapi.json` 被 DS-05、IM-03、IM-04、IM-05、IM-06、CL-01 绑定；`src/runtime/app.py` 被 QA-02、CL-01 绑定；
`web/src/App.vue`、`web/src/api/client.js` 被 IM-05 绑定；`web/src/components/MessageWorkbench.vue` 被 PROD-05 绑定。

按 `depends_on` 反向图求下游闭包：**闭包 18 项，其中当前已通过 14 项失效**——
CL-01、CL-03、DP-01、DP-02、DP-03、DS-05、DS-06、IM-03、IM-04、IM-05、IM-06、QA-02、QA-03、QA-04。
其中 **4 项需人工签署**：IM-03、IM-04、QA-04、DP-02。门禁 G3/G4/G5 需重闭（G4/G5 human_approval_required=true）。

**最小级联接缝（实现路径选择，不放宽规则）**：AI 面板挂 `MessageWorkbench.vue` 而非新建 App.vue 侧栏入口；
`ai_calls` 表建在 `src/runtime/ai/service.py` 内，不动 `src/runtime/repo.py`（QA-03）与 `src/runtime/stats.py`（CL-01）；
`serve.py`/`demo_serve.py` 零改动（`create_app` 默认自建 AiService，演示入口自动获得 Mock 供应商能力）。

不变项：`connectors/*`、`docker-compose.yml`、`web/package.json`、`src/core/*`、`contracts/message.schema.json`、
`contracts/schema.sql`、`state_machine.py`、README、`.env.example` 与初赛提交包**零改动**；
QA-04 提交清单不重生成、`manifest.remote` 不重签；IM-03/04 重验沿用既有真机证据，**不冒充重新真机收发**。

## 恢复顺序

DS-05 → DS-06 → IM-03(human) → IM-04(human) → IM-05 → IM-06 → QA-02 → QA-03 → QA-04(human) →
CL-01 → CL-03 → DP-01 → DP-02(human) → DP-03 → PROD-05 → PROD-06 → gate G3/G4/G5 重闭。

## 审批留痕（据 Owner 本人声明记录，AI 未代拟批准）

```yaml
status: approved
approved_by: 廖俊健
approved_at: 2026-12-16T21:30:00+08:00
decision_ref: 2026-12-16 晚 Owner 在对话中对「是否批准 ADR-0004 契约增量并接受 14 项级联重验」明确选择「批准 ADR-0004，接受级联（推荐）」
```

> 本签署据 Owner 本人当轮明确选择记录（沿用 ADR-0003 / QA-04 remote 签署先例）。批准范围以本 ADR「决策」七条为限；
> 实施仍须按上述恢复顺序执行级联重验，人工任务的批准人不得由 AI 代填。