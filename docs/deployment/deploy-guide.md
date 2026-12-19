# DP-03 从零到一部署指南

> 任务：DP-03（G5 / DevOps-Agent）｜ 编写日期：2026-12-14
> 命令来源：DP-02 两次独立干净环境演练的实际执行记录（drill-1 = UMDrill-1C，drill-2 = UMDrill-2B，2026-12-14，部署包提交 d2f6dd6），逐条对应 `.harness/evidence/DP-02/drill-*/steps.tsv`，证据哈希绑定见第 9 节。
> **边界：演练环境为本机全新导入的 WSL2 发行版（Ubuntu 22.04.5 LTS），不等于比赛指定服务器实测；「在指定纯净服务器零依赖启动」的最终确认属决赛现场演示与人工批准范围，本指南不冒充。** 未进行「仅按本文档」的第三次独立演练，复现性由两次演练证据支撑。容器内未配置平台凭据、未连接飞书/钉钉。**2026-12-19 更新（ADR-0006）**：部署包运行时数据库已切换为 MySQL 8.0（compose 的 api/worker 默认连接 mysql 服务，运行时表启动自动创建；SQLite 仅保留用于离线单测与独立演示入口）；两次历史演练针对的是运行时为 SQLite 的提交 d2f6dd6，切换 MySQL 后未重跑纯净 Linux 从零演练；Redis 随包启动并通过健康检查，应用尚未使用 Redis。

## 1. 前置条件

- 纯净 Linux，推荐 Ubuntu 22.04（演练实测版本）；root 或可 sudo；**未预装 Docker**（干净基线）。
- 磁盘 ≥ 10 GB、内存 ≥ 4 GB（六服务：web / api / worker / mysql / redis / nginx）。
- 宿主机端口 **80**（nginx 边缘代理）与 **8000**（api 直连）未被占用。
- 网络可达：apt 镜像源、Docker CE 镜像源、Docker Hub 基础镜像加速、npm registry、PyPI。国内网络按第 2、5、7 节的镜像源选型执行（均为演练实测）。
- 需要 git、curl、python3（第 2 节一并安装）。

干净基线自检（应输出 clean）：

```bash
command -v docker || echo "clean: no docker preinstalled"
cat /etc/os-release
uname -r
```

## 2. 安装 Docker

以下命令与演练 install-docker 阶段逐条一致。最小 rootfs 无 ca-certificates，HTTPS 源会证书校验失败，故引导阶段用 HTTP 镜像源（apt 以 GPG 签名校验包完整性，HTTP 源是标准做法）。apt 镜像源实测选型：tuna 3.88 MB/s > aliyun 0.15 MB/s，tencent 不可达。

```bash
printf 'deb http://mirrors.tuna.tsinghua.edu.cn/ubuntu jammy main restricted universe multiverse\ndeb http://mirrors.tuna.tsinghua.edu.cn/ubuntu jammy-updates main restricted universe multiverse\ndeb http://mirrors.tuna.tsinghua.edu.cn/ubuntu jammy-backports main restricted universe multiverse\ndeb http://mirrors.tuna.tsinghua.edu.cn/ubuntu jammy-security main restricted universe multiverse\n' > /etc/apt/sources.list
apt-get update
apt-get install -y ca-certificates python3 git curl gnupg
install -m 0755 -d /etc/apt/keyrings
curl -fsSL http://mirrors.tuna.tsinghua.edu.cn/docker-ce/linux/ubuntu/gpg -o /tmp/docker.gpg.asc
gpg --batch --yes --dearmor -o /etc/apt/keyrings/docker.gpg /tmp/docker.gpg.asc
echo 'deb [arch=amd64 signed-by=/etc/apt/keyrings/docker.gpg] http://mirrors.tuna.tsinghua.edu.cn/docker-ce/linux/ubuntu jammy stable' > /etc/apt/sources.list.d/docker.list
apt-get update
apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
mkdir -p /etc/docker
printf '{"registry-mirrors":["https://docker.m.daocloud.io"]}\n' > /etc/docker/daemon.json
```

Docker Hub 加速实测：docker.m.daocloud.io 覆盖全部所需基础镜像；docker.1ms.run 拉取卡死，不要使用。

启动 dockerd 两条路径（按环境二选一）：

```bash
# 路径 A：发行版带 systemd（常规纯净服务器推荐）
systemctl enable --now docker
```

```bash
# 路径 B：无 systemd（演练 rootfs 实测路径，手动守护进程）
mountpoint -q /sys/fs/cgroup || mount -t cgroup2 none /sys/fs/cgroup
mkdir -p /var/log
nohup dockerd > /var/log/dockerd.log 2>&1 &
sleep 5
for i in $(seq 1 45); do docker info >/dev/null 2>&1 && break; sleep 2; done
docker info >/dev/null 2>&1
tail -20 /var/log/dockerd.log
docker version
docker compose version
```

## 3. 获取部署包

优先从 GitHub 公开仓库克隆（演练 fetch-package 阶段首选路径）：

```bash
git clone --branch harness/bootstrap https://github.com/265532/UnifiedMessagesManagement.git /opt/umm
cd /opt/umm
git rev-parse HEAD
```

GitHub 不可达时的回退（演练如实记录的偏差路径，local-direct / local-fallback）：从本地已有仓库克隆，**必须记录实际包提交与来源**，不得冒充 GitHub 来源：

```bash
git clone --branch harness/bootstrap /mnt/c/doc/project/UnifiedMessagesManagement /opt/umm
git -C /opt/umm rev-parse HEAD
```

两次最终演练均为 local-direct 取当前本地包 d2f6dd6（当时 GitHub 推送未就绪）；推送恢复后建议以 GitHub 来源复跑一次消除该偏差（非 DoD 必需）。

## 4. 配置凭据

**红线：真实密钥只放本地 `.env` 或环境变量，绝不写入 Git、报告、截图、日志。** `.env` 已被 `.gitignore` 排除。

```bash
cd /opt/umm
cp .env.example .env
tr -dc 'a-f0-9' </dev/urandom | head -c 24
```

编辑 `.env`，必填键如下（值用上面命令生成的一次性随机数或你自己的强口令；演练用一次性随机值，绝不回显到日志）：

| 键 | 填写要求 |
|---|---|
| MYSQL_DATABASE | 建议 umm |
| MYSQL_USER | 建议 umm |
| MYSQL_PASSWORD | 本地随机值，必填 |
| MYSQL_ROOT_PASSWORD | 本地随机值，必填 |
| UM_ADMIN_USERNAME | 入口管理员账号，演练用 admin |
| UM_ADMIN_PASSWORD | 入口管理员口令，必填（正式部署不得使用代码演示口令） |

MySQL 说明：compose 已为 api 与 worker 内置 `UM_DB_BACKEND=mysql`、`MYSQL_HOST=mysql`、`MYSQL_PORT=3306`，并从 `.env` 注入 `MYSQL_DATABASE / MYSQL_USER / MYSQL_PASSWORD`，不需要另填 `UM_DATABASE_URL`。本机直接运行 serve/worker 时，可用 `UM_DATABASE_URL=mysql://用户:口令@主机:端口/库名`，或设置 `UM_DB_BACKEND=mysql` 并填写 `MYSQL_*`；两者都留空才回退 SQLite 文件（只用于离线单测与演示入口）。

平台凭据（DINGTALK_APP_KEY / DINGTALK_APP_SECRET / DINGTALK_CORP_ID / DINGTALK_AGENT_ID / DINGTALK_WEBHOOK_SECRET / FEISHU_APP_ID / FEISHU_APP_SECRET 等）按需填写：某平台留空即不接入该平台，其余功能照常运行。部署演练不配置平台凭据。

## 5. 构建与启动

npm registry **先探测后决策**（12-09 演练失败教训：预设重写 lockfile 到 npmjs 后网络不稳，npm ci 报 "Exit handler never called"）。npmmirror 可达则保留原 lockfile（零偏差）；仅当 npmmirror 不可达且 npmjs 可达时才重写 resolved 主机（tarball 字节一致，sha512 integrity 不变）：

```bash
curl -s -o /dev/null -m 20 -w '%{http_code}\n' https://registry.npmmirror.com/vue
curl -s -o /dev/null -m 20 -w '%{http_code}\n' https://registry.npmjs.org/vue
docker compose build --no-cache
docker compose up -d --wait --wait-timeout 300
docker compose ps
```

六服务与端口（与冻结的 docker-compose.yml 一致）：web、api、worker、mysql、redis、nginx；nginx 发布 `"80:80"`（边缘代理，冒烟入口），api 发布 `"8000:8000"`（直连调试）。构建上下文引用 deploy/api.Dockerfile、deploy/worker.Dockerfile、web/Dockerfile 与 deploy/nginx.conf，配置全部经 `.env` 外部化。

可选偏差（仅当需要镜像内单测全绿时）：DP-01 健康检查器的挂载清单已冻结（tests/web/src/contracts），QA-03 归档比对测试还需要证据文件。在部署克隆内以 override 为 api 补只读证据挂载（compose 自动合并，**不回写仓库冻结文件**）；纯业务部署不需要此步：

```bash
printf 'services:\n  api:\n    volumes:\n      - ./.harness/evidence:/app/.harness/evidence:ro\n' > docker-compose.override.yml
```

## 6. 健康检查与冒烟

方式一（演练实测路径，复用 DP-01 执行器）：健康 + 冒烟 7 项 + worker 补偿 + 镜像内单测 + 清理。**注意：默认结束会清理本次容器与数据卷，保留现场加 `--keep`**：

```bash
python3 scripts/deploy_health_check.py --skip-build --keep
```

方式二（手工逐项冒烟，服务保持运行）：

```bash
curl -fsS http://127.0.0.1/api/v1/health
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1/
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1/api/v1/messages
set -a; . ./.env; set +a
BODY=$(printf '{"username":"%s","password":"%s"}' "${UM_ADMIN_USERNAME:-admin}" "$UM_ADMIN_PASSWORD")
curl -s -o /dev/null -w '%{http_code}\n' -X POST http://127.0.0.1/api/v1/auth/login -H 'Content-Type: application/json' -d "$BODY"
docker compose logs --no-color --tail 30 worker
docker compose ps
```

预期结果（两次演练实测基线）：

1. `/api/v1/health` 经 nginx 边缘代理返回 200 且 body 含 `"status":"ok"`。
2. 首页 `/` 由前端静态站返回 200。
3. 未登录访问 `/api/v1/messages` 返回 401。
4. 管理员登录 `/api/v1/auth/login` 返回 200 并下发会话 Cookie；登录后 `/api/v1/messages` 与 `/api/v1/todos` 返回 200。
5. WebSocket 升级请求经代理到达应用。
6. worker 日志出现至少一轮「补偿完成」。
7. `docker compose ps` 六服务全部 healthy / running（6/6）。

镜像内产品单测（可选，需第 5 节 override 挂载；tests、web/src、contracts 只读挂载进临时容器）：

```bash
docker compose run --rm --no-deps --volume "$PWD/tests:/app/tests:ro" --volume "$PWD/web/src:/app/web/src:ro" --volume "$PWD/contracts:/app/contracts:ro" api python -m unittest discover -s tests -p "test_*.py"
```

预期：当前包 226 项 OK（演练实测；包更新后数量以实际为准）。

## 7. 故障排查

以下条目全部来自演练真实失败历史（见 `docs/testing/deploy-drill-report.md` 第 4 节）或实测选型，未虚构：

1. **npm ci 报 "Exit handler never called"，web 镜像构建失败**
   原因：lockfile 被重写到 npmjs 后网络不稳（12-09 drill-1 原始失败）。
   处理：按第 5 节先探测后决策；npmmirror 可达时保留原 lockfile，重试 `docker compose build --no-cache`。
2. **pip install 读超时（files.pythonhosted.org），worker 镜像构建失败**
   原因：外网不稳，并行演练争抢疑似诱因（12-14 UMDrill-2 首跑与 drill-1 并行时失败）。
   处理：单独串行重跑；必要时更换 PyPI 镜像源（候选方案，演练未实测，须如实标注偏差）。
3. **干净基线守卫误报 docker 已预装（WSL 环境）**
   原因：WSL 默认把 Windows PATH 追加进发行版，Docker Desktop 的 Windows docker.exe 被误判。
   处理：发行版 `/etc/wsl.conf` 设 `[interop] appendWindowsPath=false` 后重启发行版；常规 Linux 服务器无此问题。
4. **镜像内单测 1 项失败（QA-03 归档比对），health-check 退出码 1**
   原因：冻结挂载清单不含 `.harness/evidence`，证据文件缺失（12-14 UMDrill-1 二跑）。
   处理：按第 5 节添加 override 只读证据挂载后重跑；不改冻结的健康检查器与 compose。
5. **端口 80 或 8000 被占用，compose 启动失败**
   原因：宿主机已有服务监听同端口。
   处理：`ss -ltnp` 定位占用进程，停止占用服务或调整 compose 端口映射后重启。
6. **基础镜像拉取卡死或失败**
   原因：Docker Hub 直连不稳；docker.1ms.run 实测卡死。
   处理：确认 `/etc/docker/daemon.json` 的 registry-mirrors 为 docker.m.daocloud.io（实测可用），重启 dockerd 后重试。
7. **MySQL 健康检查超时，`--wait` 300 秒到期**
   原因：首次初始化慢或磁盘 IO 不足。
   处理：`docker compose logs mysql` 查看初始化进度，必要时加大 `--wait-timeout`；仍失败按第 8 节回滚排查。
8. **apt HTTPS 源证书校验失败**
   原因：最小 rootfs 缺 ca-certificates。
   处理：按第 2 节先用 HTTP 镜像源安装 ca-certificates 等基础工具（GPG 签名保证包完整性）。

## 8. 回滚与清理

**警示：`docker compose down -v` 会删除数据卷（api-data 与 mysql-data），数据丢失不可恢复；执行前必须先备份。** 2026-12-19 起应用数据保存在 mysql-data 卷的 MySQL 8.0 中（运行时表由应用启动自动创建）；api-data 卷（挂载于容器 `/app/.runtime`）只保存运行期文件与未启用 MySQL 时的 SQLite 回退文件。

停止服务（保留数据卷，数据不丢）：

```bash
cd /opt/umm
docker compose down
```

回滚到上一版本（先备份，再切换提交重建）：

```bash
docker compose exec mysql mysqldump -u root -p umm > backup-umm.sql
docker compose cp api:/app/.runtime ./runtime-backup
git log --oneline -5
git checkout <上一版本提交>
docker compose build --no-cache
docker compose up -d --wait --wait-timeout 300
curl -fsS http://127.0.0.1/api/v1/health
```

彻底清理（含数据卷，仅限确认不再需要数据时）：

```bash
docker compose down -v
docker compose ps -a
```

演练 teardown 即 `down -v` 全清理（演练数据为一次性随机值，无真实数据）。生产环境回滚后须重跑第 6 节冒烟确认健康。

## 9. 证据绑定与边界

本指南命令来源于 DP-02 两次真实演练，绑定证据如下（SHA-256 为编写时实际文件哈希，证据变更后须重新核对并更新本节）：

- `.harness/evidence/DP-02/drill-1/drill.json`
  SHA-256：`579a5b5d83574450da7fd6209c2018dbf56511adbbcefbf8974d5130355e132d`
  UMDrill-1C，五阶段退出码全 0，六服务 6/6，冒烟 7/7，镜像内 226 OK，failures 为空（0 失败），耗时 390 秒。
- `.harness/evidence/DP-02/drill-2/drill.json`
  SHA-256：`f11ae3d7491ba376a2c1159b1238c6f07995135aaa322f093d1484d078a4a08c`
  UMDrill-2B，五阶段退出码全 0，六服务 6/6，冒烟 7/7，镜像内 226 OK，failures 为空（0 失败），耗时 271 秒。

边界与遗留（与演练报告一致，不夸大）：

- 演练环境为本机 WSL2 全新发行版，内核与比赛指定服务器不同，**不等于**比赛指定服务器实测；最终确认以决赛现场演示与人工批准为准。
- 包来源 local-direct 为当时推送未就绪的如实偏差；GitHub 推送恢复后建议复跑消除。
- 容器未配置平台凭据，飞书/钉钉收发不在部署演练范围。
- 应用运行时数据库：2026-12-19 起为 MySQL 8.0（compose 的 api/worker 默认连接 mysql 服务，`/api/v1/health` 健康端点回报 `database_backend=mysql`）；SQLite 仅保留用于离线单测与独立演示入口 demo_serve；Redis 随包启动并通过健康检查，应用尚未使用 Redis；按最新包未重跑纯净 Linux 从零演练，历史演练证据仍对应运行时为 SQLite 的 d2f6dd6。
- 验证器：`python .harness/scripts/check_deploy_guide.py --min-chars 6000 --min-commands 30 --min-troubleshoot 5`（8 项量化阈值，含本节的哈希绑定核对）。