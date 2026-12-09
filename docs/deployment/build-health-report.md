# DP-01 构建与健康检查报告

## 结论

- 2026-12-09 在本机真实执行了：从零构建 3 个镜像，启动 6 个服务，健康检查 6/6 通过（必需的 4 个全部 healthy），冒烟 7/7 通过，在 api 镜像内运行产品单测 202 项全部通过，随后清理本次创建的容器与数据卷。
- 这只说明部署包在本机可以构建并启动。**本机通过不等于纯净 Linux 从零部署演练**，「纯净 Linux 从零部署演练至少两次」由 DP-02（人工任务）承担。
- 本次没有连接飞书或钉钉：容器内未配置平台凭据，健康端点返回 `adapters=none`。平台收发链路不在本次验证范围内。
- 应用数据仍保存在 `api-data` 卷中的 SQLite 文件里。MySQL 与 Redis 随包启动并通过健康检查，但应用尚未接入它们。

## 环境

| 项目 | 取值 |
|---|---|
| 操作系统 | Windows 11（AMD64） |
| Docker | Docker Desktop 29.5.2，Linux 容器；宿主机 12 核、16 GB 内存 |
| Compose | v5.1.3 |
| 执行器解释器 | Python 3.13.16（只用于执行 `scripts/deploy_health_check.py`） |
| 镜像内解释器 | Python 3.12.16 |
| Git HEAD（执行时） | `8bc403579e90e8432dc0bfded644bc30e5c320b8`，工作区含尚未提交的 DP-01 文件 |
| 平台凭据 | 未配置 |

## 命令与退出码

一键执行器：`python scripts/deploy_health_check.py`，最终一次运行退出码 0。它按顺序执行下表中的步骤，并把结果写入证据文件。

| 步骤 | 命令 | 退出码 | 用时 |
|---|---|---|---|
| 拉取基础镜像 | `docker pull docker.1ms.run/library/<镜像名>`（6 个） | 0 | 未单独计时 |
| 构建 | `docker compose build --no-cache` | 0 | 187 秒 |
| 启动并等待就绪 | `docker compose up -d --wait --wait-timeout 300` | 0 | 38.6 秒 |
| 健康检查 | `docker compose ps -q <服务>` 与 `docker inspect`（逐个服务） | 0 | 未单独计时 |
| 冒烟检查 | 经 `http://127.0.0.1` 的 HTTP 请求与一次 WebSocket 升级请求 | 全部符合预期 | 未单独计时 |
| 镜像内单测 | `docker compose run --rm --no-deps --volume <仓库根目录>\tests:/app/tests:ro --volume <仓库根目录>\web\src:/app/web/src:ro --volume <仓库根目录>\contracts:/app/contracts:ro api python -m unittest discover -s tests -p test_*.py` | 0 | 2.1 秒 |
| 清理 | `docker compose down -v --remove-orphans` | 0 | 未单独计时 |

基础镜像没有从 Docker Hub 拉取：本机直连 `registry-1.docker.io:443` 超时，6 个官方镜像名的 `docker pull` 退出码均为 1。实际做法是从镜像站 `docker.1ms.run` 拉取同名镜像，再重标记为官方名。构建时因此没有使用 `--pull`。

## 健康检查

判定来源是 Docker 的健康检查结果（`docker inspect` 读取的 `.State.Health.Status`）。

| 服务 | 容器状态 | 健康检查结果 | 检查方式 |
|---|---|---|---|
| api | running | healthy | 镜像内 `HEALTHCHECK` 请求 `/api/v1/health`，期望 200 |
| mysql | running | healthy | 经 TCP 执行 `mysqladmin ping` |
| redis | running | healthy | `redis-cli ping` |
| nginx | running | healthy | 容器内 `curl` 请求 `/api/v1/health`，同时验证反向代理链路 |
| web | running | healthy | 容器内 `wget` 请求首页 |
| worker | running | 未定义健康检查 | 以「正在运行」加日志中出现「补偿完成」为准 |

冒烟检查全部经过宿主机的 80 端口，也就是先经过边缘代理：

| 检查 | 结果 |
|---|---|
| `GET /api/v1/health` | 200，`status=ok`，`adapters=none` |
| `GET /` | 200，由前端静态站返回 |
| 未登录 `GET /api/v1/messages` | 401 |
| `POST /api/v1/auth/login`（管理员账号） | 200 |
| 登录后 `GET /api/v1/messages` | 200 |
| 登录后 `GET /api/v1/todos` | 200 |
| `/ws/v1` 的 WebSocket 升级请求（未带会话） | `403 Forbidden`，说明请求已经代理到达应用并被应用拒绝 |

worker 日志中出现了两轮「补偿完成: receipt_timeouts=0 confirmed=0」，间隔 15 秒。

## 证据路径

- 证据文件：`.harness/evidence/DP-01/build-health.json`
- SHA-256：`112645b43ba8e1ed33e5bec13b03c1cff16c9607469d8737f324a263167f60b0`
- 证据由执行器自动写入，包含构建、启动、逐服务健康状态、冒烟结果、镜像内单测结果、清理结果，以及 6 个基础镜像的 digest。
- 证据只登记状态码和状态，不含 `.env` 的任何取值。
- 证据文件内容变更后，必须重新执行并在本节更新哈希。

## 过程中的失败记录

最终结果之前有过几次不通过，原因如下，均已在部署包或执行器中修正：

1. **第一次构建退出码 1。** Dockerfile 第一行的 `# syntax=docker/dockerfile:1` 指令会让构建器从 Docker Hub 拉取构建前端镜像，本机无法直连。处理：三个 Dockerfile 都去掉了这一行。
2. **镜像内单测一度无法运行或报错。** 增加这一步之后，先是 `docker compose run` 不支持 `--mount` 参数；改为 `--volume` 后，只挂载 `tests/` 时有 17 项报文件不存在，再挂载 `web/src` 后还有 11 项。原因是部分单测要读取前端源码和冻结契约做静态核对，这两处按设计不在镜像内。处理：执行器同时只读挂载 `tests`、`web/src`、`contracts`。这不是产品代码的问题。
3. **镜像内依赖版本与联调环境不一致。** 首次成功构建时，starlette 解析到 1.10.0、pydantic 解析到 2.14.4，而本机联调和单测用的是 1.0.0 与 2.13.4。处理：在 `deploy/requirements.txt` 中锁定这两个版本后重新构建。

## 尚未覆盖与已知限制

- **纯净 Linux 与多次演练。** 本次只在 Windows 的 Docker Desktop 上执行了一次完整流程，由 DP-02 承担。
- **基础镜像来源。** 6 个基础镜像来自镜像站 `docker.1ms.run`，digest 是镜像站返回的值，没有与 Docker Hub 的官方 digest 核对。DP-02 应在能访问官方仓库的环境拉取，或核对 digest。
- **传递依赖未完全锁定。** `deploy/requirements.txt` 只锁定了直接依赖以及 starlette、pydantic，其余依赖在构建时解析。镜像内单测 202 项通过，说明当前解析结果与测试套件兼容，但不能保证下次构建解析到相同的版本。
- **存储。** MySQL 与 Redis 未被应用使用，应用数据在 SQLite 文件中。
- **健康端点的数据库检查。** `/api/v1/health` 返回的 `database: ok` 是代码中的固定值，没有实际探测数据库。
- **状态推送。** worker 进程写入的记录不会经 API 进程的 WebSocket 推送，前端依靠轮询补拉。
- **端口与加密。** compose 沿用脚手架的做法，把 api 的 8000 端口也发布到宿主机；入口没有配置 HTTPS。
- **文档中的旧变量名。** `docs/平台接入准备清单.md` 仍写着 `DINGTALK_CLIENT_ID` 等名称，运行时不读取这些名称。本任务没有修改该文档。

## 复现步骤

```bash
cp .env.example .env            # 填写 MYSQL_* 四项与管理员口令
docker compose build --no-cache
docker compose up -d --wait --wait-timeout 300
docker compose ps
```

也可以直接执行 `python scripts/deploy_health_check.py`，它会依次完成构建、启动、健康检查、冒烟检查、镜像内单测、证据归档和清理。
