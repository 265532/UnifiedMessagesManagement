# PROD-25 跨平台同事件合并（统一事件）验证报告

- 任务：PROD-25（Phase 8 / G8，**Could**，Dev-Core，human_required=false，依赖 PROD-08）
- 实施日期：2026-12-20
- 契约依据：`docs/design/adr/0013-cross-platform-event-merge.md`（Owner 对话「继续」；6 路径 / 10 schema / event 三侧表）
- 设计说明：`docs/design/cross-platform-event-merge-design.md`
- 绑定验证（冻结后）：`src/runtime/events.py`（含 `event`、`message_id`）、
  `web/src/components/EventCenter.vue`（含 `统一事件`）；命令 `python -m unittest tests.test_prod25_events -v`

## 1. 交付物

| 交付物 | 说明 |
|---|---|
| `src/runtime/events.py` | `normalize_content` / `similarity` / `find_clusters` + `EventStore`（list / scan / merge / split / process / undo / get_event）+ `event_groups` / `event_members` / `event_ops` 三表（SQLite/MySQL 双 DDL）+ `clear_events` |
| `src/runtime/app.py` | 6 条 ADR-0013 路径：`GET /api/v1/events`、`POST /api/v1/events/scan`、`POST /api/v1/events/merge`、`POST /api/v1/events/undo`、`POST /api/v1/events/{eventId}/split`、`POST /api/v1/events/{eventId}/process`；装配 `EventStore` |
| `src/runtime/demo.py` | 演示库 reset 清空 event 三表 |
| `contracts/openapi.json` | +6 paths（44→50）、+10 schemas（83→93）、新 tag `Events` |
| `web/src/components/EventCenter.vue` | 「统一事件」视图：时间窗+扫描、未归组勾选+手动合并、事件/成员（`#message_id` 回链）、联动处理结果、拆分移出、撤销上一步 |
| `web/src/api/client.js` | events 系列 6 路由 / 6 方法（`{eventId}` 展开） |
| `web/src/App.vue` | 第 12 视图 `EVENT_VIEW`「统一事件」（rail「自动化」组：规则自动化 → 问消息 → 统一事件 →（演示）可靠性演练）；`<EventCenter @select>`；Alt+1..8 不变 |
| `web/src/styles.css` | `.event-*` 样式（复用令牌） |
| `tests/test_prod25_events.py` | **34** 项离线单测（归一化/聚类 4 / EventStore 20 / 契约前端 6 / HTTP 5，含 source 红线） |
| `docs/design/adr/0013-cross-platform-event-merge.md`、`docs/design/cross-platform-event-merge-design.md`、本报告 | ADR、设计、验证记录 |
| 验证规则冻结 | `feature_list.json` PROD-25 `verification.ready=true`（独立提交 `a0d9039`） |

## 2. DoD 对照

| DoD | 结论 | 依据 |
|---|---|---|
| 内容归一化 + 时间窗识别近似重复，聚合为统一事件并保留来源 | PASS | 实机扫描 7 条未归组 → 新建 2 个 `自动聚合` 统一事件（报销 ×2：`#1` 飞书 + `#2` 钉钉；打印机 ×2：`#4` 钉钉 + `#5` 飞书）；48h 前的 `#3`（超 24h 窗）与无关消息留在未归组（3 条）；成员保留 `message_id`+平台+状态+摘要 |
| 处理一次联动关联消息；支持手动合并/拆分与撤销；契约增量须另走 ADR | PASS | 联动处理（手动事件 2 条 stored→processed；打印机事件 1 条 processed + 1 条 `replied` 跳过未改）；手动合并 `#3`+`#6` 成第 3 个事件；拆分移出 `#3` → 剩余 <2 自动解散；撤销 split → 恢复手动事件；再撤销 merge → 回到 2 个自动事件；再撤销 scan → 0 事件；成员 `#id` 回链原文；ADR-0013 已登记（6 路径 / 10 schema / 3 侧表） |
| 新增离线单测 ≥12 项（冻结阈值） | PASS | `tests/test_prod25_events.py` **34** 项通过 |
| 契约与验证规则（ADR-0013） | PASS | 50 路径 / 93 schema；6 路由受会话保护；422/404 校验；`feature_list` ready=true |

## 3. 实跑结果（2026-12-20）

| 命令 | 退出码 | 结果 |
|---|---|---|
| python -m unittest tests.test_prod25_events -v | 0 | **34** 项通过 |
| python -m unittest discover -s tests -p "test_*.py" | 0 | **857** 用例 OK（12 跳过=MySQL 环境门） |
| python -m unittest discover -s .harness/scripts -p "test_*.py" | 0 | 43 用例 OK |
| node --test（前端 12 个纯逻辑文件） | 0 | **146/146** |
| npm run build / npm run lint（cwd=web） | 0 | 构建成功；lint 0 |
| python .harness/scripts/check_web.py | 0 | 8/8 |
| python .harness/scripts/check_cl01.py --min-steps 7 --min-test-count 8 | 0 | 8/8 |
| python .harness/scripts/check_prod_archive_view.py | 0 | 8/8 |
| python .harness/scripts/check_prod_ai_provider.py | 0 | 8/8 |
| python .harness/scripts/check_prod_desktop_notify.py | 0 | 8/8 |
| python .harness/scripts/check_enh_ui.py | 0 | 8/8（重绑后） |
| 隔离演示库 + 无头 Chrome/CDP（`.runtime/p25_browser.mjs`，临时） | 0 | **20/20**，8 张截图 |
| harness.py validate / ci | 0 | 通过 |
| harness.py verify PROD-25 | 0 | 通过并归档 `.harness/evidence/PROD-25/result.json` |

## 4. 实机 20 项（真实键鼠，隔离演示库，端口 8030）

1. 真实键盘登录；rail 出现「统一事件」（自动化组，演示模式 12 入口）；
2. 打开「统一事件」页：声明内容归一化+时间窗、合/拆/撤销、只做合法联动且不自动回复/不自动确认；初始 0 事件 / 7 未归组；
3. 点「扫描近似重复」→ 扫描 7 条、新建 2 个统一事件（自动聚合·跨平台·报销单/打印机）；48h 前的 `#3` 留在未归组（3 条）；
4. 勾选 `#3`+`#6` + 标题「手动：发票与例会」→「合并所选」→ 第 3 个统一事件（手动合并·自定义标题·2 条来源）；
5. 联动处理手动事件 → 已处理 2 条（`#3`、`#6`）、跳过 0；
6. 联动处理打印机事件 → 已处理 1 条（`#4`）+ 跳过 1 条（`#5` 已发送（待回执），未改动）；状态复核 `id3/id4/id6=processed`、`id5=replied`、`id7=stored`；
7. 拆分移出 `#3` → 手动事件剩余不足 2 条自动解散（2 个事件、`#3` 回到未归组）；
8. 撤销上一步（split）→ 恢复被解散的手动事件（3 个事件、2 条来源）；
9. 再撤销（merge）→ 手动事件消失（2 个自动事件）；再撤销（scan）→ 全部移除（0 事件、7 未归组）；
10. 扫描后点成员 `#1` → 回消息值班台并选中原文；仅联动处理改了可处理成员，`#5`/`#7` 未被结构操作改动；0 条意外控制台报错。

## 5. 级联与门禁

- 失效闭包 **37** 项（SEED 15：CL-01、DS-05、ENH-01、IM-03、IM-04、IM-05、IM-06、PROD-06、PROD-07、PROD-08、
  PROD-12、PROD-14、PROD-20、PROD-21、QA-02；含 PROD-23、PROD-24 下游）。
- 两轮重验（round1 诚实失败归档解锁 validate → round2 全过）；round2 顺序：
  `DS-05 → IM-03 → IM-04 → PROD-06 → PROD-07 → DS-06 → PROD-08 → PROD-09 → PROD-12 → PROD-17 → PROD-18 → PROD-22 →
  QA-02 → IM-05 → PROD-10 → PROD-11 → PROD-13 → PROD-14 → PROD-15 → PROD-16 → PROD-19 → PROD-20 → PROD-21 → PROD-23 →
  PROD-24 → IM-06 → QA-03 → QA-04 → gate G4 → IM-07 → CL-01 → DP-01 → DP-02 → CL-02 → DP-03 → CL-03 → CL-04 → ENH-01`
  （G4–G8 人工批准人：廖俊健）。
- 重闭 **G2/G3/G4/G5/G6/G7/G8**；G8=**19/19**（13 Must + PROD-20/21/22/23/24/25）。
- ENH-01 3 键（`styles`/`app`/`client`）LF 重绑 + 「PROD-25 重验登记」（`regression_current` **50 路由 / 857 单测**）。
- 路由/schema pin 更新：44→**50**、83→**93**（test_prod14/16/18/20/21/22/23/24）；`test_prod22_sandbox` 的 views 断言同步
  （`demoMode && views.length > 11`）；同时把 test_prod23/24 的只读快照 helper 修正为显式列元组（此前取到的是列名，属弱断言）。
- 未触碰后端发送链路/真实平台适配器/真实入口；未新增前端依赖。

## 6. 口径声明与已知限制

- 全部离线单测 + TestClient + 隔离演示库无头 Chrome/CDP 实机；不是真实平台联调；未向真实用户发送消息、未用真实凭据。
- 相似度是启发式：归一化（去【演示】/小写/去标点空白）+ 相等/互相包含 → 1.0，否则 SequenceMatcher ≥ 0.8；不是语义理解；
  同平台消息不自动聚合（手动合并可）；已归组的消息不再参与扫描。
- 时间窗按 `occurred_at` 解析为 UTC 时刻差 ≤ `window_hours`（默认 24，1..168）；标题取首条正文前 40 字；未做标题编辑/事件删除。
- 撤销只回退最近一次**结构操作**（scan/merge/split，LIFO）；**不回退联动处理造成的消息状态**（状态机无反向边）；
  无自动过期/清理（demo.reset 清空）。
- 联动处理只把 `stored`/`displayed` 成员合法推进到 `processed`；其他状态跳过并如实返回 `skipped`；**不自动回复、不自动确认**。
- UI 未归组区展示 `listMessages` 第一页（50 条）；`scan` 覆盖全部消息；事件成员展示全部；未做分页。
- 未加新审计动作；结构操作历史在 `event_ops`（可撤销）；未改 `UnifiedMessage` 契约/状态机/WS/outbox。
