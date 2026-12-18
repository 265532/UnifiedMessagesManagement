# CL-04 模拟答辩 Q&A 手册

- 项目：UnifiedMessagesManagement（统一消息管理）· 赛题 A · 决赛模拟答辩
- 答辩日期：2026-12-17（+08:00）；形式：文本模拟答辩（评委会子 Agent 出题 → 答辩人作答 → 3 条尖锐追问）
- 评委：defense-panel（模拟评委子 Agent）；答辩人：lead（Super-Agent）；记录：lead
- 规模：15 题（架构 5 / 部署 5 / 状态流转 5）+ 3 条追问；每题附证据；如实边界与整改项见 `docs/testing/cl04-simulated-defense-report.md`。
- 说明：这是模拟答辩，不是赛事官方答辩；评委由子 Agent 扮演。回答以仓库事实源为准，**不夸大**：演示模式 ≠ 真实平台、SQLite 未切换 MySQL/Redis、PROD-06 任务验收为 Mock 离线验证（2026-12-18 另有一次独立真实供应商接入，见补记）、DP-02 演练早于 PROD 增量。本手册保留已发现缺口并给出如实口径。

## 一、架构类（architecture，5 题）

### ARCH-01 · 架构

**问题**：api 进程里同时跑 FastAPI、钉钉 Stream、飞书 WS、WebSocket hub 和回复发送线程，另起的 worker 却只做回执补偿。为什么选模块化单体而不是微服务？api 重启时遗留的 replying 怎么恢复，如何证明不会重复发到平台？

**评委追问**：recover_interrupted 把 replying 一律转 send_failed、用户再点重试即可重发；如果平台其实已经收到第一次发送，这个重试会不会造成重复消息？你们靠什么避免？

**回答**：我们选的是模块化单体：FastAPI、钉钉 Stream、飞书 WS、内存 EventHub 与发送线程都在 api 进程，worker 独立进程只扫 replied 做回执/超时补偿。平台差异由 connectors Adapter 隔离，core 不依赖平台（ADR-0001）。serve.py 启动时 recover_interrupted 把遗留 replying 转 send_failed；请求内异常由 OutboxSender 捕获后落 send_failed；只有平台明确拒绝（401/403/429）才在 Adapter 内换 token / 退避，最多 5 次。必须承认：崩溃后人工重试是 at-least-once 而不是 exactly-once，没有跨进程锁，多实例不成立。

**证据**：`src/runtime/serve.py`、`src/runtime/worker.py`、`src/runtime/app.py`、`src/runtime/repo.py`

### ARCH-02 · 架构

**问题**：统一消息契约到底统一了哪些字段？拿一条钉钉群消息和一条飞书群消息，说明它们如何进入同一张 messages 表。reply_contexts 里的 sessionWebhook / senderStaffId 等平台私有字段为什么不进契约——这是不是说明「统一」只统一了展示层？

**评委追问**：如果 Adapter 字段缺失（例如钉钉单聊没有 senderStaffId、群消息没有 sessionWebhook），在哪一层失败关闭？会留下什么可见证据？

**回答**：契约 contracts/message.schema.json 规定 10 个必需字段且 additionalProperties=false（message_type 取 text|file|todo，status 11 态）；平台 raw 先经 Adapter.normalize，再由 core.mapping 组装并 validate_message。统一的是消息语义而非通道：钉钉 sessionWebhook/senderStaffId、飞书 chat_id/reply message_id 等回复定位信息存在 reply_contexts（运行时 SQLite 表，不在冻结 schema.sql 的 7 表内），由 outbox + Adapter.build_send_payload 还原到三种发送通道。缺字段时失败关闭：入站缺关键字段 Adapter 抛错→Ingress 记 inbound_parse_failed、不落库；回复缺上下文→_outbound 抛 ValueError→send_failed。

**证据**：`contracts/message.schema.json`、`src/core/mapping.py`、`src/runtime/outbox.py`、`src/runtime/ingress.py`

### ARCH-03 · 架构

**问题**：入站重复和回复重复分别靠什么唯一键挡住？请说明并发/重放时的实际返回。运行时 outbox_events 的幂等键是 (message_id, client_request_id)，而冻结的 schema.sql 写的是 (platform, conversation_id, client_request_id)——两套为什么不一样？

**评委追问**：同一个 client_request_id 换一条 message 提交会被放行，这算幂等漏洞吗？第一次回复已成功后客户端超时重发，收到的是原结果还是 409？这算不算接口幂等？

**回答**：入站：messages 上 UNIQUE(platform, platform_event_id)，store.insert_inbound 捕获 IntegrityError 返回 duplicate、不新增不广播；/webhooks 路径 409，长连接路径记录 duplicate 并 ACK。回复：outbox_events 上 UNIQUE(message_id, client_request_id)，重复插入抛 DuplicateReply→409；由于首条已推进 version，重放也会先撞 VersionConflict→409。它是不重复发送的去重幂等，不是返回原 202 的可重放幂等。必须承认：contracts/schema.sql 写的是 (platform, conversation_id, client_request_id)，与运行时 (message_id, client_request_id) 不一致，SQLite 不是 DDL 逐字落地；同一 client_request_id 换 message 会放行。多实例下只有 SQL 条件更新，无分布式保证。

**证据**：`src/core/store.py`、`src/runtime/app.py`、`src/runtime/repo.py`、`contracts/schema.sql`

### ARCH-04 · 架构

**问题**：请沿着前端 stream.js 的断线重连走到 GET /api/v1/messages?cursor=：断线期间新增 60 条消息，或只有消息状态变化而没有新消息，重连后究竟能补回什么？「按 cursor 补拉，保证不丢不重」这句话现在站得住吗？

**评委追问**：后端 list_messages 收了 cursor 参数后在 SQL 里过滤了吗？补拉把列表项统一包装成 message.created，缺少 from_status/to_status 对页面时间线有什么影响？

**回答**：这道题击中了实现缺口：stream.js 会把 last cursor 传给 GET /api/v1/messages?cursor=，但 app.py 的 list_messages 虽然声明了 cursor 参数，调用 repo.list_messages 时并没有传入，repo 查询也没有 cursor 条件，只按 id DESC LIMIT（默认 50）取最新窗口。重连补拉拿到的是最新 N 条消息而非 cursor 之后的事件流，列表项还统一包装为 message.created，缺 from_status/to_status；点选后靠详情接口补 status_history。更严重的是回填结构也不匹配：stream.js 的 backfill 生成 {cursor, type:'message.created', data:item}，而 App.vue 的 upsertFromEvent 只认 event.data.message，因此最新 50 条内的回填也不会被 upsert（轮询同理），重连后需手动 refresh 才能看到变化。列表项还缺 from_status/to_status，点选后靠详情接口补 status_history。因此「按 cursor 补拉，保证不丢不重」现在站不住，只能证明前端有去重。整改需服务端按 cursor 过滤并按状态历史升序返回、统一回填结构，答辩口径应撤回该承诺。

**证据**：`web/src/api/stream.js`、`src/runtime/app.py`、`src/runtime/repo.py`、`docs/design/websocket-events.md`

### ARCH-05 · 架构

**问题**：AI 摘要的「四类故障自动降级、主闭环不阻断」怎么证明？请说明一次 missing_key 或超时请求的返回字段和副作用；预算 200 次在进程重启/多实例下还成立吗？deepseek/doubao 现在是已接入还是候选登记？

**评委追问**：真实供应商调用用 urllib 同步等最多 8 秒，却放在 async def 路由里——这 8 秒会阻塞整个事件循环吗？「主闭环不阻断」是指消息状态不被改，还是其他请求也不被拖慢？

**回答**：3 供应商 4 模型，默认 mock/fast（OpenAI-compatible + 环境变量 key）。**2026-12-18 补记**：DeepSeek `deepseek-chat` 已完成一次真实 HTTP 调用（端点级探针实测 `source=ai`、`degraded=false`、610 ms），所用服务、调用方式、Bearer 凭据来源与集成位置见决赛文档 §6；豆包仍为候选登记，并在同次探针中作 `missing_key` 降级对照。注意 PROD-06 的**任务验收**仍是离线单测 + Mock 供应商，这条历史结论不改写；真实调用是新增的独立接入事实，载体为隔离 demo_serve（独立演示库 + MockTransport）、消息为合成文本，不是平台真机闭环。missing_key / timeout / provider_error / budget_exceeded 四类都会 degraded=true 并回规则式摘要（正文前 80 字），响应带 message_id、degraded、source、provider、model、error_kind、latency_ms；只读消息，不改 status/version，不触发发送，每次调用（含降级）写 ai_calls；metrics 由 SQL 聚合。风险如实说：BUDGET_LIMIT=200 是进程内计数，重启归零、多实例不共享；async 路由里同步 urllib 最长 8 秒会占住事件循环，所以「主闭环不阻断」只证明摘要失败不改消息状态与主流程，不能证明不拖慢其他请求；尚未做多供应商评测与容器内真实调用。

**证据**：`src/runtime/ai/service.py`、`src/runtime/ai/registry.py`、`src/runtime/ai/transport.py`、`docs/design/ai-provider-design.md`、`docs/testing/2026-12-18-AI真实供应商接入记录.md`、`docs/testing/ai-live-probe-2026-12-18.json`

## 二、部署类（deployment，5 题）

### DEP-01 · 部署

**问题**：docker compose 里六个服务，真正干活的只有 web/api/worker/nginx，mysql、redis 随包启动却没有被应用使用；同时 api 还要 depends_on 它们 healthy。请说明六个服务各自职责，以及你们说的「六服务 6/6 健康」到底怎么算出来的？

**评委追问**：worker 在 compose 中没有 healthcheck；如果 worker 进程卡死但容器仍在 running，它还会被算作 healthy 吗？删掉 mysql/redis 后这个 compose 还能不能起来？

**回答**：六服务：web 静态站、api（FastAPI + 钉钉 Stream + 飞书 WS + 发送线程）、worker（15s 回执补偿）、mysql、redis、nginx（80：/api、/ws→api，其余→web）。api 依赖 mysql/redis healthy，worker 依赖 api/mysql/redis，nginx 依赖 web/api。必须说清「6/6」口径：deploy_health_check.py 的 REQUIRED_HEALTHY 只有 api/mysql/redis/nginx；web 有健康检查，worker 没有 healthcheck，只按 state=running 且非 required 记 ok。所以不是六个服务都有应用级探针。mysql/redis 只是容器 healthy，应用数据仍是 api-data 卷 SQLite、未切换接入；删掉它们会因 depends_on 起不来，需同时改 compose。

**证据**：`docker-compose.yml`、`scripts/deploy_health_check.py`、`.harness/evidence/DP-02/drill-1/drill.json`、`docs/final/决赛完整文档.md`

### DEP-02 · 部署

**问题**：DP-02 的两次纯净 Linux 从零演练用的是 12-14 的提交 d2f6dd6，当时镜像内 226 个单测；现在是 273 个单测，中间又落了 PROD-01~06 与 UI 重构。请说明这批演练证据能证明什么、不能证明什么；12-17 重新 verify 成 passed 是不是重跑了一遍？

**评委追问**：第一次演练是 local-direct 从本地仓库克隆（非 GitHub 来源），环境是 WSL2 不是比赛指定服务器；再加 DP-01 的构建健康证据是 12-09 的 202 个单测——如果评委要求用当前 HEAD 现场从零部署，你的结论是什么？

**回答**：DP-02 的两次演练是 12-14 的提交 d2f6dd6、WSL2 Ubuntu 22.04、镜像内 226 单测（UMDrill-1C/2B，390s/271s，6/6、冒烟 7/7）；之后 PROD-01~06 与 ENH-01 均未重跑从零演练。12-17 的 verify 是治理重签/重验证（批准人廖俊健），不是重新构建启动。因此它只能证明当时的部署机制（Docker 安装、npm ci、compose build/up、nginx 反代、健康检查、冒烟）跑通，不能证明当前 HEAD/273 单测/PROD 增量在容器内可用；且第一次是 local-direct 本地包，不是 GitHub 来源，环境是 WSL2 不是比赛服务器。答辩口径：部署机制已演练、当前版本未重验；若要当前结论须现场重跑并另存。另：两次演练均为 local-direct（本地包，非 GitHub 来源）；DP-01 构建健康证据是 12-09、Windows Docker Desktop、202 单测，也未重跑。

**证据**：`.harness/evidence/DP-02/drill-1/drill.json`、`docs/testing/deploy-drill-report.md`、`docs/deployment/deploy-guide.md`、`.harness/evidence/DP-02/result.json`

### DEP-03 · 部署

**问题**：请把凭据链路讲清楚：.env 里既有平台密钥又有 MySQL root 密码，compose 用 env_file 把它整体注入 api 和 worker；这会不会放大暴露面？你们怎么证明 Git、镜像、日志、证据里没有泄漏凭据？

**评委追问**：.env.example 没有 DEEPSEEK_API_KEY/DOUBAO_API_KEY；credentials.py 默认还会读 docs/多平台连接器-信息.txt。这两处怎么保证不成为漏网点？

**回答**：凭据来源本地 .env / 环境变量：credentials.load_credentials 先读被 .gitignore 排除的 docs/多平台连接器-信息.txt，再用环境变量覆盖；管理口令优先 UM_ADMIN_PASSWORD_SHA256；AI 密钥只读 DEEPSEEK_API_KEY/DOUBAO_API_KEY（.env.example 未含这两个键，字段名在 design/registry）。镜像只 COPY src、connectors、requirements，不 COPY .env；.gitignore 排除 .env、.runtime 等；证据只记存在性/哈希前缀，deploy_health_check 脱敏，scan-secrets 0 命中。必须承认：compose 的 env_file 把整个 .env 注入 api 与 worker（worker 也能看到 MYSQL_ROOT_PASSWORD）；最小权限应按服务拆 env，本轮未做。

**证据**：`.gitignore`、`docker-compose.yml`、`src/runtime/credentials.py`、`scripts/deploy_health_check.py`

### DEP-04 · 部署

**问题**：如果现场网络、Docker 或平台凭据出问题，CL-04 的「本地兜底」具体是什么？请说明它与真实入口的边界：是否复用真实 Ingress 管线、是否独立数据库、会不会误触真实平台或真实库；它能证明哪些、不能证明哪些？

**评委追问**：兜底走 8001 演示模式时，/api/v1/demo/inject|duplicate|reset|mode 只在该入口挂载；如果误把 8001 的结果当「真实平台已确认」，你如何在页面和文档上阻止这种误读？

**回答**：本地兜底是 src/runtime/demo_serve.py 的 8001 演示入口：独立 .runtime/cl04-fallback.sqlite3、两个 Adapter 的 transport 都是 MockTransport、不启动平台长连接、不读真实凭据；真实入口 serve.py 8000 未改，两者可并存。demo.inject 构造带【演示】的 raw 后仍走真实 Ingress.handle→normalize/去重/入库/广播，回复走 OutboxSender→Adapter→MockTransport 与真实状态机；reset 只清 DEMO_TABLES；demo 端点只在 demo 入口挂载、不进契约。它证明断网/无凭据/Docker 不可用时仍可演示完整闭环；不等于真实平台、真实回执、MySQL 持久化或纯净 Linux 部署。页面顶部演示条与报告都称「演示模式」，避免把 8001 当真实平台确认。（.runtime/cl04-fallback.sqlite3 是 CL-04 探针 --db 指定的隔离库；demo_serve 默认库为 .runtime/demo.sqlite3。）

**证据**：`src/runtime/demo_serve.py`、`src/runtime/demo.py`、`docs/design/cl-01-demo-enhancement-plan.md`、`docs/final/决赛完整文档.md`

### DEP-05 · 部署

**问题**：GET /api/v1/health 返回 {"status":"ok","checks":{"database":"ok"}}。它真的查了 SQLite 吗？如果 SQLite 损坏、worker 卡死、MySQL 挂了或 WS 0 客户端，这条 health 与 compose 的 healthcheck 各会发现什么、漏掉什么？

**评委追问**：nginx 的 healthcheck 只是 curl /api/v1/health 得 200，api 的 healthcheck 走本地同一接口。既然数据库根本没被查，「healthy」能代表什么？你们还有哪些更真实但只做一次的探针？

**回答**：/api/v1/health 目前返回固定 status=ok、database=ok，只动态给 adapters 与 hub.client_count()，没有执行 SELECT、没有检查 worker/积压/WS 会话；它是进程级，不是业务级。compose 的 api healthcheck 打该接口；web 用 wget /；mysql 用 mysqladmin ping -h 127.0.0.1；redis 用 redis-cli ping；nginx curl 边缘 /api/v1/health；worker 无 healthcheck，只按 running 记 ok。因此 SQLite 损坏、worker 卡死、回执积压不会被发现。已有一次性的 7 项冒烟与 worker 日志证据，但持续探活（DB SELECT 1、worker 心跳/队列 lag）尚未实现，6/6 不能当业务 SLO。

**证据**：`src/runtime/app.py`、`docker-compose.yml`、`scripts/deploy_health_check.py`、`deploy/api.Dockerfile`

## 三、状态流转类（state，5 题）

### STATE-01 · 状态流转

**问题**：11 个状态是 received/stored/displayed/processed/replying/replied/confirmed + parse_failed/send_failed/dead/ignored。请逐一说明它们在运行时的入口：received 会不会长期存在？displayed 谁写？parse_failed、ignored、dead 在真实库里能不能查到？

**评委追问**：QA 走查明确写着「displayed 没有独立入口、parse_failed 页面不可见」；那「11 态全链路可追踪」该怎么准确表述？状态机枚举与可观测状态是不是一回事？

**回答**：11 态是契约枚举与状态机全集，不等于都可达/可见：入站 insert 为 received 后 service.receive 立即推进 stored（基本看不到 received）；displayed 没有独立端点，只在 repo.process 内补记 stored→displayed→processed；processed→replying→replied/send_failed 由 reply/outbox 推进；confirmed 由 /confirm 或回执查询；dead 只在 core 的 mark_send_result(retries>=5) 可达，运行时 outbox 不累计 attempts；parse_failed 只在 Ingress 返回（不落库）；ignored 是重复语义不落行。QA e2e 走查已把「displayed 无独立入口、parse_failed 页面不可见」列为遗留观察项。准确表述应是：已落库的主链与异常态写 status_history，而不是 11 态处处可观测。

**证据**：`src/core/state_machine.py`、`src/runtime/repo.py`、`src/runtime/ingress.py`、`docs/testing/e2e-walkthrough.md`

### STATE-02 · 状态流转

**问题**：请给出 update_status 的乐观锁 SQL，并描述两个并发 process 请求、或用户 reply 与 worker 同时推进时，谁会得到 409、谁成功？为什么 /reply 请求体没有 version 字段，这不算绕过乐观锁吗？

**评委追问**：repo.process 在 status=stored 时一次请求内连续走 stored→displayed→processed，而客户端只提交一个 version；如果两次 process 并发到达，第二次会怎样、有没有可能重复 history？

**回答**：update_status 的 SQL 是 UPDATE messages SET status=?, version=version+1 WHERE id=? AND status=? AND version=?；rowcount≠1 抛 VersionConflict→409，成功后写 message_status_history 并同步 payload_json。请求内还有 RuntimeRepo.lock（RLock）串行化读-改-写，形成第二层。process 要求请求体带非负整数 version；两个并发 process 中后到者条件更新失败→409，不会重复写 history。reply 不带 version 是接口设计：accept_reply 在锁内按当前状态自动补 stored→displayed→processed→replying，每一步用最新 version，对外只承诺受理；正确性依赖单进程锁 + SQL 状态条件，多实例会失效。worker 不写 replying，只在 replied 上按当前 version 条件更新，busy 时丢弃本轮。

**证据**：`src/core/store.py`、`src/runtime/repo.py`、`src/runtime/app.py`、`src/core/service.py`

### STATE-03 · 状态流转

**问题**：请用一次回复把 replying → replied → confirmed 的证据链说清楚：replied 由什么信号触发？/confirm 的 receipt 从哪来、校验了什么？前端「确认回执」按钮只发 {ok:true, platform_message_id:'manual-confirm-<id>'}，这能算平台回执吗？

**评委追问**：Worker 的主动查询查的是「已读」还是「送达」？钉钉群 webhook 回复没有 processQueryKey、飞书 message_read 事件未订阅，这些消息除了人工 confirm 还有别的 confirmed 路径吗？

**回答**：replied 只在 Adapter.send 返回平台成功码时由 OutboxSender.finish_send 写入，并保存 receipt_key（钉钉 processQueryKey / 飞书出站 message_id）；失败或网络超时→send_failed。平台证据路径：worker 对 replied 超时>30s 调 receipt_query（钉钉 readStatus 24h、飞书 read_users 7d；需 READ 或非空 items），回执的 client_request_id 必须等于最近 outbox，才经 confirm_ack 写 confirmed；查不到只记 receipt_timeout、保持 replied。人工 /confirm 的 receipt 是调用方传入，省略 client_request_id 时服务端从最近 outbox 补齐；前端「确认回执」构造 ok:true 与 manual-confirm-<id> 即 confirmed——只在 feedback_events 留记录，没有平台签名/证据，只能叫人工确认，不能叫平台回执。钉钉群 webhook 无 processQueryKey、飞书 message_read 未订阅，这些消息没有自动平台证据路径。

**证据**：`src/runtime/outbox.py`、`src/runtime/worker.py`、`src/runtime/receipt_query.py`、`web/src/components/ConversationReply.vue`

### STATE-04 · 状态流转

**问题**：平台 429/401 的自动重试与「其他失败一次即 send_failed」边界在哪？/retry 允许谁在什么状态下调用、可能重发几次？你们说「重试耗尽→dead」，请给出从运行时 /retry 到 dead 的调用链；如果用户一直点重试会怎样？

**评委追问**：MAX_SEND_RETRIES=5 在 core 的 MessageService.mark_send_result，而运行时 OutboxSender 调的是 repo.finish_send；运行时到 dead 的路径到底存在吗？失败中心里 dead 可归档/不可重试的语义还成立吗？

**回答**：Adapter.send 只在平台明确拒绝时自动重试：401/403（飞书 99991668）换 token 重发，429 指数退避 0.5/1/2/4…，最多 max_attempts=5；其余失败立即退出；OutboxSender 捕获网络异常/超时→一次即 send_failed，避免结果未知的请求被自动重发。/retry 只允许 send_failed（mark_retrying 否则 409），复跑发送线程并复用最近 outbox 的 client_request_id，但没有 retry 次数与退避，用户可无限点。关键缺口：MAX_SEND_RETRIES=5 在 core 的 MessageService.mark_send_result 里，而运行时只走 repo.finish_send（replying→replied|send_failed），从不累计 retries、从不写 dead；所以「重试耗尽→dead」在运行时没有闭环，dead 仅契约保留状态。

**证据**：`connectors/feishu_adapter.py`、`src/runtime/serve.py`、`src/runtime/outbox.py`、`src/core/service.py`

### STATE-05 · 状态流转

**问题**：Worker 每 15 秒跑一次补偿，但它只扫 replied 不扫 replying——为什么？replying 卡住由谁兜底？receipt_timeout 记录会不会在同一消息上重复累积？请把超时补偿、崩溃恢复、请求内发送失败三条路径分开说。

**评委追问**：FeedbackTracker.compensate_timeout 的默认 statuses 是 ('replying','replied')，但 worker.run_once 只传 ('replied',)；如果发送线程卡死而 api 进程没重启，这条 replying 多久能被发现？

**回答**：worker 默认每 15s 调 compensate_timeout(statuses=('replied',))，timeout 30s：对 replied 超时后只读查询回执，有证据→confirmed，否则记 receipt_timeout 并保持 replied（不可 retry）。不扫 replying 是因为发送线程在 api 进程、跨进程无共享锁；worker 若把仍在发送的 replying 改 send_failed，会与稍后返回的发送结果冲突（VersionConflict）。replying 的兜底：请求内异常→outbox 立即落 send_failed；进程崩溃遗留→serve.py 启动 recover_interrupted 转 send_failed；但「线程卡死且进程不重启」没有任何定时兜底。副作用：同一 replied 每条超时都会再写一条 receipt_timeout，feedback_events 无去重，失败列表可能重复显示同一 message_id。

**证据**：`src/runtime/worker.py`、`src/core/feedback.py`、`src/runtime/repo.py`、`src/runtime/serve.py`

## 四、第二轮尖锐追问（3 条）

### SHARP-01（关联 ARCH-04）

**追问**：后端 GET /api/v1/messages 收了 cursor，却在调用 repo.list_messages 时没有传入；重连补拉只是按 id DESC 取最新 50 条、统一包装成 message.created。请指出服务端哪一行真正按 cursor 过滤；如果没有，「断线补拉保证不丢不重」是否应当撤回？

**答辩回应**：回应：属实。app.py 的 list_messages 未把 cursor 传入 repo.list_messages，repo 查询也没有 cursor 条件，因此「断线补拉不丢不重」应当撤回；目前只证明前端有去重。整改：按 cursor 过滤并返回状态事件流，补单测与复验。

**证据**：`web/src/api/stream.js`、`src/runtime/app.py`、`src/runtime/repo.py`

### SHARP-02（关联 STATE-04）

**追问**：MAX_SEND_RETRIES=5 只存在于 core 的 MessageService.mark_send_result，运行时 OutboxSender 走 repo.finish_send，从不累计 attempts。请给出用户点 /retry 到 dead 的真实调用链；如果给不出，是否应承认「重试耗尽→dead」未在运行时闭环、用户可以无限重试？

**答辩回应**：回应：属实。运行时 OutboxSender/repo.finish_send 不累计 attempts，/retry 可无限重试，dead 无运行时落点；需在 outbox 增加 attempts 计数、达阈值转 dead 并补测试。在此之前不对外宣称「重试耗尽→dead」。

**证据**：`src/core/service.py`、`src/runtime/outbox.py`、`src/runtime/app.py`

### SHARP-03（关联 DEP-02）

**追问**：DP-02 两次演练是 12-14 的 d2f6dd6（镜像内 226 单测），现在已是 273 单测且多了 PROD-01~06 增量；12-17 的 verify 只是证据重签。能否用当前 HEAD 立即重跑一次从零部署？不能的话，6/6 与 7/7 只能表述为历史证据。

**答辩回应**：回应：属实。DP-02 两次演练是 12-14 的 d2f6dd6、WSL2、226 单测；12-17 只是证据重签。当前 HEAD 未重跑从零演练，答辩需说明历史证据边界，并在赛前补一次当前版本演练。

**证据**：`.harness/evidence/DP-02/drill-1/drill.json`、`.harness/evidence/DP-02/result.json`、`docs/testing/deploy-drill-report.md`

## 五、证据索引与口径

本题库引用的去重证据路径共 36 份：

- `.gitignore`
- `.harness/evidence/DP-02/drill-1/drill.json`
- `.harness/evidence/DP-02/result.json`
- `connectors/feishu_adapter.py`
- `contracts/message.schema.json`
- `contracts/schema.sql`
- `deploy/api.Dockerfile`
- `docker-compose.yml`
- `docs/deployment/deploy-guide.md`
- `docs/design/ai-provider-design.md`
- `docs/design/cl-01-demo-enhancement-plan.md`
- `docs/design/websocket-events.md`
- `docs/final/决赛完整文档.md`
- `docs/testing/deploy-drill-report.md`
- `docs/testing/e2e-walkthrough.md`
- `scripts/deploy_health_check.py`
- `src/core/feedback.py`
- `src/core/mapping.py`
- `src/core/service.py`
- `src/core/state_machine.py`
- `src/core/store.py`
- `src/runtime/ai/registry.py`
- `src/runtime/ai/service.py`
- `src/runtime/ai/transport.py`
- `src/runtime/app.py`
- `src/runtime/credentials.py`
- `src/runtime/demo.py`
- `src/runtime/demo_serve.py`
- `src/runtime/ingress.py`
- `src/runtime/outbox.py`
- `src/runtime/receipt_query.py`
- `src/runtime/repo.py`
- `src/runtime/serve.py`
- `src/runtime/worker.py`
- `web/src/api/stream.js`
- `web/src/components/ConversationReply.vue`

**统一口径**：对外介绍时，演示模式必须标注 MockTransport（不连接真实平台）；应用运行时数据保存在 SQLite WAL，MySQL/Redis 容器随包启动但尚未切换接入；AI 分层表述——PROD-06 任务验收为 Mock 供应商离线验证，2026-12-18 另有一次独立真实 DeepSeek 调用（隔离演示库 + 合成文本，非平台真机闭环、非容器内调用、非选型评测）；DP-02 的两次纯净 Linux 演练是 2026-12-14 的历史证据（当时 226 单测），之后 PROD/ENH 增量未重跑从零部署；PROD-03/05/06 与 ENH-01 的真机验证只到 Chrome 只读联调，前端写路径仍待复核。
