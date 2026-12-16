# PROD-06 AI 供应商管理模块设计（含模型快捷切换）

| 项 | 内容 |
| --- | --- |
| 任务 | PROD-06（Dev-Core，gate G7，`human_required=false`） |
| 日期 | 2026-12-16 |
| 契约依据 | ADR-0004 `docs/design/adr/0004-ai-provider-endpoints.md`（Owner 已批准） |
| 需求依据 | FR-11 三条验收标准、`docs/design/productization-optimization-plan.md` P2-1 |
| 验证规则 | `.harness/scripts/check_prod_ai_provider.py`（8 组阈值，已冻结） |

## 1. DoD 到实现的映射

| DoD 条目 | 实现位置 | 可验证信号 |
| --- | --- | --- |
| 供应商/模型注册 + 界面快捷切换（运行时生效、无需重部署） | `src/runtime/ai/registry.py`、`web/src/components/AiProviderPanel.vue` | `PUT /api/v1/ai/active` 返回 `restarted=false`，同进程下一次摘要即用新模型 |
| AI 异常自动降级为规则式，主闭环不阻断；摘要可回溯 message_id | `src/runtime/ai/service.py` | 四类故障均 `degraded=true` 且不改消息状态/版本；摘要结果携带 `message_id` |
| 成功率/响应时间/降级率可测量入库；密钥仅环境变量；预算超限降级 | `ai_calls` 表 + `Registry.budget_exceeded()` | `GET /api/v1/ai/metrics` 由表实算；接口只回 `key_present` 布尔 |

## 2. 供应商与模型注册表

注册表是**代码内常量 + 内存激活项**，不落库、不写配置文件，避免把凭据或选型结论固化进 Git。

- 供应商 3 个：`mock`（离线演示，`kind=mock`，无需密钥）、`deepseek`、`doubao`（后两者 `kind=openai_compatible`，**候选登记**）。
- 模型 4 个：`mock/fast`（`max_chars=4000`）、`mock/pro`（8000）、`deepseek/deepseek-chat`（8000）、`doubao/doubao-pro`（8000）。
- 场景默认：`SCENE_DEFAULTS = {"summary": "mock/fast"}`。默认走 Mock，保证纯净环境开箱可用、不依赖外部账号。
- 预算阈值：`BUDGET_LIMIT = 200` 次调用/进程，`Registry(budget_limit=...)` 可注入更小值用于故障注入。

**环境变量字段名登记（本模块唯一配置面）**：

| 变量名 | 用途 | 缺失时行为 |
| --- | --- | --- |
| `DEEPSEEK_API_KEY` | DeepSeek 候选供应商凭据 | `key_present=false`，界面标注「未配置密钥」，调用降级为规则式 |
| `DOUBAO_API_KEY` | 豆包候选供应商凭据 | 同上 |

按 ADR-0004 决策第 6 条，`.env.example` 本轮**不改**（它是 IM-01/DP-01 的文件证据，改动会扩大级联）；
字段名以本表为准。密钥值只允许出现在本地 `.env` 或部署环境变量中，**绝不写入 Git、报告、截图或日志**。
注册表只登记变量名，`provider_options()` 只输出 `key_present` 布尔，前端代码不出现凭据字段。

## 3. 运行时切换语义

`Registry.set_active(model_id, scene="summary")` 只改内存中的 `scene[scene]` 与 `active`：

- 未注册模型或未登记场景抛 `KeyError`，路由层转 422；供应商与模型不匹配同样 422（防止跨供应商串用）。
- 切换**不重启进程、不重部署、不改数据库 schema**，`state()` 恒返回 `restarted=false`。
- 下一次 `summarize()` 通过 `resolve("summary")` 读到新激活项，因此「切换后立即生效」是可观测事实而非声明。
- 激活项是进程内存态：进程重启回到场景默认。这是有意取舍（避免把选型写进持久层），已在面板文案中说明「运行时生效」。

## 4. 摘要与回溯口径

`POST /api/v1/messages/{messageId}/summary` 只读消息正文，返回：
`message_id`、`summary`、`degraded`、`source`（`ai`/`rule`）、`provider`、`model`、`error_kind`、`latency_ms`。

**回溯口径**：摘要结果的 `message_id` 必须等于请求的源消息 id；前端「回溯原文」按钮以该 id 触发工作台选中，
使用人员可从摘要一键回到原始消息。摘要**不改状态、不递增版本、不触发任何平台发送**，因此不属于状态机迁移，
也不进入回复闭环；未知 message_id 返回 404。

## 5. 降级矩阵（主闭环不阻断）

| `error_kind` | 触发条件 | 结果 |
| --- | --- | --- |
| `budget_exceeded` | `used >= budget_limit` | 规则式摘要，`degraded=true` |
| `missing_key` | 激活供应商 `key_present=false`，或通道抛 `KeyError` | 规则式摘要，`degraded=true` |
| `timeout` | 通道抛 `TimeoutError` | 规则式摘要，`degraded=true` |
| `provider_error` | 通道抛其他异常（HTTP 错误、不可达、响应结构异常） | 规则式摘要，`degraded=true` |

规则式兜底 `rule_based()` 取正文前 80 字并加「【规则式摘要】」前缀，纯本地计算、零网络。
四类降级都**只影响摘要本身**：消息入库、展示、处理、回复、状态回流照常，`main_loop_blocked=false`。

## 6. 指标入库与实算

`ai_calls` 表建在 `src/runtime/ai/service.py`（不动 `src/runtime/repo.py`，缩小级联）：
`id / message_id / provider / model / latency_ms / degraded / error_kind / created_at`。
每次调用无论成功或降级都写一行，耗时用 `time.monotonic()` 实测毫秒。

`GET /api/v1/ai/metrics` 由 SQL 聚合实算，不接受手填估值：

- `calls = COUNT(*)`，`degraded_calls = SUM(degraded)`；
- `success_rate = (calls - degraded_calls) / calls`；
- `degrade_rate = degraded_calls / calls`（**不做四舍五入**，保留可核对的精确比值）；
- `avg_latency_ms = AVG(latency_ms)`（保留 1 位小数）；
- `calls = 0` 时三率均为 0.0，不抛除零。

## 7. 契约增量与认证

四条路由全部挂在 `/api/v1` 下并受会话中间件保护（非 `PUBLIC_API_PATHS`），未认证返回 401：
`GET /api/v1/ai/providers`、`PUT /api/v1/ai/active`、`POST /api/v1/messages/{messageId}/summary`、`GET /api/v1/ai/metrics`。
既有 13 条路由与既有 schema、`info`、`security` 零改动；新增 8 个 schema 与 `AI` tag。
`create_app(..., ai=None)` 默认自建 `AiService(repo)`，因此 `serve.py` 与 `demo_serve.py` **零改动**即获得该能力。

## 8. 前端接线

- `web/src/ai/provider.js`：纯逻辑（模型选项扁平化、激活项文案、切换载荷校验、降级文案、故障原因文案、指标格式化），无网络调用，可用 `node --test` 离线覆盖。
- `web/src/components/AiProviderPanel.vue`：模型下拉 + 切换/生成摘要/刷新按钮，展示预算用量与超限提示、降级标签与原因、AI 调用次数与三率。
- 挂载点选 `MessageWorkbench.vue`（而非新建 App.vue 侧栏入口），把级联控制在最小闭包；消息行「摘要」按钮选定目标 message_id。
- `web/src/api/client.js` 新增四个方法，路由字符串与契约完全一致，无契约外路由。

## 9. 验证边界（如实声明）

本模块验证为**离线单测 + Mock 供应商 + 假 opener 故障注入**，**不是真实供应商实测**：

- 未申请 DeepSeek/豆包账号，未做选型评测，未发起任何真实供应商调用；
- 未向任何真实企业或真实用户做真实发送；
- 真实供应商通道的成功/HTTP 错误/超时三分支用假 opener 覆盖，只证明代码路径正确，不证明外部服务可用；
- 真实供应商账号申请与选型评测仍须 Owner 另行授权（方案 §10.5 口径不变）。

## 10. 不变项与级联

不变：`connectors/*`、`docker-compose.yml`、`web/package.json`、`src/core/*`、`contracts/message.schema.json`、
`contracts/schema.sql`、`state_machine.py`、`src/runtime/repo.py`、`src/runtime/stats.py`、`.env.example`、README、初赛提交包。
级联闭包与恢复顺序见 ADR-0004；`passes` 仍只由 `harness.py verify` 写入。