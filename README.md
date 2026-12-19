# UnifiedMessagesManagement

多平台连接器与统一消息管理：在统一 Web 入口完成飞书、钉钉等平台的消息接收、集中展示、处理、回复和状态回流，并提供可独立部署的比赛作品。

## 项目 Harness

本仓库包含工具无关的 Harness 工程。DeepSeek Harness、WorkBuddy、其他 IDE Agent 或人工都使用同一份任务状态、角色权限、验证规则与交接协议，不依赖某个聊天会话的记忆。

### 初始化

需要 Python 3.12+。先激活符合要求的虚拟环境并安装运行依赖；`python .harness/scripts/harness.py doctor` 会检查解释器版本与关键依赖。

```bash
python -m pip install -r deploy/requirements.txt
```

```bash
# Linux / macOS / Git Bash
./init.sh

# Windows PowerShell
./init.ps1
```

或直接运行：

```bash
python .harness/scripts/harness.py bootstrap
python .harness/scripts/harness.py status
```

### 每个 AI 会话的入口

1. 阅读 `AGENTS.md` 和对应 `.harness/roles/*.md`。
2. 运行 `doctor`、`validate`、`status`，查看 Git 日志和 `.harness/progress.md`。
3. 只领取一个已解锁任务；`verification.ready=false` 时先补验证规则。
4. 用实际文件和可重跑命令验证，不手工修改 `passes`。
5. 更新交接并小步提交；未经明确批准不 push、不发布、不向真实用户发消息。

### 常用命令

以下命令中的 `python` 指已激活且装好 `deploy/requirements.txt` 的 Python 3.12+ 环境。

```bash
python .harness/scripts/harness.py status
python .harness/scripts/harness.py verify TASK_ID
python .harness/scripts/harness.py gate G1
python .harness/scripts/harness.py ci
python -m unittest discover -s .harness/scripts -p "test_*.py"
```

人工任务额外使用 `--human-approved-by "真实姓名"`。DSH 角色与结构化输出映射见 `.harness/dsh/README.md`。

**外部信任锚**：GitHub 的 `main` 分支应启用强制 PR、CODEOWNERS Owner 审查和 `harness` 必需状态检查，配置见 `.github/CODEOWNERS`。CI 会运行 `history <BASE> HEAD`，把每个 `passes=false→true` 状态变化绑定到 Git 提交和独立证据；仓库内文件不能替代分支保护。

## 应用启动

技术栈按 ADR-0001 的方案 A：Vue 3 + TypeScript + Vite + Element Plus；Python 3.12 + FastAPI + SQLAlchemy 2 + Alembic；REST / OpenAPI 3.1 + WebSocket；Docker Compose + Nginx。2026-12-19 起运行时数据库为 MySQL 8.0（ADR-0006）：Compose 的 api/worker 默认连接 mysql 服务（`UM_DB_BACKEND=mysql`，运行时表启动自动创建），SQLite 仅保留用于离线单测与独立演示入口 demo_serve；Redis 7 容器随部署包启动并通过健康检查，应用尚未使用 Redis。

### 容器方式

```bash
cp .env.example .env      # 仅本地填写真实凭据，.env 不入库
docker compose up -d --build
docker compose ps
```

启动后打开 `http://127.0.0.1/`（nginx 的 80 端口），健康检查地址是 `http://127.0.0.1/api/v1/health`。管理员账号取自 `.env` 的 `UM_ADMIN_USERNAME` 与 `UM_ADMIN_PASSWORD`；都不填写时使用代码内置的演示口令，正式部署必须填写。

### 本机直接运行

需要 Python 3.12 及以上，运行依赖见 `deploy/requirements.txt`；前端页面需要先在 `web/` 目录执行 `npm run build`。

```bash
python -m src.runtime.serve                 # 未配置 MySQL 环境变量时回退 SQLite 文件
python -m src.runtime.serve --no-ingress    # 只启动接口，不连接平台
UM_DATABASE_URL="mysql://用户:口令@127.0.0.1:3306/库名" python -m src.runtime.serve   # 本机直连 MySQL
python -m unittest discover -s tests -p "test_*.py"
UM_TEST_MYSQL_URL="mysql://用户:口令@127.0.0.1:3306/测试库" python -m unittest tests.test_mysql_backend   # 真实 MySQL 集成用例
```

### 当前状态

- `.env.example` 只保留键名与两个非敏感默认值；Token、Secret、口令只来自本地 `.env` 或环境变量。
- 平台接入使用长连接：钉钉 Stream 与飞书长连接，不需要公网回调地址。某个平台的凭据留空时，该平台不接入，其余功能照常运行。
- **当前状态**（2026-12-17 深夜快照）：`python .harness/scripts/harness.py status` 为 **38/38 通过**；G0~G7 质量门全闭（G5=5/5，G6=4/4）。CL-02 演示视频（350.1 秒 demo 模式单一闭环，SHA-256 `1242133a…`）、CL-04（15 题模拟答辩 + 本地兜底探针）与 IM-07 可选 AI 摘要均已通过；全部任务完成。
- **已执行的验证**（证据在 `.harness/evidence/`）：2026-12-07 使用仓库内的连接器完成飞书群、钉钉群与钉钉单聊的真实收发，平台均返回成功；2026-12-09 在本机执行 `docker compose build --no-cache` 与 `docker compose up -d --wait`，退出码均为 0，6 个服务就绪，冒烟检查 7 项通过；2026-12-14 完成两次纯净 WSL2 从零部署演练与部署指南（DP-02/DP-03）；2026-12-15 完成全链路真机复跑（三链路 replied + 双平台回执查询 available）、文件/图片发送四腿实测（钉钉 sampleFile/sampleImageMsg errcode=0、飞书 file/image code=0）与回执主动查询接线（PROD-01）、已读语义核实（PROD-04）；2026-12-16~17 完成 PROD-03 桌面通知、PROD-05 历史归档视图、PROD-06 AI 供应商管理（Mock 供应商离线验证）与 ENH-01 三栏值班台/双主题重档，并完成真机 Chrome 只读联调（登录、三栏、点选、归档空态、AI 面板只读、主题切换）与两处样式修复；2026-12-17 晚 CL-02 350.1 秒单一闭环演示录屏（demo 模式）与 CL-04 模拟答辩/本地兜底探针（8/8）通过，G6 4/4 闭合；答辩发现的口径缺口见 `docs/testing/cl04-simulated-defense-report.md`；IM-07 可选 AI 摘要通过（复用 PROD-06，第三平台未实现；详见 `docs/testing/im07-ai-summary-report.md`）。
- **已知边界**：运行时数据库已于 2026-12-19 切换接入 MySQL 8.0（compose 的 api/worker 默认连接 mysql 服务，健康端点回报 `database_backend=mysql`；SQLite 仅保留用于离线单测与 demo_serve 演示入口）；Redis 仍仅随 Compose 启动并通过健康检查、应用尚未使用；容器内未配置平台凭据，平台收发没有在容器内验证；PROD-03/05/06 与 ENH-01 的真机验证仅到只读联调，写操作与真实供应商调用未验证；CL-04 答辩发现 cursor 回填未生效、dead 运行时未闭环、DP-02 为旧版本演练等，详见 `docs/testing/cl04-simulated-defense-report.md`（未扩范围修复）；数据库切换后按最新包未重跑纯净 Linux 从零部署演练。
- 分支保护：目标配置为 `main` 强制 PR + CODEOWNERS Owner 审查（见上文「外部信任锚」）；远端实际启用状态未在仓库内核验，默认分支仍是 `main`，提交材料宜使用 `harness/bootstrap` 分支链接。

## 文档与当前计划

- `docs/submissions/release/`：初赛提交包（需求、原型、数据库、接口、验证、可行性与运行说明）。
- `contracts/` 与 `docs/design/`：G2 可执行契约和设计交付物。
- `docs/testing/` 与 `docs/deployment/`：测试记录和部署健康检查报告。
- `.harness/execution-plan.json`：当前执行计划；`.harness/progress.md`：最近一次交接。
- `docs/index.md`、`docs/harness-design.md`、`docs/需求分析文档.md`：早期计划、Harness 架构与需求基线候选。

**38/38 全部任务通过、G0~G7 门禁全闭。** 任务状态以 `python .harness/scripts/harness.py status` 的实时输出为准。
