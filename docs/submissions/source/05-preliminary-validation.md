# 初步验证

> 项目名称：UnifiedMessagesManagement（多平台连接器与统一消息管理）
> 报名序号：47
> 队伍人员：队长廖俊健，队员姚峰
> 状态：验证资料模板与已复核工程证据汇总；未归档的平台截图不得写成已复核通过。

## 1. 技术选择

前端采用 Vue 3、TypeScript、Vite、Element Plus；后端采用 Python 3.12、FastAPI、Pydantic、SQLAlchemy 2、Alembic；数据库采用 MySQL 8；缓存采用 Redis 7；接口采用 REST `/api/v1`、WebSocket `/ws/v1`、OpenAPI 3.1 和 JSON Schema 2020-12；部署设计采用 Docker Compose 与 Nginx。

技术难点主要包括平台消息格式差异、Webhook 验签、重复事件去重、回复超时后的重复发送控制、WebSocket 断线补拉、平台回执补偿和凭证安全。AI 不进入初赛主闭环。

## 2. 验证清单

| 序号 | 验证内容 | 对应设计 | 验证方式 | 备注 |
|---:|---|---|---|---|
| 1 | 统一消息 Schema 可解析 | `contracts/message.schema.json` | 执行 JSON 解析校验 | 已通过 |
| 2 | OpenAPI 契约可解析 | `contracts/openapi.json` | 执行 OpenAPI 校验 | 已通过 |
| 3 | 原型界面可打开并截图 | `02_原型设计` | 本地静态服务 + 浏览器截图 | 已生成原型图 |
| 4 | 钉钉真实收发 | 平台消息接收、统一入口回复 | 平台侧截图、接口返回与复跑步骤 | demo 原型已实测（历史记录，见 3.4 A 层） |
| 5 | 钉钉真实回调 | Webhook 验签与受理 | 回调请求、验签结果、响应日志 | 验签仅单测覆盖，HTTP 回调未联调（见 3.4 B 层） |
| 6 | 钉钉真实回执 | 状态回流 | 回执记录、状态变化截图 | 回执需接平台订阅，尚未验证（见 3.4 C 层） |
| 7 | 飞书真实收发 | 多平台连接器 | 平台侧截图与复跑步骤 | 飞书未接通，暂缺 |
| 8 | 统一 Web 闭环 | 接收 → 展示 → 处理 → 回复 → 回流 | 可运行产品页面截图与日志 | 产品未实现，暂缺 |
| 9 | 干净环境启动 | 代码仓库与运行说明 | 干净 checkout、启动命令、健康检查 | 产品代码暂缺 |

## 3. 验证结果

### 3.1 统一消息 Schema 解析

| 项目 | 结果 |
|---|---|
| 执行时间 | 2026-11-20 17:00:23 +0800 |
| 环境 | Windows，Python 3.13.14 |
| 命令 | `python .harness/scripts/harness.py json contracts/message.schema.json` |
| 实际输出 | `JSON 解析通过` |
| 退出码 | 0 |
| 结果 | 契约解析通过；仅证明消息 Schema 格式可解析，不代表消息服务已实现。 |
| 证据 | `docs/submissions/assets/validation/evidence-05-contract-validation-01.txt` |

### 3.2 OpenAPI 契约与示例校验

| 项目 | 结果 |
|---|---|
| 执行时间 | 2026-11-20 17:00:23 +0800 |
| 环境 | Windows，Python 3.13.14 |
| 命令 1 | `python .harness/scripts/harness.py openapi contracts/openapi.json` |
| 命令 2 | `python output/validate_openapi_examples.py` |
| 实际输出 | `OpenAPI 校验通过`；`OpenAPI examples schema validation passed: 4/4` |
| 退出码 | 0；0 |
| 结果 | 契约解析通过，4 个关键响应示例与对应 Schema 的必填字段、类型、枚举和属性闭合一致；不代表接口已实现。 |
| 证据 | `docs/submissions/assets/validation/evidence-05-contract-validation-01.txt` |

![图 1 契约校验过程日志](../assets/validation/evidence-05-contract-validation-01.png)

图 1 展示统一消息 Schema、OpenAPI 和 4 个关键响应示例的真实命令、输出及退出码。原始日志与截图位于同一证据目录。

### 3.3 原型界面截图

已生成 8 张原型截图，位于 `docs/submissions/assets/prototype/`。以下展示其中一张可复核证据，证明原型设计稿可打开、布局和主要状态可见；这些截图不作为真实产品运行证据。

![图 2 消息工作台原型证据](../assets/prototype/fig-02-message-inbox-01.png)

图 2 展示消息工作台原型在本地浏览器中的实际呈现。完整 8 张界面图已纳入 `02_原型设计`。

### 3.4 钉钉平台侧验证

钉钉平台侧的验证材料来自仓库 main 分支的独立可运行原型 demo/统一消息管理_初赛提交/。该原型采用 Flask、SQLite 与原生前端模板，运行模式为 UMM_MODE=mock，与本文档第 1 节的技术选型（Vue 3、FastAPI、MySQL 8、Redis 7）不是同一套实现。本节按证据强度分三层如实说明，只证明「钉钉平台侧通道在 demo 原型中可用」。

- A 层｜真实平台通道已实测（历史记录 2026-11-15 至 2026-11-17，本会话未重新联调）：群机器人 Webhook 发送连通测试、端到端业务回复，以及注入发送失败后的两次退避重试与第三次成功；Stream 长连接真人入站时 /healthz 的 received_count 由 0 变 1，网页消息流出现该消息并走完实时推送。群机器人通道不返回消息 ID，判据为群内是否出现对应文本。
- B 层｜仅单元测试覆盖、未与真实平台回调联调：钉钉 HTTP Webhook 验签（正确签名放行、篡改签名拒绝、过期时间戳拒绝、未配 app_secret 时 fail-closed、缺 sign 头拒绝、header 大小写混写）与幂等去重。Stream 分支在建连时完成身份认证并跳过 HTTP 验签，不与本层混同；demo《钉钉接入指南》明确记录 HTTP 回调验签还没接过真实回调。
- C 层｜尚未验证：平台真实回执与状态订阅（demo 记录写明「回执需接平台订阅」，网页闭环流水线「回执」一格为空）、飞书接收方向（租户策略 21001 阻挡）、群内 @ 机器人、工作通知与文件消息发送。
- 本会话可复跑证据：在 demo 目录执行 python -m unittest discover -s tests -v，输出 Ran 40 tests in 0.708s / OK，退出码 0；环境 Windows + Python 3.13.14，执行时间 2026-11-21 13:40 +0800。本次复跑未配置真实平台凭证、未连接钉钉网关，属于纯本地单元测试，不作为平台连通证据。
- 归档证据（已脱敏）：assets/validation/evidence-05-dingtalk-verification.txt（口径、分层、命令与退出码）、evidence-05-dingtalk-group-01.png（群机器人消息与重试链路）、evidence-05-dingtalk-stream-02.png（真人入站后的网页呈现与闭环流水线）。真实姓名、群名、会话 ID、内部聊天预览与真人头像均已遮盖，凭证类信息不进入提交包；原图保留在 main 分支 demo/docs/assets/verify/ 供复核。

结论边界：以上证据只证明钉钉平台侧通道在 demo 原型中可用，不能把「钉钉平台侧已接通」写成统一产品闭环验证通过；飞书接收方向与统一 Web 产品闭环仍未验证，详见 3.5。

### 3.5 飞书与统一 Web 闭环

飞书尚未接通，统一 Web 产品尚未实现，因此无真实闭环截图。后续必须以同一测试消息串联平台回调、页面展示、用户处理、统一入口回复、平台侧接收和状态回流。

## 4. 其他

AI 专项对话链接：待替换为真实、可公开访问且不含隐私信息的链接。