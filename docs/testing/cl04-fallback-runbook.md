# CL-04 本地兜底环境运行手册（问答/答辩现场）

- 任务：CL-04 模拟答辩与本地兜底环境
- 用途：决赛现场或答辩前，若真实平台长连接 / 外部环境不可用，用**本地演示模式**快速拉起统一入口；演示模式=隔离演示库 + MockTransport，不连接真实平台，不向任何人发送消息。
- 证据：`.harness/evidence/CL-04/fallback-probe.json`（探针实跑结果）、`docs/testing/cl04-simulated-defense-report.md`。

## 1. 前置

- 仓库根目录：`C:\doc\project\UnifiedMessagesManagement`（或现场 checkout）。
- Python 3.12（本机 `C:\Users\15113\AppData\Local\Programs\Python\Python312\python.exe`；本机默认 python 为 3.14 亦可运行）。
- `web/dist` 已构建：若缺失，在 `web/` 下执行 `npm run build`（依赖已安装）。
- 管理员账号：来自环境变量 `UM_ADMIN_USERNAME` / `UM_ADMIN_PASSWORD`，或本地 `.env`；**不要**把真实口令写入报告、日志或截图。两者都缺省时使用代码内置演示口令（仅演示）。
- 建议使用 8001 端口（真实入口 8000 可并行，互不影响）。

## 2. 一键探针（推荐先跑）

```bash
python scripts/cl04_fallback_probe.py --out .runtime/cl04-fallback-verify.json
```

探针会：自动选空闲端口 → 启动 `python -m src.runtime.demo_serve`（隔离演示库 `.runtime/cl04-fallback.sqlite3` + `web/dist`）→ 等 `/api/v1/health`=200 → 登录 / `auth/me` / `demo/mode` → 注入一条演示消息 → `/api/v1/messages` 可见 → `process` → `/` 静态页 200 → 终止子进程（cleanup）。退出码 0 = 可启动；JSON 内有 started/health_status/login_ok/demo_mode/cleanup。

## 3. 手动启动（答辩现场）

```bash
python -m src.runtime.demo_serve --port 8001 --db .runtime/cl04-fallback.sqlite3 --static web/dist
```

看到 `DEMO_READY url=http://127.0.0.1:8001/` 后，打开浏览器访问 `http://127.0.0.1:8001/`。

健康检查（应返回 200 且 `status=ok`）：

```bash
python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8001/api/v1/health').read().decode())"
```

或在 PowerShell：`Invoke-WebRequest http://127.0.0.1:8001/api/v1/health -UseBasicParsing`。

登录后进入值班台；顶部演示条显示「演示模式 · 合成事件 · MockTransport · 不连接真实平台」。可用「模拟新消息 / 投递重复事件 / 清空重来」演示单一闭环。**演示库与真实库互不相干；reset 只清演示库。**

## 4. 故障切换与清理

| 情况 | 处置 |
|---|---|
| 8001 被占用 | 换端口（如 `--port 8012`），不要 kill 真实入口 8000 |
| `web/dist` 缺失/陈旧 | `cd web && npm run build` |
| 演示库脏 | 使用新 `--db .runtime/cl04-fallback-<时间>.sqlite3`；或调 `POST /api/v1/demo/reset` |
| 演示入口起不来 | 先跑探针看 JSON 的 `error`；确认 `python` 能找到依赖 `fastapi/uvicorn`；仍失败则退回 `--no-ingress` 的真实入口（仅只读/本地库，不连接平台，须 Owner 同意） |
| 结束 | Ctrl+C 停服务；`.runtime/` 已被 `.gitignore` 排除，不提交演示库 |

## 5. 边界（答辩时必须如实说）

- 这是**演示模式**：合成事件经真实 Ingress / 状态机 / SQLite，但平台响应由 MockTransport 模拟；不是真实平台连通或回执验收。
- 真实入口是 `python -m src.runtime.serve --port 8000`（双平台长连接，真实库 `.runtime/unified.sqlite3`）；两者互斥使用、可并存。
- 应用运行时仍是 SQLite WAL；MySQL/Redis 容器未切换接入。AI 为 Mock 供应商离线验证。
- 本地兜底环境没有替代 DP-02 的两次纯净 Linux 部署演练；DP-02 证据针对 PROD 增量前提交包，PROD 后未重跑从零演练。

## 6. 本次实测记录

- 探针实跑 `generated_at=2026-12-17T19:56:43+08:00`，自动端口（见 evidence JSON），`health_status=200`、`login_ok=true`、`demo_mode=true`、`injected_message_id=1`、`messages_after_inject=1`、`status_after_process=processed`、`cleanup=true`、`ok=true`、`duration_seconds≈1.2`。
- 复跑命令：`python scripts/cl04_fallback_probe.py --out .runtime/cl04-fallback-verify.json`（退出码 0）。
