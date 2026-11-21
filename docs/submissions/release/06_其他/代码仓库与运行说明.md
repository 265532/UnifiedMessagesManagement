# 代码仓库与运行说明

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
