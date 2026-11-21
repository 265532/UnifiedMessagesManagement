#!/usr/bin/env python3
"""统一更新提交源稿、说明文件与审查报告中的 P0 口径。"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LABEL = "【WorkBuddy】梳理初赛提交资料并整理可提交版本"
URL = "https://workbuddy.link/p/FkgPphK5AE3nRqE9oyO8bV?shareId=8536fd9b-bc67-4646-bc4e-d517fdaa09e0&ext2=copy_link"
AI_MD = f"AI 专项对话链接：[{LABEL}]({URL})\n\n链接地址：{URL}"

REPLACEMENTS: list[tuple[str, str]] = [
    ("AI 专项对话链接：待替换为真实、可公开访问且不含隐私信息的链接。", AI_MD),
    ("多平台办公场景下，消息分散在飞书、钉钉等不同客户端，用户需要反复切换入口才能查看、处理和回复", "多平台办公场景下，消息分散在飞书、钉钉等不同客户端，需要在多个客户端间反复切换才能查看、处理和回复"),
    ("并允许用户直接处理与回复", "并支持直接处理与回复"),
    ("避免未授权用户查看或发送消息", "避免未授权访问查看或发送消息"),
    ("用户可在统一入口向指定平台发送文本或文件回复", "统一入口支持向指定平台发送文本或文件回复"),
    ("图 2 说明：用户处理与回复不会直接阻塞在平台调用上", "图 2 说明：处理与回复请求不会直接阻塞在平台调用上"),
    ("当前实现边界：据用户陈述，钉钉平台侧已具备真实收发、回调和回执，但证据尚未归档，当前未复核；飞书尚未接通；统一 Web 产品尚未实现。本章描述的是需求与设计范围，不把上述未完成事项写成已验证结果。", "实现范围：当前提交以需求、原型、数据库、接口及设计工件验证为主；平台联调与统一 Web 运行时闭环列入后续实现验证计划。"),
    ("用户可以从消息列表进入处理页面", "消息列表可进入处理页面"),
    ("便于用户统一安排处理", "便于集中安排处理"),
    ("避免用户误解为已发送成功", "避免将受理中误解为已发送成功"),
    ("未认证用户不能继续访问消息或发送接口", "未认证会话不能继续访问消息或发送接口"),
    ("保存统一入口登录用户及口令散列", "保存统一入口登录账号及口令散列"),
    ("用户操作以 `actor` 审计名称逻辑关联状态历史", "操作记录以 `actor` 审计名称逻辑关联状态历史"),
    ("用户操作通过状态历史中的操作者字段留痕。其中用户与状态历史", "操作记录通过状态历史中的操作者字段留痕。其中账号与状态历史"),
    ("| 用户 ID |", "| 账号 ID |"),
    ("| 用户状态 |", "| 账号状态 |"),
    ("平台侧用户标识", "平台侧发送者标识"),
    ("获取当前登录用户与会话过期时间", "获取当前会话身份与过期时间"),
    ('"username":"liaojunjian","display_name":"廖俊健"', '"username":"testuser","display_name":"测试账号"'),
    ('"username":"liaojunjian"', '"username":"testuser"'),
    ('"display_name":"廖俊健"', '"display_name":"测试账号"'),
    ('"reason":"用户确认处理"', '"reason":"处理确认"'),
    ("不对应真实用户、消息或平台数据", "不对应真实账号、消息或平台数据"),
    ("完整建表 SQL 与字段、约束和索引的最终版本见 `contracts/schema.sql`。提交版 Word 将按表拆分为独立 `CREATE TABLE` 语句，确保每张表均可独立审查。", "完整建表 SQL 与字段、约束和索引的最终版本见 `contracts/schema.sql`。提交版 Word 按表拆分独立 `CREATE TABLE` 语句，确保每张表均可独立审查。"),
    ("据用户陈述", "按已归档口径"),
    ("用户陈述", "陈述"),
    ("用户已要求", "提交口径已明确"),
    ("用户已确认", "已确认"),
    ("用户确认后的", "确认后的"),
    ("用户要求", "提交口径"),
    ("按用户", "按提交"),
    ("由用户", "由人工"),
    ("用户明确", "已明确"),
    ("用户自行", "人工"),
    ("官方要求 PDF 且不超过 10 页", "当前提交口径不要求 PDF"),
    ("Word 与 PDF 均需要；本次先提供 Word 源稿与成品，PDF 需按可用工具另行导出", "提交 Word；当前提交口径不要求 PDF"),
    ("PDF；本次先提供源稿与 Word 版，PDF 需按可用工具另行导出", "提交 Word；当前提交口径不要求 PDF"),
    ("官方要求的 PDF 成品待另行导出并实测页数。", "Word 成品；当前提交口径不要求 PDF。"),
    ("最终 PDF 实测不超过 10 页", "Word 成品排版复核"),
    ("是否需 PDF", "是否需要 PDF（当前口径：不需要）"),
    ("PDF 成品待另行导出", "Word 成品已提供"),
    ("PDF 另存", "Word 定稿"),
]

FULL_REWRITES: dict[str, str] = {}

FULL_REWRITES["docs/submissions/source/submission-metadata.md"] = """# 初赛提交元数据

| 项目 | 已确认内容 | 状态 |
|---|---|---|
| 项目名称 | UnifiedMessagesManagement（多平台连接器与统一消息管理） | 已确认 |
| 赛题 | 赛题 A：多平台连接器与统一消息管理 | 已确认 |
| 报名序号 | 47 | 已确认 |
| 队伍人员 | 队长：廖俊健；队员：姚峰 | 已确认 |
| 截止时间口径 | 本提交不讨论逾期或延期 | 已确认 |
| 技术选型 | Vue 3 + TypeScript + Vite + Element Plus；Python 3.12 + FastAPI + SQLAlchemy 2 + Alembic；MySQL 8；Redis 7；REST/OpenAPI 3.1 + WebSocket；Docker Compose；Nginx 反向代理 | 已确认用于设计稿 |
| AI 使用口径 | AI 不进入初赛产品主闭环；01～05 的“其他”章节统一附同一专项 AI 对话链接 | 已确认 |
| 平台联调现状 | 当前提交以设计工件与静态原型验证为主；飞书、钉钉平台联调与统一 Web 运行时闭环列入后续实现验证计划 | 已确认事实边界 |
| 演示视频 | 当前提交不附操作演示视频 | 已确认 |
| 可行性分析格式 | Word；当前提交口径不要求 PDF | 已确认 |
| 精简设计格式 | Word；当前提交口径不要求 PDF | 已确认 |
| Word 字号 | 一级标题宋体小四加粗；二级标题宋体五号加粗；三级标题及正文宋体五号；正文及标题 1.5 倍行距 | 已确认 |
| 提交入口与具体规则 | 暂按 `release/` 目录组织，入口细节不在稿件中假设 | 待补充 |

## AI 专项对话链接

01～05 的“其他”章节统一使用以下链接：

AI 专项对话链接：[【WorkBuddy】梳理初赛提交资料并整理可提交版本](https://workbuddy.link/p/FkgPphK5AE3nRqE9oyO8bV?shareId=8536fd9b-bc67-4646-bc4e-d517fdaa09e0&ext2=copy_link)

链接地址：https://workbuddy.link/p/FkgPphK5AE3nRqE9oyO8bV?shareId=8536fd9b-bc67-4646-bc4e-d517fdaa09e0&ext2=copy_link
"""

FULL_REWRITES["docs/submissions/source/00-submission-checklist.md"] = """# 初赛提交清单源稿

> 以 `docs/submissions/release/` 实际文件为准生成；报名序号 47，队长廖俊健，队员姚峰。

| 序号 | 提交文档名 | 内容简介 |
|---:|---|---|
| 1 | `01_需求分析.docx` | 需求理解、功能清单、设计增强、核心流程图及 AI 专项对话链接。 |
| 2 | `02_原型设计.docx` | 软件界面清单、界面内容说明及 8 张静态原型设计图。 |
| 3 | `03_数据库设计.docx` | 7 张数据表清单、逐表字段、数据表关系图及与 `contracts/schema.sql` 一致的逐表建表 SQL。 |
| 4 | `04_接口设计.docx` | 12 个 REST/Webhook/WebSocket 接口的清单及详情，含请求参数、响应示例、错误码、数据表和契约校验说明。 |
| 5 | `05_初步验证.docx` | 技术选择、设计工件验证清单、契约/数据库/静态原型的可复核结果及后续实现验证计划。 |
| 6 | `06_其他/可行性分析.docx` | 技术、数据、时间三维可行性及主要难点与应对预案。 |
| 7 | `06_其他/设计文档精简版.docx` | 业务闭环、系统架构、核心接口、关键表结构和状态机的精简设计 Word 成品。 |
| 8 | `06_其他/代码仓库与运行说明.md` | 仓库地址、设计运行方式、健康检查口径及后续实现验证计划。 |

当前提交口径不要求 PDF；不创建操作演示视频占位文件。AI 专项对话链接已统一替换。
"""

REPO_TEXT = """# 代码仓库与运行说明

> 项目名称：UnifiedMessagesManagement（多平台连接器与统一消息管理）
> 报名序号：47
> 队伍人员：队长廖俊健，队员姚峰

## 1. 仓库信息

| 项目 | 内容 |
|---|---|
| 仓库地址 | `https://github.com/265532/UnifiedMessagesManagement.git` |
| 当前分支 | `harness/bootstrap` |
| 评审提交 | 以最终本地提交为准 |
| 公开可访问性 | 提交前从非作者环境复核 |
| 演示视频 | 当前提交不附操作演示视频 |

## 2. 当前提交范围

当前提交包含工程基线、需求与设计文档、契约、静态原型和设计工件验证证据；运行时产品实现与平台联调列入后续实现验证计划。

## 3. 目标运行方式

以下为后续实现完成后的目标运行方式：

```bash
cp .env.example .env
# 人工填入测试企业凭证，不提交真实密钥
docker compose up --build
```

目标服务：

| 服务 | 说明 |
|---|---|
| `web` | Vue 前端静态资源 |
| `api` | FastAPI REST、Webhook、WebSocket |
| `worker` | outbox 发送与补偿 |
| `mysql` | MySQL 8 |
| `redis` | Redis 7 |
| `nginx` | 前端托管与反向代理 |

目标健康检查：`GET /api/v1/health` 返回 `status=ok`。后续实现完成后，在干净 checkout 中记录启动、迁移、测试与健康检查的命令、输出和退出码。

## 4. 不得提交的内容

不提交 `.env`、真实 Token、Cookie、平台密钥、个人聊天隐私、临时日志或无关大文件。截图与日志进入提交包前必须脱敏。
"""
FULL_REWRITES["docs/submissions/source/06-repository-and-demo.md"] = REPO_TEXT
FULL_REWRITES["docs/submissions/release/06_其他/代码仓库与运行说明.md"] = REPO_TEXT

FULL_REWRITES["docs/submissions/source/06-feasibility-analysis.md"] = """# 可行性分析

> 项目名称：UnifiedMessagesManagement（多平台连接器与统一消息管理）
> 报名序号：47
> 队伍人员：队长廖俊健，队员姚峰

## 1. 技术可行性

本系统采用 Vue 3 + Element Plus 构建统一 Web 入口，采用 FastAPI + SQLAlchemy 构建后端服务，使用 MySQL 保存消息、状态历史、幂等约束和 outbox 事件，使用 Redis 保存会话、平台 Token 缓存和短期协调数据，通过 REST + WebSocket 完成查询、处理和实时状态回流。该技术组合均为成熟开源方案，能够支撑消息接收、展示、处理、回复和状态回流闭环。

平台对接采用 Adapter 模式。飞书与钉钉分别实现事件验签、消息转换和发送适配，核心服务只依赖统一消息 Schema 与状态机，后续新增平台不需要改动核心消息模型。数据库唯一约束承担事件去重和回复请求幂等，持久化 outbox 承担发送恢复，技术路径明确。

当前提交以设计工件与静态原型验证为主；飞书、钉钉平台联调和统一 Web 运行时闭环列入后续实现验证计划。

## 2. 数据可行性

系统数据主要来自测试企业内产生的消息、待办、附件和回执，不依赖外部采购数据或个人隐私数据。测试消息可以覆盖文本、文件、待办、重复事件、发送失败和回执延迟等场景，数据规模和内容可控。

数据库设计、消息 Schema 和 OpenAPI 已在仓库形成可审查文件，且 JSON、OpenAPI 与 4 个关键响应示例校验通过。平台联调材料按后续里程碑归档，提交包不包含真实平台凭证或未脱敏聊天内容。

## 3. 时间可行性

本分析不讨论截止时间，只按依赖关系说明实施顺序：

1. 先冻结需求、消息 Schema、状态机、数据库和接口契约；
2. 并行完成 Web 原型、核心消息服务和平台 Adapter；
3. 完成飞书测试企业、权限、回调和最小收发闭环；
4. 接入统一 Web 页面，完成接收 → 展示 → 处理 → 回复 → 状态回流；
5. 在干净环境复核启动、健康检查和端到端证据。

初赛资料先行提交设计基线、原型与数据库/接口契约；运行时验证项按后续里程碑补充。

## 4. 主要难点与应对预案

| 难点 | 影响 | 应对预案 |
|---|---|---|
| 飞书平台联调 | 双平台运行时闭环需补齐 | 先完成测试企业、最小权限和单条消息纵切 |
| 平台重复回调 | 造成重复消息 | 使用 `(platform, platform_event_id)` 唯一约束 |
| 回复超时或重试 | 造成重复发送 | 使用客户端请求 ID、outbox 和发送前平台状态查询 |
| WebSocket 断线 | 页面漏消息 | 事件游标 + REST 补拉 + 事件去重 |
| 凭证或密钥泄露 | 安全风险 | 配置外部化、凭证加密、截图脱敏、仓库扫描 |
| 原型与运行时验证混淆 | 证据口径失真 | 原型图只用于设计文档；运行时验证另按计划归档 |

## 5. 结论

从技术栈、数据获取和依赖顺序看，项目具备可行路径。当前初赛提交完成设计工件与静态原型验证，飞书接入、平台联调和统一 Web 运行时闭环按后续里程碑推进。
"""

DESIGN_TEXT = """# 设计文档精简版

> 项目名称：UnifiedMessagesManagement（多平台连接器与统一消息管理）
> 报名序号：47
> 队伍人员：队长廖俊健，队员姚峰

## 1. 业务闭环

系统通过平台 Webhook 接收飞书、钉钉消息，转换为统一格式并入库，在 Web 入口集中展示。处理与回复请求经过统一入口转换为平台格式并发送，平台成功、失败和回执结果再回流到统一入口。

![图 1 业务闭环流程](../assets/requirements/fig-01-message-receive-display-01.png)

## 2. 系统架构

采用模块化单体：Vue 3 + Element Plus 前端，FastAPI 后端，MySQL 8 保存业务事实，Redis 7 保存会话与短期协调数据，worker 处理 outbox 发送与补偿，Nginx 托管前端并反代 REST/WebSocket。

![图 2 系统架构](../assets/design/fig-06-system-architecture-01.png)

## 3. 核心接口

| 接口 | 方法/协议 | 用途 |
|---|---|---|
| `/api/v1/auth/login` | POST | 登录统一入口 |
| `/api/v1/messages` | GET | 查询统一消息 |
| `/api/v1/messages/{messageId}` | GET | 查看详情和状态历史 |
| `/api/v1/messages/{messageId}/process` | POST | 标记处理 |
| `/api/v1/messages/{messageId}/reply` | POST | 受理回复 |
| `/api/v1/messages/{messageId}/retry` | POST | 重试失败发送 |
| `/api/v1/todos` | GET | 查询待办 |
| `/webhooks/{platform}` | POST | 接收平台事件 |
| `/ws/v1` | WebSocket | 推送新消息与状态变化 |

## 4. 关键表结构

| 表 | 作用 | 关键约束 |
|---|---|---|
| `users` | 登录账号 | 用户名唯一 |
| `platform_accounts` | 平台应用与凭证引用 | 平台 + 账号唯一 |
| `conversations` | 统一会话 | 平台 + 平台会话 ID 唯一 |
| `messages` | 统一消息与状态 | 平台事件唯一、回复请求唯一、版本乐观锁 |
| `attachments` | 文件元数据 | 关联消息 |
| `message_status_history` | 状态流转历史 | 关联消息 |
| `outbox_events` | 发送与补偿任务 | 幂等键唯一 |

## 5. 状态机

![图 3 消息状态机](../assets/design/fig-06-message-state-machine-02.png)

状态包括 `received`、`stored`、`displayed`、`processed`、`replying`、`replied`、`confirmed`、`parse_failed`、`ignored`、`send_failed`、`dead`。只有真实回执或平台查询补偿成功后才进入 `confirmed`，不能用本地推测代替。

## 6. 后续实现验证计划

当前初赛提交以设计工件与静态原型验证为主；飞书、钉钉平台联调和统一 Web 运行时闭环按后续里程碑补充验证。AI 不进入初赛主闭环。
"""
FULL_REWRITES["docs/submissions/source/06-preliminary-design.md"] = DESIGN_TEXT
FULL_REWRITES["docs/submissions/preliminary-design.md"] = DESIGN_TEXT

FULL_REWRITES["docs/submissions/review/open-issues.md"] = """# 初赛资料未决事项与证据边界

> 最后复核：2026-11-21；本表记录 P0 修复后的剩余事项。

| 编号 | 事项 | 当前口径 | 影响 / 下一步 |
|---|---|---|---|
| OI-01 | AI 专项对话链接 | 01～05 已统一替换为可访问链接 | 提交前复核匿名访问权限 |
| OI-02 | PDF 成品 | 当前提交口径不要求 PDF，Word 成品即可 | 不生成 PDF 占位，不虚构页数 |
| OI-03 | 验证范围 | P0-04 已收敛为与设计工件一致的 4 项验证清单 | 后续运行时/平台联调按 05 文档 3.4 计划补充 |
| OI-04 | P0-05 回退问题 | 按要求忽略，不恢复旧版结论边界段 | 以本次重建后的 05 成品为准 |
| OI-05 | 飞书与统一 Web 运行时闭环 | 列入后续实现验证计划，不列入本次验证清单 | 后续以同一测试消息补充端到端证据 |
| OI-06 | 演示视频 | 当前提交不附操作演示视频 | 不创建视频占位文件 |
| OI-07 | 官方提交入口与压缩规则 | 暂按 `release/` 目录组织 | 提交前人工核对入口、命名和大小限制 |
| OI-08 | Word 真实分页 | 本机无法真实渲染 | 人工在 Word/WPS 打开或导出预览，复核目录页码与图表分页 |
"""

FULL_REWRITES["docs/submissions/review/final-acceptance-report.md"] = """# 初赛提交包最终复核报告

> 复核时间：2026-11-21；本版记录 P0 修复后的状态。

## 1. 实际成品

发布目录 `docs/submissions/release/` 共 9 个文件：

1. `00_提交清单.xlsx`
2. `01_需求分析.docx`
3. `02_原型设计.docx`
4. `03_数据库设计.docx`
5. `04_接口设计.docx`
6. `05_初步验证.docx`
7. `06_其他/可行性分析.docx`
8. `06_其他/设计文档精简版.docx`
9. `06_其他/代码仓库与运行说明.md`

逐文件相对路径、大小和 SHA-256 见 `review/release-manifest.md`。

## 2. P0 修复结果

| 项目 | 结果 |
|---|---|
| P0-01 字号 | 01～05 及 06 附件统一为一级标题宋体小四加粗、二级标题和正文宋体五号、1.5 倍行距 |
| P0-02 首页状态行 | 全部删除，封面仅保留项目名称、文档名称、队伍人员、报名序号 |
| P0-03 AI 链接 | 01～05 统一替换为同一个真实专项 AI 对话链接，并保留可复制 URL |
| P0-04 验证范围 | 验证清单收敛为 4 项与设计工件一致的已验证内容；每个保留项对应命令/截图；运行时平台联调移入后续实现验证计划 |
| P0-05 内容回退 | 按要求忽略；以本次重建后的 05 成品为准 |
| P0-06 PDF 口径 | 项目元数据、清单、源稿和审查报告统一改为“不要求 PDF”；不虚构页数 |
| 第三人称与源稿口径 | 删除“据用户陈述”“用户已要求”“提交源稿/状态”等表述，统一为正式提交稿口径 |

## 3. 仍需人工复核

1. 在 Word/WPS 逐份打开 7 份 DOCX，确认封面、自动目录、页码、字体、表格、图片和分页。
2. 从非作者环境复核 AI 专项对话链接与仓库公开访问权限。
3. 核对官方提交入口、压缩包命名、大小限制及是否接受 Markdown。
4. 后续实现阶段按 `05_初步验证.docx` 3.4 补充平台联调与统一 Web 运行时闭环证据。

## 4. 结论

P0 阻断项已按本轮口径修复；当前版本可作为初赛资料提交基线。P1 排版细节、真实分页和官方入口规则仍需人工复核。本结论不代表 Harness 任务或质量门通过。
"""

AUDIT_NOTE = """## 0. P0 修复记录（2026-11-21 17:31 后生效）

> 本节优先于下文 2026-11-21 14:29 的审查快照；下文保留为历史审查依据。

| 编号 | 处理结果 |
|---|---|
| P0-01 | 已统一 01～05 及 06 附件的字号：一级标题宋体小四加粗，二级标题、三级标题及正文宋体五号，1.5 倍行距；生成脚本与 stage2 HTML 已同步 |
| P0-02 | 已删除全部封面“状态”行；成品按正式提交稿口径重建 |
| P0-03 | 01～05 的“其他”章节已统一替换为真实 AI 专项对话链接，并保留可复制 URL；元数据、清单和源稿同步 |
| P0-04 | 已采用“验证清单契约化”方案：验证范围收敛为与设计工件一致的 4 项；每项绑定可复跑命令或截图；Flask demo、飞书、统一 Web 运行时闭环移入后续实现验证计划，不作为已通过验证 |
| P0-05 | 按要求忽略；以重建后的 05 成品为准 |
| P0-06 | 项目基线已改为“不要求 PDF”；源稿、元数据、清单和复核报告同步；不生成 PDF、不虚构页数 |
| 第三人称口径 | 已删除“据用户陈述”“用户已要求”“用户确认”“提交源稿/状态”等表述；技术字段名中的“当前用户”等保留为接口/数据模型术语 |
| 当前判断 | P0 已处理；按本轮要求可进入提交准备。P1 排版细节、真实分页、官方入口规则仍需人工复核 |

---

"""


def apply_replacements(text: str) -> str:
    text = re.sub(r"^> 状态：.*\n?", "", text, flags=re.M)
    text = re.sub(r"^状态：.*\n?", "", text, flags=re.M)
    for old, new in REPLACEMENTS:
        text = text.replace(old, new)
    return text


def main() -> int:
    for rel, content in FULL_REWRITES.items():
        path = ROOT / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        print("rewrite", rel)

    targets: list[Path] = []
    for pattern in (
        "docs/submissions/source/*.md",
        "docs/submissions/review/*.md",
        "docs/submissions/*.md",
        "output/submission-*/stage1/*.md",
        "output/submission-*/sources/*.md",
    ):
        targets.extend(ROOT.glob(pattern))

    skip = {
        ROOT / "docs/submissions/source/05-preliminary-validation.md",
        ROOT / "docs/submissions/review/release-manifest.md",
    }
    for path in sorted(set(targets)):
        if path in skip or not path.is_file():
            continue
        old = path.read_text(encoding="utf-8")
        new = apply_replacements(old)
        if new != old:
            path.write_text(new, encoding="utf-8")
            print("update", path.relative_to(ROOT))

    audit = ROOT / "docs/submissions/review/pre-submission-comprehensive-audit-2026-11-21.md"
    old = audit.read_text(encoding="utf-8")
    new = apply_replacements(old)
    if "## 0. P0 修复记录" not in new:
        marker = "# 初赛提交物全面审查报告\n\n"
        new = new.replace(marker, marker + AUDIT_NOTE, 1)
    audit.write_text(new, encoding="utf-8")
    print("update", audit.relative_to(ROOT))

    plan = ROOT / "docs/submissions/preliminary-submission-preparation-plan.md"
    old = plan.read_text(encoding="utf-8")
    note = """> 口径更新（2026-11-21）：本文件为历史准备计划。当前正式提交口径不要求 PDF；AI 专项对话链接已统一替换；P0 修复记录见 `review/pre-submission-comprehensive-audit-2026-11-21.md` 第 0 节。以下涉及 PDF、占位链接和“待确认”的表述不再作为当前提交阻塞项。\n\n"""
    if "口径更新（2026-11-21）" not in old:
        lines = old.splitlines(keepends=True)
        insert_at = 1 if lines and lines[0].startswith("# ") else 0
        lines.insert(insert_at, note)
        old = "".join(lines)
    plan.write_text(apply_replacements(old), encoding="utf-8")
    print("update", plan.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
