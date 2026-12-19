#!/usr/bin/env python3
"""DP-01 构建与健康检查执行器：真实运行 docker compose 构建、启动与健康检查，并归档证据。

用法（仓库根目录，先按 docker-compose.yml 顶部说明准备好本地 .env）：
  python scripts/deploy_health_check.py              # 构建、启动、检查、归档，然后清理本次容器与数据卷
  python scripts/deploy_health_check.py --keep       # 结束后保留本次启动的容器与数据卷
  python scripts/deploy_health_check.py --skip-build # 复用已有镜像，只启动与检查

职责边界：
- 只执行并如实记录。任何一步失败都会以非 0 的 exit_code、ok=false 写进证据，脚本不会被
  改写成通过；脚本退出码 0 仅表示本次构建、启动、健康检查与冒烟全部达到预期。
- 清理步骤只删除本 compose 项目（目录名派生）本次创建的容器与数据卷，不触碰其他 Docker 资源。
- 应用以本地 .env 中的配置启动；证据只登记状态码与状态，不登记 .env 的任何取值。
- 本脚本在本机的运行结果不等于「纯净 Linux 从零部署演练」，后者由 DP-02 承担。
"""

from __future__ import annotations

import argparse
import json
import platform
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE_FILE = ROOT / ".harness" / "evidence" / "DP-01" / "build-health.json"
SERVICES = ("web", "api", "worker", "mysql", "redis", "nginx")
REQUIRED_HEALTHY = ("api", "mysql", "redis", "nginx")
BASE_IMAGES = ("python:3.12-slim", "node:22-alpine", "nginx:alpine", "nginx:stable", "mysql:8.0", "redis:7")
REQUIRED_ENV = ("MYSQL_DATABASE", "MYSQL_USER", "MYSQL_PASSWORD", "MYSQL_ROOT_PASSWORD")
BASE_URL = "http://127.0.0.1"  # nginx 的 80 端口发布在宿主机
BUILD_TIMEOUT = 1800
UP_TIMEOUT = 420
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def load_env(path: Path) -> dict[str, str]:
    """读取本地 .env（KEY=VALUE）；只在本进程内使用，不输出任何取值。"""
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def redact(text: str, env: dict[str, str]) -> str:
    """把 .env 中的敏感取值从命令输出里抹掉，避免任何凭据进入证据。"""
    for key, value in env.items():
        if value and len(value) >= 8 and re.search(r"PASSWORD|SECRET|TOKEN|KEY", key):
            text = text.replace(value, "***")
    return text


def run(command: list[str], timeout: int, env: dict[str, str], tail_lines: int = 40) -> dict:
    started = time.monotonic()
    record: dict = {"command": " ".join(command)}
    try:
        completed = subprocess.run(
            command, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout,
        )
        record["exit_code"] = completed.returncode
        output = (completed.stdout or "") + (completed.stderr or "")
    except subprocess.TimeoutExpired as exc:
        record["exit_code"] = "timeout"
        output = exc.stdout or ""
        output = output.decode("utf-8", "replace") if isinstance(output, bytes) else output
    except OSError as exc:
        record["exit_code"] = "not-started"
        output = str(exc)
    record["seconds"] = round(time.monotonic() - started, 1)
    lines = [line for line in ANSI.sub("", output).splitlines() if line.strip()]
    record["tail"] = redact("\n".join(lines[-tail_lines:]), env)
    return record


def git(*args: str) -> str:
    try:
        return subprocess.run(
            ["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=20,
        ).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def service_states() -> list[dict]:
    """逐个服务读取容器状态与 Docker 健康检查结果。"""
    entries: list[dict] = []
    for name in SERVICES:
        container = run(["docker", "compose", "ps", "-q", name], 60, {})
        container_id = (container.get("tail") or "").strip().splitlines()[-1] if container.get("tail") else ""
        entry: dict = {"service": name, "required": name in REQUIRED_HEALTHY, "source": "docker inspect"}
        if not container_id:
            entry.update(ok=False, state="absent", health="none")
        else:
            state = run(
                ["docker", "inspect", "--format",
                 "{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}",
                 container_id],
                60, {},
            )
            parts = (state.get("tail") or "").strip().split()
            entry["state"] = parts[0] if parts else "unknown"
            entry["health"] = parts[1] if len(parts) > 1 else "none"
            # 没有定义健康检查的服务以「正在运行」为准；定义了则以 Docker 判定为准
            entry["ok"] = (
                entry["state"] == "running"
                and (entry["health"] == "healthy" or (entry["health"] == "none" and not entry["required"]))
            )
        entries.append(entry)
    return entries


def http(method: str, path: str, env: dict[str, str], cookie: str = "", body: dict | None = None) -> dict:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if cookie:
        headers["Cookie"] = cookie
    request = urllib.request.Request(BASE_URL + path, data=data, method=method, headers=headers)
    record: dict = {"method": method, "path": path}
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            record["status"] = response.status
            record["body"] = redact(response.read(20000).decode("utf-8", "replace"), env)
            record["set_cookie"] = response.headers.get("Set-Cookie", "")
    except urllib.error.HTTPError as error:
        record["status"] = error.code
        record["body"] = redact(error.read(20000).decode("utf-8", "replace"), env)
    except (urllib.error.URLError, OSError, TimeoutError) as error:
        record["status"] = None
        record["body"] = redact(str(error), env)
    return record


def websocket_handshake() -> dict:
    """经 nginx 发起 /ws/v1 升级请求：未带会话时应由应用拒绝，而不是代理层报错。"""
    record: dict = {"method": "GET", "path": "/ws/v1", "note": "WebSocket 升级请求（未带会话 Cookie）"}
    request = (
        "GET /ws/v1 HTTP/1.1\r\nHost: 127.0.0.1\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
        "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\nSec-WebSocket-Version: 13\r\n\r\n"
    )
    try:
        with socket.create_connection(("127.0.0.1", 80), timeout=15) as client:
            client.sendall(request.encode("ascii"))
            status_line = client.recv(1024).decode("latin-1").split("\r\n", 1)[0]
        record["status_line"] = status_line
        # 101 表示已升级；403 表示请求到达应用后被应用拒绝。两者都证明代理转发了升级请求
        record["ok"] = status_line.startswith("HTTP/1.1 101") or status_line.startswith("HTTP/1.1 403")
    except OSError as error:
        record["status_line"] = ""
        record["error"] = str(error)
        record["ok"] = False
    return record


def smoke_checks(env: dict[str, str]) -> list[dict]:
    username = env.get("UM_ADMIN_USERNAME") or "admin"
    password = env.get("UM_ADMIN_PASSWORD") or ""
    checks: list[tuple[str, dict, int]] = []

    health = http("GET", "/api/v1/health", env)
    health_body = health.get("body", "").replace(" ", "")
    health["ok"] = (
        health.get("status") == 200
        and '"status":"ok"' in health_body
        and '"database":"ok"' in health_body
        and '"database_backend":"mysql"' in health_body
    )
    checks.append(("边缘代理可达应用健康端点（database=ok，backend=mysql）", health, 200))

    index = http("GET", "/", env)
    index["body"] = "<html 省略>" if index.get("status") == 200 else index.get("body", "")
    checks.append(("首页由前端静态站返回", index, 200))

    anonymous = http("GET", "/api/v1/messages", env)
    checks.append(("未登录访问受保护接口返回 401", anonymous, 401))

    login = http("POST", "/api/v1/auth/login", env, body={"username": username, "password": password})
    cookie = (login.get("set_cookie") or "").split(";", 1)[0]
    login.pop("set_cookie", None)
    login.pop("body", None)
    checks.append(("管理员登录", login, 200))

    results: list[dict] = []
    for name, record, expected in checks:
        record = dict(record)
        record["name"] = name
        record["expected_status"] = expected
        record["ok"] = record.get("status") == expected and record.get("ok", True)
        if record.get("status") != expected:
            record["ok"] = False
        results.append(record)

    for name, path in (("登录后拉取消息列表", "/api/v1/messages"), ("登录后拉取待办聚合", "/api/v1/todos")):
        record = http("GET", path, env, cookie=cookie)
        record.pop("body", None)
        results.append({
            "name": name, "method": "GET", "path": path, "status": record.get("status"),
            "expected_status": 200, "ok": record.get("status") == 200,
        })
    handshake = websocket_handshake()
    handshake["name"] = "WebSocket 升级请求经代理到达应用"
    results.append(handshake)
    return results


def worker_loop_seen(env: dict[str, str]) -> dict:
    logs = run(["docker", "compose", "logs", "--no-color", "--tail", "30", "worker"], 60, env)
    return {
        "ok": logs.get("exit_code") == 0 and "补偿完成" in (logs.get("tail") or ""),
        "note": "worker 日志中出现至少一轮「补偿完成」",
        "tail": logs.get("tail", ""),
    }


def image_unit_tests(env: dict[str, str]) -> dict:
    """把 tests/ 只读挂进 api 镜像运行产品单测：证明镜像内解析到的依赖版本与测试套件兼容。"""
    # 单测会读取前端源码与冻结契约做静态核对，这两处不在镜像内，只读挂载进临时容器
    volumes = [
        f"{ROOT / 'tests'}:/app/tests:ro",
        f"{ROOT / 'web' / 'src'}:/app/web/src:ro",
        f"{ROOT / 'contracts'}:/app/contracts:ro",
        f"{ROOT / '.harness' / 'evidence' / 'QA-03'}:/app/.harness/evidence/QA-03:ro",
    ]
    command = ["docker", "compose", "run", "--rm", "--no-deps"]
    for volume in volumes:
        command += ["--volume", volume]
    result = run(
        command + ["api", "python", "-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py"],
        900, env, tail_lines=12,
    )
    result["command"] = result["command"].replace(str(ROOT), "<仓库根目录>")
    tail = result.get("tail") or ""
    ran = re.search(r"Ran (\d+) tests?", tail)
    result["tests"] = int(ran.group(1)) if ran else 0
    result["ok"] = (
        result.get("exit_code") == 0
        and bool(ran)
        and re.search(r"OK(?: \(skipped=\d+\))?\s*$", tail) is not None
    )
    result["note"] = (
        "在 api 镜像内（Linux / Python 3.12 / 镜像内依赖）运行 tests/ 产品单测；"
        "tests、web/src、contracts 与 QA-03 证据为只读挂载；真实 MySQL 集成用例需 UM_TEST_MYSQL_URL，镜像内默认跳过"
    )
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="DP-01 构建与健康检查执行器")
    parser.add_argument("--keep", action="store_true", help="结束后保留本次创建的容器与数据卷")
    parser.add_argument("--skip-build", action="store_true", help="跳过构建，复用已有镜像")
    args = parser.parse_args(argv)

    env_path = ROOT / ".env"
    env = load_env(env_path)
    missing = [key for key in REQUIRED_ENV if not env.get(key)]
    if missing:
        print(f"本地 .env 缺少必填项: {', '.join(missing)}（先 cp .env.example .env 并填写）", file=sys.stderr)
        return 2

    script_args = [arg for arg in (argv if argv is not None else sys.argv[1:])]
    meta = {
        "command": "python scripts/deploy_health_check.py" + ("".join(f" {arg}" for arg in script_args)),
        "environment": (
            f"{platform.system()} {platform.release()} ({platform.machine()}); "
            f"Python {platform.python_version()}; Docker Desktop（Linux 容器）"
        ),
        "docker_version": (run(["docker", "version", "--format", "client={{.Client.Version}} server={{.Server.Version}}"], 60, {}).get("tail") or ""),
        "compose_version": (run(["docker", "compose", "version", "--short"], 60, {}).get("tail") or ""),
        "git_head": git("rev-parse", "HEAD"),
        "working_tree_dirty": bool(git("status", "--porcelain")),
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "platform_credentials": "未配置（容器内 adapters=none，本次不连接任何平台）" if not (
            env.get("DINGTALK_APP_KEY") or env.get("FEISHU_APP_ID")
        ) else "已配置（本次只做健康与冒烟检查，未收发平台消息）",
        "base_images": {},
        "limitations": [
            "本机构建与启动通过不等于纯净 Linux 从零部署演练（DP-02 承担）",
            "运行时数据库为 MySQL（api 健康端点回报 database_backend=mysql，运行时表由应用启动时自动创建）；SQLite 仅用于离线单测与独立演示入口；Redis 随包启动并通过健康检查，应用尚未使用 Redis",
            "未连接飞书或钉钉：容器内未配置平台凭据，平台收发链路不在本次验证范围内",
        ],
    }
    for image in BASE_IMAGES:
        record = run(["docker", "image", "inspect", "--format", "{{json .RepoDigests}}", image], 60, {})
        meta["base_images"][image] = (record.get("tail") or "").strip() or "未找到"

    steps: dict = {}
    steps["build"] = (
        {"command": "docker compose build（已跳过：--skip-build）", "exit_code": 0, "seconds": 0, "tail": ""}
        if args.skip_build
        else run(["docker", "compose", "build", "--no-cache"], BUILD_TIMEOUT, env)
    )
    if steps["build"].get("exit_code") == 0:
        steps["up"] = run(
            ["docker", "compose", "up", "-d", "--wait", "--wait-timeout", "300"], UP_TIMEOUT, env
        )
    else:
        steps["up"] = {"command": "docker compose up（未执行：构建失败）", "exit_code": "skipped"}

    health: list[dict] = []
    smoke: list[dict] = []
    worker: dict = {"ok": False, "note": "未执行"}
    image_tests: dict = {"ok": False, "note": "未执行"}
    if steps["up"].get("exit_code") == 0:
        health = service_states()
        smoke = smoke_checks(env)
        worker = worker_loop_seen(env)
        image_tests = image_unit_tests(env)
    elif steps["up"].get("exit_code") != "skipped":
        # 启动未全部就绪：仍如实记录各服务当时的状态，便于定位
        health = service_states()
    else:
        health = [{"service": name, "required": name in REQUIRED_HEALTHY, "ok": False, "state": "not-checked"}
                  for name in SERVICES]

    images = run(["docker", "compose", "images", "--format", "json"], 60, env)
    steps["teardown"] = (
        {"command": "docker compose down（已保留：--keep）", "exit_code": 0}
        if args.keep
        else run(["docker", "compose", "down", "-v", "--remove-orphans"], 300, env)
    )

    evidence = {
        "meta": meta,
        "build": steps["build"],
        "up": steps["up"],
        "health": health,
        "worker": worker,
        "image_tests": image_tests,
        "smoke": smoke,
        "images": images.get("tail", ""),
        "teardown": steps["teardown"],
    }
    EVIDENCE_FILE.parent.mkdir(parents=True, exist_ok=True)
    EVIDENCE_FILE.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")

    required_ok = [entry for entry in health if entry["required"] and entry["ok"]]
    smoke_ok = [entry for entry in smoke if entry["ok"]]
    passed = (
        steps["build"].get("exit_code") == 0
        and steps["up"].get("exit_code") == 0
        and len(required_ok) == len(REQUIRED_HEALTHY)
        and len(smoke_ok) == len(smoke)
        and smoke
        and worker["ok"]
        and image_tests["ok"]
    )
    print(f"build exit_code={steps['build'].get('exit_code')} up exit_code={steps['up'].get('exit_code')}")
    print(
        f"healthy(required) {len(required_ok)}/{len(REQUIRED_HEALTHY)} smoke {len(smoke_ok)}/{len(smoke)} "
        f"worker={worker['ok']} image_tests={image_tests.get('ok')} tests={image_tests.get('tests')}"
    )
    print(f"evidence: {EVIDENCE_FILE.relative_to(ROOT).as_posix()}")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
