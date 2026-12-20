# PROD-20 AI 值班参谋（处置建议卡）验证报告

- 任务：PROD-20（Phase 8 / G8，**Could**，Dev-Core，human_required=false，依赖 PROD-12、PROD-13）
- 实施日期：2026-12-20
- 契约依据：`docs/design/adr/0008-ai-duty-advisor.md`（Owner 对话「继续下一步」；3 路由 / 5 schema 增量）
- 设计说明：`docs/design/ai-duty-advisor-design.md`
- 绑定验证（冻结后）：`src/runtime/advisor.py`（含 `advice`、`adoption_rate`）、
  `web/src/components/AdviceCard.vue`（含 `处置建议`）、`web/src/api/client.js`（含 `adviceMetrics`）；
  命令 `python -m unittest tests.test_prod20_advisor -v`

## 1. 交付物

| 交付物 | 说明 |
|---|---|
| `src/runtime/advisor.py` | 规则引擎（分类/紧急度/动作/草稿/待办/研判）+ `AdvisorService`（生成、四类降级、采纳、采纳率、`advisory_cards` 表）+ `clear_advice_cards` |
| `src/runtime/app.py` | 3 条 ADR-0008 增量路由：`POST /api/v1/messages/{message_id}/advice`、`POST /api/v1/advice/{advice_id}/adopt`、`GET /api/v1/ai/advice-metrics`；`create_app` 装配 `AdvisorService` |
| `src/runtime/demo.py` | 演示库 `reset()` 清空 `advice_cards`（message id 复用防旧建议挂错） |
| `contracts/openapi.json` | +3 paths（31→34）、+5 schemas（55→60）：AdviceItem / AdviceTodoItem / AdviceCard / AdviceAdoptRequest / AdviceMetrics |
| `web/src/components/AdviceCard.vue` | 「处置建议」卡：生成、分类/紧急度/来源徽标、研判、建议动作、回复草稿（采纳草稿到回复框）、待办建议（转为待办备注）、采纳率 |
| `web/src/components/ConversationReply.vue` | 挂载 AdviceCard；`applyAdviceDraft` 仅填回复框；`@todo-saved`→refresh；`@select` 上转 |
| `web/src/api/client.js` | `aiAdvice`/`adviceAdopt`/`adviceMetrics` 路由 + `adviseMessage`/`adoptAdvice`/`adviceMetrics` 方法；`expand` 支持 `{adviceId}` |
| `web/src/App.vue`、`web/src/styles.css` | `@select="selectMessage"` 接线；`.advice-*` 样式（复用令牌） |
| `tests/test_prod20_advisor.py` | 34 项离线单测（规则/服务/契约/前端接线/HTTP） |
| `docs/design/adr/0008-ai-duty-advisor.md`、`docs/design/ai-duty-advisor-design.md`、本报告 | ADR、设计、验证记录 |
| 验证规则冻结 | `feature_list.json` PROD-20 `verification.ready=true`（独立提交 `d8fd65f`） |

## 2. DoD 对照

| DoD | 结论 | 依据 |
|---|---|---|
| 选中消息生成分类/紧急度/建议动作/回复草稿/待办项，每条带 `message_id` 回链并标注 `rule`/`ai` 来源 | PASS | `AdviceCard` 生成：`category=财务报销`、`urgency=high`、3 条动作、1 条待办、`reply_draft`；`analysis/suggested_actions/reply_draft/todo_items` 全部含 `message_id`；研判 `source=ai`（或降级 `rule`）、规则侧恒 `rule`；实机 `#1` 回链可见 |
| 人工采纳草稿才进入回复框，发送仍走 `/reply` 幂等与状态机；AI 不自动发送/确认/改状态 | PASS | 点击「采纳草稿到回复框」仅 `text.value = draft`；实测采纳前后消息 `stored/1` 不变；建议卡源码不调用 `reply/confirm/process/retry`；发送仍走既有 `/reply`（未改） |
| 沿用 PROD-06 四类降级；记录建议采纳率 | PASS | 预算超限/缺密钥/超时/供应商异常四类单测 + HTTP 降级；实机切 deepseek（缺密钥）→「已降级为规则式 + 未配置密钥 + 【规则式研判】」；采纳率由 `advice_cards` 实算：1/1=100%，`adoption_rate` 0→0.5→1.0 单测 |
| 新增离线单测 ≥12 项（冻结阈值） | PASS | `tests/test_prod20_advisor.py` **34** 项通过 |
| 契约与验证规则（ADR-0008） | PASS | 34 路径 / 60 schema；3 路由受会话保护；`answer`/`adopt` 校验；`feature_list` ready=true |

## 3. 实跑结果（2026-12-20）

| 命令 | 退出码 | 结果 |
|---|---|---|
| python -m unittest tests.test_prod20_advisor -v | 0 | **34** 项通过 |
| python -m unittest discover -s tests -p "test_*.py" | 0 | **683** 用例 OK（12 跳过=MySQL 环境门） |
| python -m unittest discover -s .harness/scripts -p "test_*.py" | 0 | 43 用例 OK |
| node --test（前端 12 个纯逻辑文件） | 0 | **146/146** |
| npm run build / npm run lint（cwd=web） | 0 | 构建成功；lint 0 |
| python .harness/scripts/check_web.py | 0 | 8/8 |
| python .harness/scripts/check_cl01.py --min-steps 7 --min-test-count 8 | 0 | 8/8 |
| python .harness/scripts/check_prod_ai_provider.py | 0 | 8/8 |
| python .harness/scripts/check_prod_archive_view.py | 0 | 8/8 |
| python .harness/scripts/check_prod_desktop_notify.py | 0 | 8/8 |
| python .harness/scripts/check_enh_ui.py | 0 | 8/8（重绑后） |
| 隔离演示库 + 无头 Chrome/CDP（`.runtime/p20_browser.mjs`，临时） | 0 | **17/17**，4 张截图 |
| harness.py validate / ci | 0 | 通过 |
| harness.py verify PROD-20 | 0 | 通过并归档 `.harness/evidence/PROD-20/result.json` |

## 4. 实机 17 项（真实键鼠，隔离演示库 + MockTransport，端口 8025）

1. 真实键盘登录进入控制台；选中含「报销单发票校验失败…」的演示消息；
2. 出现「处置建议」卡；点「生成处置建议」→ 分类=财务报销 / 紧急度=高 / AI 研判（mock/fast · 0 ms）；
3. 建议动作 3 条、待办建议 1 条；卡片内 `#1` 回链与 规则 / AI 来源标注齐全；
4. 回复草稿为可直接采纳的中文草稿（`您好，已收到您关于「…」的反馈…`，不含 `【摘要】`）；
5. 点「采纳草稿到回复框」→ 回复框内容 === 草稿文本；提示「AI 不会自动发送」；
6. 采纳后消息 `status=stored / version=1` 未变（未自动发送、未确认、未改状态）；
7. 采纳率实算：`adopted=1 / generated=1 / draft_adopted=1`；
8. 点「转为待办备注」→ 既有待办 `note` 写入「跟进（财务报销·高）：…」；消息状态仍 `stored/1`；
9. 采纳待办后 `adopted=1 / draft_adopted=1 / todo_adopted=1 / adoption_rate=1`；界面显示「建议采纳率 100%（已采纳 1 / 生成 1）」；
10. 切 deepseek（缺密钥）→「重新生成」→「已降级为规则式」+「未配置密钥」+ 研判 `【规则式研判】…`；
11. 切回 mock；全程 0 条意外控制台报错（过滤首访匿名 `/auth/me` 401）。

## 5. 级联与门禁

- 失效闭包 **32** 项：DS-05、DS-06、IM-03~07、QA-02~04、ENH-01、DP-01~03、CL-01~04、PROD-06~19。
- 两轮重验（round1 诚实失败归档解锁 validate → round2 自底向上全部通过）：
  `DS-05 → IM-03 → IM-04 → PROD-06 → PROD-07 → DS-06 → PROD-08 → PROD-09 → PROD-12 → PROD-17 → PROD-18 →
  QA-02 → IM-05 → PROD-10 → PROD-11 → PROD-13 → PROD-14 → PROD-15 → PROD-16 → PROD-19 → IM-06 →
  QA-03 → QA-04 → gate G4 → IM-07 → CL-01 → DP-01 → DP-02 → CL-02 → DP-03 → CL-03 → CL-04 → ENH-01`
  （G4–G8 人工批准人：廖俊健）。
- 重闭 **G2/G3/G4/G5/G6/G7/G8**（G4 在 round2 内先于 IM-07；ENH-01 在最后）；`gate_state` G0–G8 全 `passed=true`。
- ENH-01 证据 5 键（`styles`/`app`/`reply`/`client`/`contract`）LF 重绑 + 报告「PROD-20 重验登记」
  （`regression_current` 34 路由 / 683 单测）。
- 路由数 pin 更新：31 → **34**（`test_prod14_batch.py`、`test_prod18_notifications.py`、`test_prod16_export.py` 及注释）。
- 未触碰后端发送链路/真实平台适配器；未新增前端依赖；`contracts` 变更仅 ADR-0008 批准的 3 路由 + 5 schema。

## 6. 口径声明与已知限制

- 全部离线单测 + Mock 供应商 + 隔离演示库无头 Chrome/CDP 实机；**非真实供应商效果评测、非真实平台联调、未向真实用户
  发送消息、未使用真实凭据**。
- 分类/紧急度/动作/草稿/待办为**规则式**（关键词与模板），不是语义理解；研判才可能来自模型（Mock 为 `【摘要】…`）。
- 采纳率只统计显式点击「采纳草稿」/「转为待办备注」的卡片；不代表草稿最终发送；无历史列表/批量建议。
- 「转为待办备注」复用 PROD-13 的 `PATCH /api/v1/todos/{messageId}` 写内部 note，不新建待办、不改消息状态。
- Could 其余 5 项（PROD-21~25）仍 `ready=false`，未实施；G8 的 13 项 Must 保持不变。
