# PROD-06 AI 供应商管理模块验证报告

- 命令：`python -m unittest discover -s tests -p "test_ai_provider.py"`、`node --test web/src/ai/provider.test.js`；另有 validate / scan-secrets / 产品全量单测 / Harness 单测，逐条退出码见证据 JSON `commands`。
- 退出码：证据登记的 6 条命令全部 0；`check_prod_ai_provider` 结果见文末。
- 用例数：后端 25 个 `unittest` 用例（阈值 >= 8）、前端 14 个 `node --test` 用例（阈值 >= 8）全部通过；产品全量单测 273 项、Harness 单测 33 项同轮绿。
- 环境：本机 Windows / Python 3.12.10（与 `python:3.12-slim` 部署镜像对齐）/ Node v25.8.2；全程离线，未启动真实供应商连接、未连平台。
- 证据路径：`.harness/evidence/PROD-06/ai-provider.json`（本文件登记其 SHA-256）；设计文档、ADR-0004、`src/runtime/ai/registry.py`、`src/runtime/ai/service.py`、`AiProviderPanel.vue`、`web/src/ai/provider.js`、`tests/test_ai_provider.py`、`web/src/ai/provider.test.js` 八份交付物的 SHA-256 均登记于证据 JSON。
- 阈值：`.harness/scripts/check_prod_ai_provider.py` 8 组量化阈值（交付物 / 契约增量合规 / 供应商注册与运行时切换 / 摘要可回溯 / 异常降级不阻断 / 指标入库与预算护栏 / 离线单测 / 证据绑定与红线）。

## 实测结果

| 项 | 实测 |
| --- | --- |
| 供应商 / 模型 | 3 个供应商（mock / deepseek / doubao）、4 个模型（mock/fast、mock/pro、deepseek-chat、doubao-pro） |
| 运行时切换 | `mock/fast` → `mock/pro`，`restarted=false`，下一次摘要即用新模型（同进程生效，未重启未重部署） |
| 摘要回溯 | 6 个场景的 `message_id` 与 `source_message_id` 逐一相等，前端可一键回溯原文 |
| 故障注入 | `provider_error` / `timeout` / `missing_key` / `budget_exceeded` 四类均 `degraded=true`，且摘要前后消息 `status` 与 `version` 不变 |
| 主闭环不阻断 | 每个降级场景后实跑 `process` + `accept_reply`，均推进到 `processed` → `replying` 并生成 outbox，`main_loop_blocked=false` |
| 指标实算 | `ai_calls` 表 6 行：`calls=6`、`degraded_calls=4`、`success_rate=0.3333333333333333`、`degrade_rate=0.6666666666666666`（= 4/6，未四舍五入）、`avg_latency_ms=0.0` |

`avg_latency_ms=0.0` 是实测值而非估值：Mock 供应商为纯本地字符串计算，单次耗时不足 1 毫秒，`int(ms)` 取整为 0。
真实供应商的响应时间未测量，因为未发起任何真实调用。

`budget_exceeded` 场景把**产品**预算阈值压到已用量以触发护栏分支，属故障注入手段；
验证器的 8 组阈值、用例数下限与故障类别数**未做任何下调**。

## 口径声明

本次验收是**离线单测 + Mock 供应商 + 假 client 故障注入**，**不是真实供应商实测**：

- DeepSeek / 豆包为**候选登记**，未申请账号、未做选型评测、未发起任何真实供应商调用；
- **未做真实发送**，未向任何真实企业或真实用户发消息，未读取任何平台凭据；
- 真实供应商通道的成功 / HTTP 错误 / 超时三分支用假 opener 覆盖，只证明代码路径正确，不证明外部服务可用；
- 密钥只从环境变量读取（`DEEPSEEK_API_KEY` / `DOUBAO_API_KEY`），接口只返回 `key_present` 布尔，前端代码不出现凭据字段；
- 真实供应商账号申请与选型评测仍须 Owner 另行授权；真机浏览器里的下拉切换、摘要回溯与预算提示体验仍需人工复核，不得以本报告的 8/8 通过替代该项。

## 契约增量与级联重验

四条 AI 路由按 **ADR-0004**（Owner 2026-12-16 批准）增量写入 `contracts/openapi.json`：13 → 17 条路由，
既有 13 条路径与既有 schema、`info`、`security` 零改动。按治理如实归档失败记录后，
`depends_on` 反向闭包中 14 项已通过任务失效并按依赖顺序重验：

DS-05 → DS-06 → IM-03(人工) → IM-04(人工) → IM-05 → IM-06 → QA-02 → QA-03 → QA-04(人工) →
CL-01 → DP-01 → DP-02(人工) → DP-03 → CL-03 → PROD-05 → PROD-06。

IM-03 / IM-04 沿用既有真机收发证据，**不冒充重新真机收发**；DP-02 沿用既有两次部署演练记录，**未重跑演练**；
QA-04 提交清单不重生成、`manifest.remote` 不重签。PROD-05 因组件挂载 AI 面板而重新绑定哈希，
归档逻辑零改动、四个场景命中数与首轮一致。人工批准人据 Owner 本轮明确授权记录为「廖俊健」，AI 未代拟批准。

证据 JSON SHA-256：d081e041986b8ad6cb611a04da2af308843ee2aa340798058ba77ecb6427b035

2026-12-19 MySQL 运行时切换（ADR-0006）复绑：`src/runtime/ai/service.py` 的 `ai_calls` 建表与 `created_at` 改为 SQLite/MySQL 双后端同构（执行语义不变），`python -m unittest discover -s tests -p "test_ai_provider.py"` 25 项复跑通过、`node --test web/src/ai/provider.test.js` 14 项通过；仅重绑证据 JSON 中 service SHA-256 并追加边界说明，原 Mock 供应商场景与指标证据未改。人工批准人口径同 ADR-0006。

验证器实跑：`python .harness/scripts/check_prod_ai_provider.py` 退出码 0，8/8 项通过。

## UI 降噪 P0 重验登记（2026-12-19）

依据已批准设计文档 docs/design/ui/ui-optimization-plan.md 实施 P0（令牌重映射 + 文案净化 + 时间格式化），交付物字节变化，按 LF 规范化重算 SHA-256 并重绑定本证据。功能断言与阈值未改动。

| 命令 | 退出码 | 结果 |
|---|---|---|
| node --test（time/prefs/filter/desktop/provider 5 文件） | 0 | 56/56 通过 |
| npm run build | 0 | 构建成功 |
| python -m unittest discover -s tests -p "test_*.py" | 0 | 304 用例，0 失败（test_web_state 空态断言随批准文案更新为「暂无待处理消息」） |
