# CL-01 演示增强方案 v2：真实管线演示 + 回执接线 + 统计面板（级联预算版）

> 状态：**v2 已按 2026-12-14 评审结论修订**；验证规则已于本轮单独提交（补规则≠通过）；ADR-0003 **Owner 已于 2026-12-14 10:33 批准**；未开工实现。
> 修订依据：2026-12-14 对照仓库真实状态的逐项核查（harness status 24/32、证据哈希绑定统计、QA-04 提交清单覆盖范围）。
> 关联任务：`CL-01`（G6 / Dev-Core / due 2026-12-15 / depends IM-06 已通过）。
> 一并处理：QA-03 遗留两缺口——①平台回执确认入口未接线；②事件载荷与设计稿不一致。
> v1→v2 主要变更：新增级联预算与恢复顺序；演示隔离改为独立入口+独立演示库（serve.py/store.py/schema 零改动）；契约增量明确走 ADR；范围按 DoD 分级；排期如实承认延期。

---

## 1. 事实基线（v2 修正）

本仓库已具备（全部经文件核实存在）：

| 能力 | 现有落点 |
|---|---|
| 真实入站管线（验签→normalize→去重→入库→广播） | `src/runtime/ingress.py` `Ingress.handle()` |
| **11 态**状态机（7 主态 + parse_failed / send_failed / dead / ignored） | `src/core/state_machine.py` ALLOWED_TRANSITIONS（v1 误写"九态"） |
| WebSocket 实时态 + 游标断线补拉 | `src/runtime/hub.py`、`web/src/api/stream.js` |
| 429/401 退避重试、换 Token（`max_attempts=5`、`retry_rejected_only=True`） | `src/runtime/serve.py:57-69` 装配 + Adapter |
| 回执确认 / 超时补偿 / 待办聚合 | `src/core/feedback.py`（confirm_ack / compensate_timeout / aggregate_todos） |
| 状态回流 / 异常恢复前端模块 | `web/src/components/StatusTimeline.vue`、`FailureCenter.vue` |
| 真实平台消息沉淀 | 钉钉 Stream / 飞书 WS 长连接（`src/runtime/clients.py`） |

事实修正与边界：

- **DP-02 不是"没规则卡住"**：规则已冻结、执行器已提交（2f5b15c），drill-1 已实测且失败（6 服务全 absent、4 条 failure 记录在案），drill-2 仅导入环境。DP-02 是"首跑失败待修复"，仍在 G5 关键路径上（CL-02 同时依赖 CL-01 与 DP-02；CL-03 经 DP-03 依赖 DP-02）。
- **企业微信仅 `.env.example` 预留，无 Adapter**：演示 UI 不得出现企微徽标或任何第三平台连通的暗示。
- 队友仓库（yf0067X，Flask）不在本仓库内，其演示效果按用户陈述对待；本方案是吸收演示思路，不是代码合并。
- QA-03 缺口②的载荷方向**须 RA 裁决**，v2 默认建议见 §2.3。

**核心设计原则（红线，v1 保留）**：模拟事件全部走真实管线——经 `Ingress.handle()` 真实 normalize/去重/入库/广播；全程「演示」标识；不伪造状态、不伪造平台连通、不混淆真实消息。**演示模式绝不连接真实平台、绝不向真实用户发消息**（v2 强化：演示回复走 MockTransport）。

---

## 2. 治理前置（P0）

### 2.1 验证规则（本轮已完成）
CL-01 原 `verification.ready=false`。本轮由 Arch/Super 补齐 15 项 `files` + 5 条 `commands`，新增受保护验证器 `.harness/scripts/check_cl01.py`（8 项量化阈值，见 §7），**单独一笔提交**。补规则≠通过；补规则阶段实测 FAIL 如实记录于 progress.md。

### 2.2 契约增量走 ADR-0003（Owner 已于 2026-12-14 批准）
G2 已冻结 `contracts/`。**往 openapi.json 新增路由也是契约变更**，不是可绕开的"增量豁免"。已起草 `docs/design/adr/0003-cl01-incremental-endpoints.md`：

- 新增两条产品路由：`POST /api/v1/messages/{messageId}/confirm`、`GET /api/v1/stats`；既有 11 条路由语义不变。
- demo 系列端点（inject/duplicate/reset/mode）**不进冻结契约**：仅演示入口挂载，文档记于本方案与 demo 模块 docstring。
- **Owner 批准 ADR 之前不得改动 `contracts/openapi.json`**。批准字段由 Owner 本人签署，AI 不得代填。

### 2.3 载荷对齐方向（RA 裁决，默认建议：设计稿向代码对齐）
QA-03 实测广播为 `{type, cursor, data:{message}}`，设计稿约定更富的载荷。两个方向的成本差异巨大：

- 改广播代码 → 牵动 app.py/outbox.py/repo.py + 前端消费方，级联面大；
- **改设计稿 `docs/design/websocket-events.md` 向实现对齐**（推荐）→ 仅 QA-03 一个任务级联（QA-03 本就在预算集内）。流水线动画所需 from/to 状态由前端从 `status_history` 推导，不需要富载荷。

RA 在文档中写入「变更记录」与「以运行时实现为准」标注；若 Owner/RA 认为富载荷是硬需求，改走另一方向并重新评估级联，不得静默切换。

### 2.4 角色与可写路径
后端 `src/`、`tests/`、`scripts/` 属 Dev-Core；前端 `web/` 属 Dev-FE；`docs/design/`、契约属 Arch；`docs/testing/` 属 QA/Super；验证规则与 progress.md 属 Arch/Super。越界先升级。

---

## 3. 级联预算（v2 新增，实现前必读）

"改动集中在演示层"在运行时层面成立，在 Harness 证据层面**不成立**。以下触点被已通过任务的证据哈希绑定，改动必然触发级联失效（先例：12-09 仅改 README 文字即级联 9 任务、状态一度 13/32）。

### 3.1 允许触碰的触点（级联已预算）

| 触点 | 绑定任务 | 用途 |
|---|---|---|
| `contracts/openapi.json` | DS-05、IM-03、IM-04、IM-05、IM-06 | +confirm/+stats（ADR 批准后） |
| `docs/design/websocket-events.md` | QA-03 | 载荷对齐（设计稿向代码） |
| `src/runtime/app.py` | QA-02 | confirm/stats 产品路由接线 |
| `web/src/App.vue`、`web/src/api/client.js`、`web/src/store/state.js`（如需） | IM-05、IM-06 | 新组件挂载与 API 封装 |

### 3.2 禁止触碰的文件（触碰即扩大级联或击穿冻结提交包）

- `src/runtime/serve.py`、`connectors/*`、`docker-compose.yml`、`web/package.json`：**被 QA-04 提交清单哈希绑定**（source 类），改动会使 check_submission 失败、迫使重开冻结的初赛清单。因此 v2 演示接线**不进 serve.py**，前端**不新增任何 npm 依赖**（图表用纯 SVG/CSS）。
- `src/core/store.py`、`contracts/message.schema.json`、`src/core/service.py`、`src/core/state_machine.py`：绑定 IM-02/QA-01 等**不在预算集内**的任务。因此**放弃 is_demo 字段方案**，演示隔离用独立演示库；状态机不加态。
- `docs/design/state-machine.md`（绑定 DS-03）、`README.md` 与 `docs/submissions/release/*`（初赛冻结）、`src/runtime/ingress.py`/`outbox.py`/`repo.py`/`transports.py`（只调用、不修改；故障钩子放演示装配层）。
- `.harness/scripts/check_feedback.py` 等既有受保护验证器：**只新建 check_cl01.py，不扩展任何旧验证器**。

### 3.3 预期失效集与恢复顺序（P3 强制执行）

预期失效（10 任务）：DS-05、DS-06、IM-03、IM-04、IM-05、IM-06、QA-02、QA-03、QA-04、DP-01。QA-01、IM-01/02、DS-01~04 不受影响。

恢复顺序（依赖拓扑）：

```
DS-05 → DS-06 → IM-03(人工) → IM-04(人工) → IM-05 → IM-06
→ QA-02 → QA-03 → QA-04(人工) → DP-01 → gate G3 → gate G4(人工) → verify CL-01
```

- 人工批准点 4 处：IM-03、IM-04、QA-04 重验与 gate G4，均须 `--human-approved-by "廖俊健"`，AI 不得代填。IM-03/04 沿用 Owner 对"证据哈希刷新类级联"的既有口径，真机证据仍为 2026-12-07 记录，**不冒充重新真机收发**。
- QA-04 重验前核对：提交清单绑定的 serve.py/Adapter/compose/package.json/DOCX/三份证据 JSON **全部未动**，check_submission 应原样通过，**不重生成清单、不动 remote 签署**。若任一被意外改动，停下升级 Owner，不得静默重开冻结包。
- 级联期间各任务首次 verify 可能因全局 validate 按设计失败：如实归档失败记录，再按序恢复（12-09 先例），不手工删改。
- QA-03 证据 JSON 只由 `--record` 显式重写，常规重验不触碰（避免哈希漂移）。

---

## 4. 后端设计（Dev-Core，全部纯标准库顶层 + FastAPI 惰性导入）

**CI 约束（QA-02 教训）**：Harness 验证解释器与 CI 无 FastAPI。新模块 `demo.py`/`demo_serve.py`/`stats.py` 顶层只 import 标准库与 src.core/src.runtime 纯模块，FastAPI/uvicorn 在函数内惰性导入；单测与演示路径脚本不 import app.py。

### 4.1 演示模式 = 独立入口 + 独立演示库（serve.py 零改动）
- 新增 `src/runtime/demo_serve.py`：`python -m src.runtime.demo_serve --port 8001`。装配 `RuntimeRepo(独立演示库 .runtime/demo.sqlite3)` + 演示专用 MockTransport + `Ingress`/`OutboxSender`（与真实模式同一套类），**不启动平台长连接、不读取真实凭据、不向真实平台发送**。
- 真实入口 `serve.py` 一字不动——"生产零侵入"从"默认关"强化为"真实模式字节级不变"。两进程可并存（真实 8000 / 演示 8001），答辩现场即时切换。
- `POST /api/v1/demo/reset` 只清空演示库；真实库永不触碰（脚本以哨兵真实库字节不变断言隔离）。

### 4.2 demo 端点（`src/runtime/demo.py`，不进冻结契约）
| 端点 | 行为 |
|---|---|
| `POST /api/v1/demo/inject` | 构造平台形状 raw payload → 真实 `ingress.handle(platform, raw)`（normalize/去重/入库/WS 广播） |
| `POST /api/v1/demo/duplicate` | 重投同一 `platform_event_id` → 真实去重分支；409 为 demo 端点自定义响应（现有 ingress duplicate 分支是"记录并原样返回"，不冒充既有事实） |
| `POST /api/v1/demo/reset` | 仅清演示库 |
| `GET /api/v1/demo/mode` | 返回演示标识，前端据此显示 DemoControls 与「演示模式」徽标 |

v1 的 seed / 定时滴答 / 故障注入面板**本轮砍掉**（第三梯队，见 §6）。故障演示复用既有离线故障套件证据（QA-02 的 429/Token/超时注入），不在演示层新造重试逻辑。

### 4.3 产品端点（进契约，ADR-0003 批准后实施）
- `src/runtime/app.py` `create_app` 内新增：
  - `POST /api/v1/messages/{messageId}/confirm`：调用 `FeedbackTracker.confirm_ack`（replied→confirmed，状态机已允许），WS 广播 `message.status_changed`；重复回执返回 duplicate、非法态返回 409，语义与核心模块一致。
  - `GET /api/v1/stats`：调用新模块 `src/runtime/stats.py`。
- `src/runtime/stats.py`（纯标准库）：从真实 store 聚合 by_platform / by_status / 闭环完成率 / 待办 / 待回执 / 异常计数 + `suggestions` 分类建议（规则式，每条带 message_id 与理由，可追踪）。
- 接线放 app.py 而非 serve.py 的原因：QA-02 本就在级联预算集内（经 IM-03/04 依赖失效），app.py 改动**零额外级联**；serve.py 被冻结清单绑定，动不得。

### 4.4 回执接线闭合 QA-03 缺口①
真实模式下「发送→回执」最后一步由 confirm 端点闭合；回执超时补偿仍由既有 worker 承担（不改）。平台侧主动查询通道仍属遗留缺口，如实保留，不冒充已接。

---

## 5. 前端设计（Dev-FE，不新增 npm 依赖）

**第一梯队（DoD 必需）**：
- `DemoControls.vue`：仅演示模式显示（探测 `/api/v1/demo/mode`）；模拟新消息 / 投递重复事件 / 清空重来；顶部「演示模式」徽标。平台徽标只有飞书蓝 / 钉钉青，**无企微**。
- `StatsPanel.vue`：接 `GET /api/v1/stats`；平台分布、状态漏斗、闭环完成率、分类建议列表；纯 SVG/CSS 图表。
- `ConversationReply.vue`（未绑定，自由改）：「确认回执」按钮接 confirm 端点，保留处理/重试语义。
- `App.vue` 挂载新组件（IM-05 级联已预算）；`state.js`/`stream.js` 尽量不动（载荷不变，无需改消费方）。

**第二梯队（时间富余才做，不写入验证规则）**：`ConversationChat.vue` 聊天式会话视图、`PipelineFlow.vue` 九步流水线动画（验签→格式转换→幂等去重→入库→实时推送→展示→处理→发送→回执；前四步取 ingress evidence，后五步取 status_history）。

**保留**：StatusTimeline / FailureCenter / WS 实时态条全部保留，答辩逐模块讲架构与边界。

---

## 6. 范围分级与双轨

| 梯队 | 内容 | 依据 |
|---|---|---|
| 一（必做） | confirm 接线 + 载荷对齐 + stats/分类建议 + 最小 demo 注入 + DemoControls/StatsPanel | CL-01 DoD 三条全部锚定于此；也是真实闭环演示的前提 |
| 二（富余做） | 聊天视图 + 流水线动画 | 感染力加分，非 DoD 明文 |
| 三（本轮砍） | seed 批量填充 / 定时滴答 / 演示层故障注入面板 | 时间不够；故障演示引用 QA-02 既有证据 |

v1"时间紧则统计面板随后"**作废**——统计是 DoD 必需项，不得排在加分项之后。

| 轨道 | 用途 | 数据来源 |
|---|---|---|
| 演示（8001，独立演示库） | CL-02 录屏、现场演示 | 合成事件（明确标识），MockTransport，不连真实平台 |
| 真实（8000，真实库） | 答辩真实闭环 + 边界处理 | 钉钉 Stream / 飞书 WS 真实沉淀（已有） |

两轨共用同一管线/状态机/WS 代码路径；演示即真实路径的受控输入。**演示通过不等于真实平台现场验收**（边界声明写入报告与验证器）。

---

## 7. 验收映射与验证器（check_cl01.py，8 项阈值）

| DoD | 达成方式 | 证据 |
|---|---|---|
| 处理统计与分类建议可追踪 | `/api/v1/stats` + StatsPanel + suggestions 带 message_id | stats 快照入证据 JSON |
| 演示路径流畅 | inject→处理→回复→confirm 全链路 + duplicate 分支 | `scripts/cl01_demo_path.py --record` 生成 steps/events |
| 反馈或状态流转有数据证据 | status_history + WS 事件 + 隔离断言 | `.harness/evidence/CL-01/demo-path.json` |

8 项阈值（任一不满足退出码 1）：
1. 交付物 7/7（demo.py / demo_serve.py / stats.py / DemoControls / StatsPanel / 路径脚本 / 报告）
2. 演示隔离 4/4（独立演示库、MockTransport、不启动平台长连接、reset 只清演示库）
3. 真实管线复用 3/3（inject 走 ingress.handle、duplicate 重投 platform_event_id、装配复用 RuntimeRepo/Ingress/OutboxSender）
4. 回执接线 4/4（confirm 调 confirm_ack + 广播、前端按钮、状态机合法/非法转移实际执行、载荷对齐标注）
5. 统计与分类 3/3（聚合维度、契约含 /stats、证据 suggestions 可追踪）
6. 演示路径证据 5/5（≥7 步覆盖七主态、duplicate 故障、cursor 单调、meta 可重跑、真实库未触碰断言）
7. 离线测试与脚本 3/3（≥8 项单测无 skip、脚本 --check 实跑退出 0、新模块顶层无 FastAPI 导入）
8. 契约增量/ADR/报告 4/4（confirm+stats 入契约且 11 条既有路由保留、ADR-0003 Owner 批准、报告 6 字段+SHA-256 绑定+边界、凭据扫描 0）

---

## 8. 排期（如实，不改历史日期）

今天 12-14，CL-01 due 12-15。v1 的 P0~P4 一天完成不成立；按 execution-plan 升级条款如实承认延期风险，**不修改 feature_list 历史 due 日期制造按期假象**。

| 阶段 | 内容 | 目标 |
|---|---|---|
| P0 | 规则单独提交（已完成）；ADR-0003 Owner 批准（已完成）；RA 载荷方向确认 | 12-14 |
| P1 | 后端：先写会失败的 tests/test_cl01_demo.py，再实现 demo/stats/confirm；脚本 --record 归档 | 12-14~15 |
| P2 | 前端第一梯队 | 12-15 |
| P3 | 联调 + 全量回归 + **§3.3 级联恢复（含 4 处人工批准）** | 12-15~16 |
| P4 | verify CL-01 → 更新 progress.md | 12-16（较 due 延约 1 天，如实记录） |

第二梯队仅在 P4 提前完成时启动。**DP-02 修复仍是 G5 关键路径**：Owner 本轮指令为修订方案并补 CL-01 规则；建议 DevOps 会话紧随其后诊断 drill-1 失败（服务全 absent，优先查 compose up 阶段日志）并完成两次演练，CL-02（12-17）两者缺一不可。

---

## 9. 风险与边界

- **级联是最大成本**：§3 预算表 + 恢复顺序 + 4 处人工批准点已显式列出；P3 不得跳过。
- **冻结提交包**：serve.py/Adapter/compose/package.json/初赛文档零改动；QA-04 重验不重生成清单。
- **不伪造**：演示事件标「演示」、MockTransport 不连真实平台、真实消息不被演示清空误删、IM-03/04 重验不冒充重新真机收发。
- **契约冻结**：仅 ADR 批准后的两条增量路由；demo 端点不进契约。
- **CI 兼容**：新模块顶层纯标准库；接口层验证用源码静态核对 + 本机带依赖冒烟（QA-02 先例），不冒充浏览器联调。
- **凭据**：演示模式不读真实凭据；密钥不入 Git/报告/日志；提交精确 git add。

## 10. 待 Owner 拍板

1. ~~ADR-0003 批准~~ **已完成**（2026-12-14 10:33 Owner 明确批准，签署见 ADR 审批留痕）。
2. 载荷对齐方向确认（默认：设计稿向代码对齐，RA 执行）。
3. 级联恢复的 4 处人工批准（IM-03/IM-04/QA-04/gate G4）安排一次性签署。
4. DP-02 演练修复的会话排期（G5 关键路径，建议紧随本任务）。