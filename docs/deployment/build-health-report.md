# DP-01 构建与健康检查报告

## 结论

- 2026-12-19 在本机真实执行了：从零构建 3 个镜像（`--no-cache`），启动 6 个服务，健康检查 6/6 通过（必需的 api/mysql/redis/nginx 4 项全部 healthy），冒烟 7/7 通过，在 api 镜像内运行产品单测 282 项通过（2 项真实 MySQL 集成用例因镜像内未注入 `UM_TEST_MYSQL_URL` 按设计跳过），随后清理本次创建的容器与数据卷。这是 MySQL 运行时切换（ADR-0006）后的部署包复跑。
- 这只说明部署包在本机可以构建并启动。**本机通过不等于纯净 Linux 从零部署演练**，「纯净 Linux 从零部署演练至少两次」由 DP-02（人工任务）承担；DP-02 的两次演练针对运行时仍为 SQLite 的旧提交包，切换 MySQL 后尚未重跑从零演练。
- 本次没有连接飞书或钉钉：容器内未配置平台凭据，健康端点返回 `adapters=none`。平台收发链路不在本次验证范围内。
- 运行时数据库为 MySQL 8.0：compose 的 api/worker 通过 `UM_DB_BACKEND=mysql` 连接随包 mysql 服务，运行时表由应用首次连接时自动创建；健康端点实际执行 `SELECT 1` 并回报 `database=ok`、`database_backend=mysql`。SQLite 仅保留用于离线单测与独立演示入口 demo_serve。Redis 随包启动并通过健康检查，应用尚未使用 Redis。

## 环境

| 项目 | 取值 |
|---|---|
| 操作系统 | Windows 11（AMD64） |
| Docker | Docker Desktop 29.3.0（client=29.3.0 server=29.3.0），Linux 容器 |
| Compose | v5.1.0 |
| 执行器解释器 | Python 3.12.10（`scripts/deploy_health_check.py`） |
| 镜像内解释器 | Python 3.12（`python:3.12-slim`） |
| Git HEAD（执行时） | `31d455b834c8b3d759c6770633d3f96690cc2c5e`，工作区含尚未提交的 MySQL 迁移改动 |
| 平台凭据 | 未配置（执行期间使用临时 `.env`，仅含管理员口令与 MySQL 四项，执行后恢复原 `.env`） |

## 命令与退出码

一键执行器：`python scripts/deploy_health_check.py`，最终一次运行退出码 0。它按顺序执行下表中的步骤，并把结果写入证据文件。

| 步骤 | 命令 | 退出码 | 用时 |
|---|---|---|---|
| 拉取基础镜像 | `docker pull` 6 个官方镜像名（经本机 registry mirror 加速） | 0 | 未单独计时 |
| 构建 | `docker compose build --no-cache` | 0 | 58.9 秒 |
| 启动并等待就绪 | `docker compose up -d --wait --wait-timeout 300` | 0 | 37.6 秒 |
| 健康检查 | `docker compose ps -q <服务>` 与 `docker inspect`（逐个服务） | 0 | 未单独计时 |
| 冒烟检查 | 经 `http://127.0.0.1` 的 HTTP 请求与一次 WebSocket 升级请求 | 7/7 符合预期 | 未单独计时 |
| 镜像内单测 | `docker compose run --rm --no-deps --volume <仓库根目录>\tests:/app/tests:ro --volume <仓库根目录>\web\src:/app/web/src:ro --volume <仓库根目录>\contracts:/app/contracts:ro --volume <仓库根目录>\.harness\evidence\QA-03:/app/.harness/evidence/QA-03:ro api python -m unittest discover -s tests -p test_*.py` | 0 | 3.1 秒 |
| 清理 | `docker compose down -v --remove-orphans` | 0 | 未单独计时 |

基础镜像由本机 Docker 的 registry mirror 拉取（`docker pull` 退出码均为 0），其中 `mysql:8.0` 使用本机既有镜像（digest 已登记在证据中）。

## 健康检查

判定来源是 Docker 的健康检查结果（`docker inspect` 读取的 `.State.Health.Status`）。

| 服务 | 容器状态 | 健康检查结果 | 检查方式 |
|---|---|---|---|
| api | running | healthy | 镜像内 `HEALTHCHECK` 请求 `/api/v1/health`（实际探测数据库后返回 200） |
| mysql | running | healthy | 经 TCP 执行 `mysqladmin ping` |
| redis | running | healthy | `redis-cli ping` |
| nginx | running | healthy | 容器内 `curl` 请求 `/api/v1/health`，同时验证反向代理链路 |
| web | running | healthy | 容器内 `wget` 请求首页 |
| worker | running | 未定义健康检查 | 以「正在运行」加日志中出现「补偿完成」为准（两轮 `receipt_timeouts=0 confirmed=0`，间隔 15 秒） |

冒烟检查全部经过宿主机的 80 端口，也就是先经过边缘代理：

| 检查 | 结果 |
|---|---|
| `GET /api/v1/health` | 200，`status=ok`，`database=ok`，`database_backend=mysql`，`adapters=none` |
| `GET /` | 200，由前端静态站返回 |
| 未登录 `GET /api/v1/messages` | 401 |
| `POST /api/v1/auth/login`（管理员账号） | 200 |
| 登录后 `GET /api/v1/messages` | 200 |
| 登录后 `GET /api/v1/todos` | 200 |
| `/ws/v1` 的 WebSocket 升级请求（未带会话） | `403 Forbidden`，说明请求已经代理到达应用并被应用拒绝 |

## 证据路径

- 证据文件：`.harness/evidence/DP-01/build-health.json`
- SHA-256：`dc72451aa307911d74d987d1c81cfa14959880458c99ec474d34445a29de2002`
- 证据由执行器自动写入，包含构建、启动、逐服务健康状态、冒烟结果、镜像内单测结果、清理结果，以及 6 个基础镜像的 digest。
- 证据只登记状态码和状态，不含 `.env` 的任何取值。
- 证据文件内容变更后，必须重新执行并在本节更新哈希。

## 过程中的失败记录

本次 MySQL 迁移复跑与历史轮次的不通过均记录如下，均已在部署包或执行器中修正：

1. **首轮镜像内单测失败（2026-12-19）。** 282 项中 1 项失败：`test_qa_e2e` 需要读取 `.harness/evidence/QA-03/e2e-walkthrough.json`，而执行器未挂载该证据目录（历史 DP-01 成功记录早于该用例引入，未暴露）。处理：执行器增加 `.harness/evidence/QA-03` 只读挂载；同时让执行器接受 `OK (skipped=2)`（真实 MySQL 集成用例默认跳过），重跑退出码 0。
2. **第一次构建退出码 1（2026-12-09）。** Dockerfile 第一行的 `# syntax=docker/dockerfile:1` 指令会让构建器从 Docker Hub 拉取构建前端镜像，本机无法直连。处理：三个 Dockerfile 都去掉了这一行。
3. **镜像内单测一度无法运行或报错（2026-12-09）。** 先是不支持 `--mount`，改 `--volume` 后缺少前端源码与冻结契约导致 17+11 项报文件不存在。处理：执行器只读挂载 `tests`、`web/src`、`contracts`（本次再补 QA-03 证据目录）。
4. **镜像内依赖版本与联调环境不一致（2026-12-09）。** 处理：在 `deploy/requirements.txt` 中锁定 starlette 与 pydantic，本轮新增锁定 `PyMySQL==1.1.1` 与 `cryptography==46.0.5`。

## 尚未覆盖与已知限制

- **纯净 Linux 与多次演练。** 本次只在 Windows 的 Docker Desktop 上执行完整流程；DP-02 的两次 WSL2 演练早于 MySQL 切换，本机通过不等于纯净 Linux 从零演练。
- **基础镜像来源。** 本机通过 registry mirror 拉取，digest 为 mirror 返回值，未与 Docker Hub 官方 digest 逐一核对。
- **传递依赖未完全锁定。** `deploy/requirements.txt` 锁定直接依赖（含本轮新增的 MySQL 驱动与认证依赖），其余依赖在构建时解析；镜像内单测 282 项通过说明当前解析结果与测试套件兼容。
- **存储。** 运行时为 MySQL 8.0（api/worker 已接入，冒烟验证 `database_backend=mysql`）；SQLite 仅用于离线单测与 demo_serve 演示入口；Redis 尚未被应用使用。
- **状态推送。** worker 进程写入的记录不会经 API 进程的 WebSocket 推送，前端依靠轮询补拉。
- **端口与加密。** compose 把 api 的 8000 端口也发布到宿主机；入口没有配置 HTTPS。
- **文档中的旧变量名。** `docs/平台接入准备清单.md` 仍写着 `DINGTALK_CLIENT_ID` 等名称，运行时不读取这些名称；本任务没有修改该文档。

## 复现步骤

```bash
cp .env.example .env            # 填写 MYSQL_* 四项与管理员口令
docker compose build --no-cache
docker compose up -d --wait --wait-timeout 300
docker compose ps
```

也可以直接执行 `python scripts/deploy_health_check.py`，它会依次完成构建、启动、健康检查、冒烟检查、镜像内单测、证据归档和清理。