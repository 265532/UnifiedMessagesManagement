# 初步验证

> 项目名称：UnifiedMessagesManagement（多平台连接器与统一消息管理）
> 报名序号：47
> 队伍人员：队长廖俊健，队员姚峰

## 1. 技术选择

前端采用 Vue 3、TypeScript、Vite、Element Plus；后端采用 Python 3.12、FastAPI、Pydantic、SQLAlchemy 2、Alembic；数据库采用 MySQL 8；缓存采用 Redis 7；接口采用 REST `/api/v1`、WebSocket `/ws/v1`、OpenAPI 3.1 和 JSON Schema 2020-12；部署设计采用 Docker Compose 与 Nginx。

技术难点主要包括平台消息格式差异、Webhook 验签、重复事件去重、回复超时后的重复发送控制、WebSocket 断线补拉、平台回执补偿和凭证安全。AI 不进入初赛主闭环。

## 2. 验证清单

本次验证范围收敛为已冻结的初赛设计工件，验证内容、对应设计和验证方式逐项一致。

| 序号 | 验证内容 | 对应设计 | 验证方式 | 备注 |
|---:|---|---|---|---|
| 1 | 统一消息 Schema 与 OpenAPI 契约可解析 | `04_接口设计`、`contracts/message.schema.json`、`contracts/openapi.json` | 执行 JSON 与 OpenAPI 解析命令 | 已通过 |
| 2 | 4 个关键响应示例与 Schema 一致 | `04_接口设计` 2.4、2.5、2.6、2.9 | 执行响应示例字段、类型、枚举和必填项校验 | 已通过 |
| 3 | 建表 SQL 与字段清单一致 | `03_数据库设计` 1～3、`contracts/schema.sql` | 执行设计工件静态一致性校验 | 已通过 |
| 4 | 静态原型主要界面可呈现 | `02_原型设计` 3 | 归档 8 张浏览器界面截图并生成拼版 | 已通过 |

## 3. 验证结果

本节验证对象为初赛阶段已冻结的设计工件，与 `02_原型设计`、`03_数据库设计`、`04_接口设计` 的章节逐项对应。运行时平台联调不列入本次验证清单，统一归入 3.4 后续实现验证计划。

### 3.1 契约与 Schema 校验

| 项目 | 结果 |
|---|---|
| 执行时间 | 2026-11-21，详见同目录证据文本 |
| 环境 | Windows，Python 3.13.14 |
| 命令 1 | `python .harness/scripts/harness.py json contracts/message.schema.json` |
| 命令 2 | `python .harness/scripts/harness.py openapi contracts/openapi.json` |
| 命令 3 | `python output/validate_openapi_examples.py` |
| 实际输出 | `JSON 解析通过`；`OpenAPI 校验通过`；`OpenAPI examples schema validation passed: 4/4` |
| 退出码 | 0；0；0 |
| 结果 | 验证清单第 1、2 项通过；结果仅证明契约文件和响应示例一致，不代表运行时接口已实现。 |
| 证据 | `assets/validation/evidence-05-design-artifact-validation-02.txt` |

### 3.2 数据库与原型工件一致性校验

| 项目 | 结果 |
|---|---|
| 执行时间 | 2026-11-21，详见同目录证据文本 |
| 命令 | `python output/p0-fix/validate_design_artifacts.py` |
| 实际输出 | `数据库表清单=7/7`；`接口路径=12/12`；`原型截图=8/8`；`设计工件一致性校验通过` |
| 退出码 | 0 |
| 结果 | 验证清单第 3 项通过；校验对象为文档字段清单、DDL、OpenAPI 路径和归档截图，不代表数据库已部署。 |
| 证据 | `assets/validation/evidence-05-design-artifact-validation-02.txt` |

![图 1 设计工件校验日志](../assets/validation/evidence-05-design-artifact-validation-02.png)

图 1 展示契约解析、响应示例校验和设计工件一致性校验的命令、输出与退出码，覆盖验证清单第 1～3 项。原始日志与截图位于同一证据目录，截图由实际输出渲染生成。

### 3.3 静态原型界面呈现

已归档 8 张静态原型界面截图，位于 `assets/prototype/`。拼版图逐项对应 `02_原型设计` 的登录、消息工作台、会话处理与回复、待办聚合、状态回流、发送失败恢复、断线补拉和未认证拦截界面。

![图 2 静态原型界面拼版](../assets/validation/evidence-05-prototype-contact-sheet-03.png)

图 2 为 8 张原型截图的拼版，覆盖验证清单第 4 项。各原图已完整收录于 `02_原型设计`；拼版仅用于集中呈现，不替代原图，也不作为运行时产品证据。

### 3.4 后续实现验证计划

飞书与钉钉平台回调、平台回执、状态订阅、统一 Web 运行时闭环以及干净环境启动，按后续里程碑补充验证。后续证据需以同一测试消息串联平台事件、页面展示、处理、回复、平台侧接收和状态回流，并保存命令、输出、退出码与截图。以上项目未列入本次验证清单，不形成已通过结论。

## 4. 其他

AI 专项对话链接：[【WorkBuddy】梳理初赛提交资料并整理可提交版本](https://workbuddy.link/p/FkgPphK5AE3nRqE9oyO8bV?shareId=8536fd9b-bc67-4646-bc4e-d517fdaa09e0&ext2=copy_link)

链接地址：https://workbuddy.link/p/FkgPphK5AE3nRqE9oyO8bV?shareId=8536fd9b-bc67-4646-bc4e-d517fdaa09e0&ext2=copy_link
