# DP-02 纯净 Linux 从零部署演练报告

> 任务：DP-02（G5 / DevOps-Agent / human_required=true）｜ 记录日期：2026-12-14
> 结论：两次独立干净环境演练均从零部署成功，六服务全部健康，冒烟 7/7，镜像内产品单测 226 项 OK，worker 补偿循环可见，清理完成。
> **边界：演练环境为本机全新 WSL2 发行版，不等于比赛指定服务器实测；「可在指定纯净服务器零依赖启动」的最终确认属决赛现场演示与人工批准范围，本报告不冒充。**

## 1. 执行记录

| 项目 | 内容 |
|---|---|
| 命令 | 演练执行器：`bash deploy_drill_wsl.sh <证据目录> <编号> <env_id> <包来源>`（五阶段：install-docker / fetch-package / build-or-load / compose-up / health-check）；健康检查复用 DP-01 执行器 `python3 scripts/deploy_health_check.py --skip-build`；验证器：`python .harness/scripts/check_deploy_drill.py --min-drills 2` |
| 退出码 | drill-1 最终演练（UMDrill-1C）五阶段全部 0，组装 0；drill-2 最终演练（UMDrill-2B）五阶段全部 0，组装 0；验证器 8/8（见第 5 节）。先前失败尝试的退出码如实保留于 session.log 与 steps-attempt-*.tsv |
| 环境 | 两次独立干净环境：UMDrill-1C 与 UMDrill-2B，均为 2026-12-14 全新导入的 WSL2 发行版（Ubuntu 22.04.5 LTS，内核 6.18.58.1-microsoft-standard-WSL2，WSL 3.0.5.0），rootfs 同源 ubuntu:22.04（digest sha256:b000e69a…，与 12-09 一致），导入时均无 Docker（干净基线守卫核实）；互不共享文件系统，不触碰用户现有 Ubuntu；已启用 systemd、禁用 Windows PATH 互操作 |
| 时间 | drill-1：2026-12-14T07:56:44Z → 08:03:14Z（390 秒）；drill-2：2026-12-14T08:03:44Z → 08:08:15Z（271 秒）；含先前失败尝试的完整时间线见 session.log |
| 证据路径 | `.harness/evidence/DP-02/drill-1/`（drill.json、session.log、steps.tsv、steps-attempt-*.tsv、import-info*.json、dp01-style-health.json）；`.harness/evidence/DP-02/drill-2/` 同构 |
| 结论 | 两次独立干净环境从零部署均成功：install-docker → fetch-package → build-or-load → compose-up → health-check 全链路退出码 0；web/api/worker/mysql/redis/nginx 6/6 健康；边缘代理链路 HTTP 200；镜像内 226 项产品单测 OK；worker「补偿完成」可见；teardown 完成。部署包为当前本地提交 d2f6dd6（local-direct，偏差见第 3 节） |

## 2. 两次演练结果摘要

| 项 | drill-1（UMDrill-1C） | drill-2（UMDrill-2B） |
|---|---|---|
| 包来源 | local-direct 本地仓库（d2f6dd6） | local-direct 本地仓库（d2f6dd6） |
| 五阶段退出码 | 全 0 | 全 0 |
| 服务健康 | 6/6 | 6/6 |
| 冒烟 | 7/7（含边缘代理 200、未登录 401、登录 200、WS 升级） | 7/7 |
| 镜像内单测 | 226 OK | 226 OK |
| worker 补偿 | 可见 | 可见 |
| 耗时 | 390 秒 | 271 秒 |
| failures | 0（最终尝试） | 0（最终尝试） |

## 3. 部署偏差（如实记录，均不回写仓库冻结文件）

1. **包来源 local-direct**：GitHub 推送尚未就绪（本机代理未运行，Windows 直连被重置；WSL 侧推送 TLS 被中断），两次演练经执行器 local-direct 分支直接克隆本地仓库当前提交 d2f6dd6。与 12-09 的 local-fallback 同类偏差；drill-1 的 UMDrill-1B 尝试曾成功经 GitHub 克隆远端 699c84b（215 项单测）并全绿，该记录保留。
2. **apt / Docker CE 镜像源**：tuna（与 12-09 实测选型一致）；Docker Hub 基础镜像经 docker.m.daocloud.io。
3. **docker-compose.override.yml 证据挂载**：DP-01 健康检查器挂载清单已冻结（tests/web/src/contracts），而 QA-03 归档比对测试需要 `.harness/evidence/QA-03` 证据；在演练克隆内以 override 为 api 服务补只读证据挂载（compose 自动合并）。健康检查器、compose 文件、两个 Dockerfile 均未修改（QA-04 冻结清单绑定）。
4. **禁用 Windows PATH 互操作**：WSL 默认把 Windows PATH 追加进发行版，Docker Desktop 的 Windows docker.exe 会触发干净基线守卫误报；演练发行版以 `wsl.conf [interop] appendWindowsPath=false` 隔离。
5. **npm registry**：本次实测 npmmirror 可达，保留原 lockfile（零偏差）；执行器已改为先探测后决策，不再预设重写。

## 4. 失败历史（不得删除，全部保留）

- **12-09 drill-1 原始尝试（UMDrill-1）**：web 镜像 `npm ci` 报 "Exit handler never called"（当时把 lockfile 重写到 npmjs 后网络不稳），build/compose-up/health-check 失败，六服务 absent。记录：steps-attempt-1786606232.tsv 等。
- **12-14 UMDrill-1 重导入首跑**：干净基线守卫 FATAL（exit 9）——Windows PATH 互操作误报 docker 预装。session.log 保留。
- **12-14 UMDrill-1 二跑**：五阶段跑通但 health-check exit 1——镜像内单测缺 QA-03 证据挂载（215 项中 1 项失败）；GitHub clone 失败回退本地。failures 与日志保留。
- **12-14 UMDrill-1B 三跑**：全绿，但包为远端 699c84b（推送未就绪），非当前本地包；作为有效演练记录保留，最终证据以 UMDrill-1C 为准。
- **12-14 UMDrill-2 首跑（与 drill-1 并行）**：worker 镜像 `pip install` 读超时（files.pythonhosted.org），build exit 1、compose-up exit 1。并行争抢疑似诱因；记录保留。
- 修复后分别在全新 UMDrill-1C / UMDrill-2B 单独重跑成功。**未删除任何失败记录，未以重试成功掩盖首次失败。**

## 5. 验证器复核

`python .harness/scripts/check_deploy_drill.py --min-drills 2`：PASS (8/8)——演练证据 2/2、独立干净环境 2/2、命令记录完整 2/2、健康检查证据 2/2、时间记录 2/2、失败记录保留 1/1、演练报告 1/1、凭据扫描 0 处。

## 6. 边界与遗留

- 演练环境内核与比赛指定服务器不同；本报告与 drill 证据均不冒充比赛指定服务器实测，最终确认以人工批准与决赛现场演示为准。
- 容器内未配置平台凭据，未连接飞书/钉钉；平台收发不在本次演练范围。
- MySQL/Redis 随包启动并通过健康检查，应用数据仍为 api-data 卷中的 SQLite（与 DP-01 口径一致，未冒充已切换）。
- GitHub 推送待本机代理恢复后执行（已获 Owner 批准）；推送后建议以 GitHub 来源复跑一次以消除 local-direct 偏差（非 DoD 必需）。
- DP-02 human_required=true：verify 须 `--human-approved-by "廖俊健"`，AI 不得代填；本报告提交后等待 Owner 审阅批准。