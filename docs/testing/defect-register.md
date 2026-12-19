# 产品缺陷登记台账（Defect Register）

> 建立于 2026-12-18。本文件是产品缺陷的正式登记处，**非 Harness 验收证据**，不改变任何任务 `passes`、验证规则或门禁。
> 编号规则：`DEF-xx` 为产品缺陷；跑测脚本口径差异、平台能力限制等非产品缺陷记入「关联观察项」，不占 DEF 编号。
> 首个条目 DEF-01 由 `scripts/scenario_usability_run.py`（2026-12-16 编写）boundary 阶段发现，2026-12-18 复跑确认并登记。

## DEF-01 · 合法 JSON 非对象请求体返回 500（应 422）

| 字段 | 内容 |
|---|---|
| 状态 | **已修复并复跑验证**（2026-12-18 登记、修复、复跑同日完成） |
| 严重度 | 中：已认证写端点对畸形请求返回 500 并产生服务端异常栈；无数据损坏、无认证绕过 |
| 发现载体 | `scripts/scenario_usability_run.py --phase boundary`，25/55 FAIL 全部集中于本缺陷（证据 `.runtime/scenario-20261216/boundary.json`，gitignore） |
| 影响端点 | `POST /api/v1/auth/login`、`POST /api/v1/messages/{id}/process`、`POST /api/v1/messages/{id}/reply`、`POST /api/v1/messages/{id}/confirm`、`PUT /api/v1/ai/active` |
| 触发条件 | 请求体是**合法 JSON 但非对象**：字符串 / 数组 / 数字 / null / 布尔（5 端点 × 5 类型 = 25 例） |
| 期望行为 | 422 `validation_error`（与「非法 JSON 裸字节」同级的请求体校验拒绝） |
| 实际行为 | 500 Internal Server Error |

**根因**：`src/runtime/app.py` 上述 5 个端点的请求体解析只捕获 `json.JSONDecodeError`；
`await request.json()` 对合法 JSON 非对象体解析成功并返回 `str/list/int/float/None/bool`，
随后 `body.get(...)` 抛 `AttributeError`，未被捕获，由框架转为 500。

**明确不受影响（已核查，不在本缺陷范围）**：
- `POST /api/v1/messages/{id}/retry`：设计上允许空体/非对象体（宽捕获回落 `{}`），boundary 脚本对其期望即「非对象体不崩溃」；
- `POST /webhooks/{platform}`：先验签，`ingress.handle` 对入站异常有宽捕获兜底（记 `inbound_error` 证据），不会进入 500 崩溃路径。

**修复方案**：5 个端点在 JSON 解析成功后统一增加 `isinstance(body, dict)` 校验，
非对象返回 `422 validation_error「请求体必须是 JSON 对象」`；不改变其余任何行为与既有错误文案。

**回归测试**：`tests/test_def01_non_object_body.py`（新增）：5 端点 × 5 非对象类型断言 422；
锁定「非法 JSON 仍 422」与「retry 容忍非对象体」两条既有口径不回退。

**级联影响**：`src/runtime/app.py` 被 QA-02 / CL-01 / PROD-06 的 `last_verification` SHA-256 快照绑定，
下游 QA-04 / CL-02 / CL-04 依赖传递失效；按仓库既有恢复顺序（门禁失败归档 → 绑定任务重验 → 下游重验 → 门禁重闭）处理，涉及 G4 / G6 / G7。

**验证记录（2026-12-18 实跑）**：
- 离线：`tests/test_def01_non_object_body.py` 3/3（25 非对象组合 + 5 非法 JSON + retry 容忍）；全量单测 276 OK；Harness 单测 43 OK。
- 级联：validate 如实报 QA-02/CL-01/PROD-06 哈希变化 → G4/G6/G7 失败归档 → 首轮 verify 失败并级联 QA-04/CL-02/CL-04 → validate 转绿 → 二轮 verify 三任务通过 → 下游三任务重验（人工批准人沿用既有授权口径）→ G4/G6/G7 重闭 → `ci` 0、`status` 38/38。
- 真实服务复跑（8000 重启加载修复，`--db .runtime/unified.sqlite3`）：**boundary 55/55**（25 个 DEF-01 用例全部转绿，其余 30 项无回退）；loop 27/35、ai 11/14、overview 7/7，FAIL 全部归属下方关联观察项，未修改脚本断言。
- 证据：`.runtime/scenario-20261216/{boundary,loop,ai,overview}.json`（gitignore）；服务日志 `.runtime/serve-def01.*.log`（gitignore）。

## 关联观察项（非产品缺陷，本轮不修改）

1. **loop 阶段 version 递增断言口径过简**（2026-12-19 更正脚本断言）：12-16 脚本期望 `before.version + 1`；实际 `repo.process` 对 `stored` 入站先在锁内 `stored→displayed`、再 `displayed→processed` 两跳（`src/core/store.py:167` 每跳 version+1），故 `stored` 初态实增 +2（v1→v3），`displayed` 初态 +1。乐观锁本身正常（并发同 version 恰好一个 200、过期 version 409 均通过）。脚本已改为按初始状态断言跳数（stored→+2 / displayed→+1）。
2. **ai 阶段 `source_message_id` 字段断言**（2026-12-19 更正脚本断言）：`src/runtime/ai/service.py` 实际返回 `message_id / summary / source / provider / model / error_kind / latency_ms`，无独立 `source_message_id` 字段；`message_id` 本身可回溯，摘要只读、指标实算均正常。脚本已移除不存在的 `source_message_id` 期望，改为校验 `source` 与 `degraded` 自洽（`rule`/`ai`）且 `provider/model/summary` 非空。
3. **钉钉群回执能力限制**：钉钉群回复不产生回执键、无法主动查询回执，`confirm` 需 `receipt.ok=True` 故群聊链路无法经此路径 confirmed。见 `docs/testing/2026-12-18-真实平台实战联调记录.md` 的既有局限记录；loop 复跑若命中钉钉群入站，相关断言 FAIL 属平台能力边界，非产品缺陷。
4. **钉钉群回复的会话时效（2026-12-18 复跑新观察）**：#14（13:50 入站的钉钉群 @）20:50 回复时平台拒绝 `errcode=300001 errmsg=session 不存在`，产品正确转 `send_failed` 并保留 retry 入口。钉钉群出站依赖入站携带的 sessionWebhook，存在平台侧有效期；过期入站的群回复会被拒绝，retry 复用同一过期会话无法恢复，需新入站刷新会话。单聊走机器人 API 不受影响（#13 同时段全链路 confirmed）。属平台时效边界，非产品缺陷；值班场景应在会话有效期内处理群入站。

### 2026-12-19 观察项 1/2 断言口径更正复验

- 改动范围：`scripts/scenario_usability_run.py` 仅两处断言口径更正（loop `version` 按初始状态跳数断言；ai 摘要按实际契约字段断言），未改产品代码、契约、验证规则、阈值与任何任务 `passes`；本文件观察项 1/2 同步更正。
- 隔离复跑（`serve --no-ingress` + 隔离副本库 `.runtime/recheck-assert.sqlite3`：主库 20 条备份后仅将 #20/#19/#18 重置为 `stored/v1` 并清其历史；**未连真实平台、未真实发送**）：boundary **55/55**、loop **14/17**（3 项 FAIL 均为「真实发送未授权，跳过」，属未授权预期；3 条链路并发 `[200,409]`、processed、`version` 按跳数 +2、过期 version 409 共 14 项全过）、ai **14/14**（`source=ai/degraded=false/provider=mock/model=mock/pro` 自洽断言全过，激活项恢复 `mock/fast`）、overview **7/7**。
- 证据：`.runtime/scenario-20261216/{boundary,loop,ai,overview}.json`（隔离库结果，gitignore）；上一版真实主库复核证据备份于 `.runtime/scenario-20261216.bak-20261219/`。主库未修改；本更正非 Harness 验收证据。上述结果在 `5aa03b5`（MySQL 8.0 迁移，默认 SQLite 后端）之后再次复核一致（`/api/v1/health` 返回 `database_backend=sqlite`）。
- 含真实发送的完整 loop 复跑仍须 Owner 在客户端新触发入站并另行明确批准 `--allow-send`。