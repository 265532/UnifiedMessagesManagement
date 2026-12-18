# CL-04 模拟答辩与本地兜底环境报告

- 任务：CL-04（模拟答辩与本地兜底环境，Super-Agent，human_required=true，质量门 G6，due 2026-12-20）
- 日期：2026-12-17（+08:00），约 30 分钟；两轮文本答辩
- 形式：**模拟答辩**（非赛事官方答辩）：模拟评委（defense-panel 子 Agent，只读）出题 → 答辩人（lead / Super-Agent）逐题作答 → 3 条尖锐追问复核。第一轮 15 题：架构 5、部署 5、状态流转 5；第二轮 3 条追问。评委判定：**通过（附整改项）**。
- 配套交付：[cl04-defense-qa.md](cl04-defense-qa.md)（15 题完整 Q&A 与证据索引，16010 字符）、[cl04-fallback-runbook.md](cl04-fallback-runbook.md)（本地兜底运行手册）、[cl04_fallback_probe.py](../../scripts/cl04_fallback_probe.py)（可重跑探针）。
- 证据路径：`.harness/evidence/CL-04/defense.json`（答辩结构化记录 + 文件哈希）、`.harness/evidence/CL-04/fallback-probe.json`（兜底探针实测）、`.harness/evidence/CL-04/result.json`（verify 归档）。
- 事实源：`docs/final/决赛完整文档.md`、`docs/design/architecture.md`、`docs/design/state-machine.md`、`docs/deployment/deploy-guide.md`、`contracts/` 与各任务 evidence；答辩日期与状态以 `harness.py status` 为准。

## 1. 过程与轮次

1. **第一轮（主问答，15 题）**：评委基于仓库事实源出题，覆盖 architecture / deployment / state 三域各 5 题；每题给追问、关键答题要点与 4 条证据。答辩人对每题给出回答，逐条引用仓库证据（共 36 个去重证据路径，全部真实存在）。
2. **第二轮（尖锐追问，3 条）**：评委根据回答挑出 3 个风险最大的问题（cursor 补拉、dead 运行时闭环、DP-02 旧演练），答辩人如实承认并给出整改方向。
3. **评审**：评委复核答案的事实性、证据引用与如实边界，结论为通过（附整改项）。

## 2. 覆盖

| 域 | 题号 | 主题 |
|---|---|---|
| 架构 (architecture) | ARCH-01～05 | 模块化单体与崩溃恢复；统一消息契约与 reply_contexts；幂等键两套不一致；cursor 补拉缺口；AI 降级与预算边界 |
| 部署 (deployment) | DEP-01～05 | 六服务与 6/6 健康口径；DP-02 历史演练时效；凭据链路与 env_file 暴露面；本地兜底边界；health 是进程级非业务级 |
| 状态流转 (state) | STATE-01～05 | 11 态可达性；乐观锁与 /reply 无 version；replied→confirmed 的证据链；429/401 重试与 dead 缺口；worker 只扫 replied 与超时记录累积 |

## 3. 评委结论

**通过（附整改项）**。15 题均给出了有证据的回答；对 3 条尖锐追问没有回避，承认了三处真实缺口（cursor 未过滤、dead 运行时未闭环、DP-02 为旧版本证据）。评委强调：答辩时必须按本报告的「边界与整改」口径回答，不得把「模拟通过」当作「问题已修复」。

## 4. 评委发现的缺口与整改项（如实登记，本轮不扩范围修复）

1. **断线补拉 cursor 未生效（高）**：`GET /api/v1/messages` 声明 cursor 但 `app.py` 未传给 `repo.list_messages`，repo 也只按 id DESC LIMIT 50；重连补拉拿最新 50 条并包装成 message.created。**撤回「按 cursor 补拉不丢不重」的表述**；需按 cursor 过滤并返回状态事件流，补单测后重验。
2. **dead 运行时未闭环（高）**：`MAX_SEND_RETRIES=5` 只在 core 的 `MessageService.mark_send_result`，运行时 `OutboxSender/repo.finish_send` 不累计 attempts；`/retry` 仅限 send_failed 但可无限重试。**不得宣称「重试耗尽→dead」**；需在 outbox 累计 attempts、达阈值转 dead。
3. **DP-02 演练为旧版本证据（高）**：两次演练是 12-14 的 `d2f6dd6`（WSL2，226 单测），PROD-01~06 与 ENH-01 之后未重跑；12-17 的 passed 是证据重签，不是重跑。答辩只能说「部署机制已演练，当前 HEAD 未从零重验」。
4. **health 与 6/6 口径（中）**：`/api/v1/health` 固定返回 database=ok，不执行 SQL；worker 无 healthcheck，6/6 含 worker 仅 running；MySQL/Redis 未接入但已 healthy。持续探活（DB SELECT 1、worker 心跳）尚未实现。
5. **长连接验签表述（中）**：只有 `/webhooks/{platform}` 做 verify_signature；钉钉 Stream/飞书 WS 没有逐事件验签，可信性来自 SDK App 凭证与会话。对外应说「Webhook 验签，长连接走平台凭证鉴权」。
6. **凭据暴露面（中）**：compose 的 env_file 把整个 .env 注入 api 与 worker（worker 也能看到 MYSQL_ROOT_PASSWORD）；最小权限应按服务拆分。`.env.example` 未含 AI key 名，credentials 默认读本地凭据文件，需确保只存在本机且被 gitignore。
7. **其他登记**：`contracts/schema.sql` 的 reply 幂等键与运行时 SQLite 的 (message_id, client_request_id) 不一致（应表述为语义投影，不是 DDL 逐字落地）；AI 预算/计数为进程内；async 路由内同步 urllib（8s）会占事件循环；`receipt_timeout` 可能逐轮重复累积；`/reply` 无 version（依赖单进程锁）；`displayed` 无独立入口、`parse_failed` 不落库、`dead` 仅核心单测可达。
8. **文档时效**：`docs/final/决赛完整文档.md` 仍写 35/38、G6 2/4、CL-02 待录制；README/PROJECT_CONTEXT 亦未同步 CL-02/CL-04 状态。答辩前需统一为 37/38、G6 闭合（CL-02/CL-04 已完成）并走绑定重验。

## 5. 本地兜底环境实测

- 命令：`python scripts/cl04_fallback_probe.py --out .harness/evidence/CL-04/fallback-probe.json`（可复跑：`python scripts/cl04_fallback_probe.py --out .runtime/cl04-fallback-verify.json`）。
- 实测（`.harness/evidence/CL-04/fallback-probe.json`）：自动选空闲端口 1967；`started=true`、`health_status=200`、`login_ok=true`、`me_ok=true`、`demo_mode=true`、`injected_message_id=1`、`messages_after_inject=1`、`status_after_process=processed`、`root_status=200`、`root_has_app=true`、`cleanup=true`、`ok=true`（约 1.2s）。
- 兜底口径：`demo_serve` 8001 / 独立演示库 `.runtime/cl04-fallback.sqlite3` / MockTransport / 不启动平台长连接 / 不读真实凭据；真实入口 8000 未改。演示模式只是兜底演示，**非真实平台**，不等于 MySQL 接入或纯净 Linux 部署。
- 运行手册：`docs/testing/cl04-fallback-runbook.md`（启动、健康检查、8001、切换/清理、边界）。

## 6. 人工复核

- 本报告与 `cl04-defense-qa.md` 已交付 Owner 复核；Owner 于 2026-12-17 指示「进行 CL-04 模拟答辩与本地兜底」，沿用此前确认的批准人 **廖俊健**；`verify CL-04 --human-approved-by 廖俊健` 与 `gate G6 --human-approved-by 廖俊健` 记录人工批准。
- 复核范围：模拟答辩过程与 15 题回答、三域覆盖与证据引用、兜底探针实测结果（时长/启动/登录/注入/清理）与上述如实边界。如后续要求补当前 HEAD 从零演练或修复 cursor/dead，应另立项并重新验证。

## 7. 边界

- 本模拟答辩为**文本评审**（评委为子 Agent 扮演），不是赛事官方答辩；评委的「通过」不代表所有发现已修复。
- 演示模式 ≠ 真实平台：MockTransport 模拟平台响应；不向真实企业或用户发送消息，不读取真实凭据。
- 应用运行时为 SQLite WAL，MySQL/Redis 容器已启动但**尚未切换接入**；本模拟答辩当时的口径为「AI 为 Mock 供应商离线验证，非真实供应商实测」，指 PROD-06 任务验收，历史结论不改写。**2026-12-18 补记**：另完成一次独立真实 DeepSeek 调用（隔离演示库 + 合成文本，端点级证据 `docs/testing/ai-live-probe-2026-12-18.json`），不构成平台真机闭环、容器内调用或供应商选型评测；答辩一律按分层口径回答。
- DP-02 演练早于 PROD 增量；PROD-03/05/06 与 ENH-01 的真机验证只到 Chrome 只读联调。文档与答辩口径必须如实保留这些边界。
