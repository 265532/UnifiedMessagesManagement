#!/usr/bin/env python3
"""CL-04 本地兜底环境探针：启动隔离演示入口并实测可启动、可登录、可注入。

默认行为：
  1. 选择本机空闲端口，启动 `python -m src.runtime.demo_serve`（隔离演示库 + MockTransport）；
  2. 等 /api/v1/health = 200；
  3. 登录、/api/v1/auth/me、/api/v1/demo/mode、demo/inject、/api/v1/messages、process 各走通；
  4. 终止子进程并清理（cleanup=true），把结果写到 --out JSON。

边界：演示模式（隔离演示库 + MockTransport），不连接真实平台、不读平台凭据，不写真实库；
探针不是产品功能，只是兜底环境可启动性的可重跑证据。
退出码：0 = 全部通过；1 = 失败（仍写出 JSON）。
"""
from __future__ import annotations

import argparse
import datetime as _dt
import http.cookiejar
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ".runtime/cl04-fallback.sqlite3"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _load_dotenv(path: Path) -> dict:
    values = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, _, val = line.partition("=")
                values[key.strip()] = val.strip().strip("'\"")
    return values


def _credentials() -> tuple[str, str]:
    env = _load_dotenv(ROOT / ".env")
    user = os.environ.get("UM_ADMIN_USERNAME") or env.get("UM_ADMIN_USERNAME") or "admin"
    password = os.environ.get("UM_ADMIN_PASSWORD") or env.get("UM_ADMIN_PASSWORD") or "admin123"
    return user, password


class Client:
    def __init__(self, base: str):
        jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
        self.base = base

    def request(self, method: str, path: str, body=None, timeout=8):
        data = None
        headers = {}
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with self.opener.open(req, timeout=timeout) as resp:
                raw = resp.read()
                ctype = resp.headers.get("Content-Type", "")
                if "json" in ctype:
                    return resp.status, json.loads(raw.decode("utf-8") or "{}")
                return resp.status, raw.decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            try:
                payload = json.loads(raw.decode("utf-8") or "{}")
            except Exception:
                payload = raw.decode("utf-8", errors="replace")
            return exc.code, payload


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="CL-04 本地兜底环境启动探针（演示模式）")
    parser.add_argument("--out", default=".harness/evidence/CL-04/fallback-probe.json")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0, help="0 = 自动选择空闲端口")
    parser.add_argument("--db", default=DEFAULT_DB)
    parser.add_argument("--timeout-seconds", type=float, default=25.0)
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    out_path = Path(args.out)
    if not out_path.is_absolute():
        out_path = ROOT / out_path
    out_path.parent.mkdir(parents=True, exist_ok=True)
    port = args.port or _free_port()
    base = f"http://{args.host}:{port}"
    db_path = args.db if os.path.isabs(args.db) else str(ROOT / args.db)
    started_at = _dt.datetime.now().astimezone().isoformat(timespec="seconds")
    t0 = time.time()

    record = {
        "task": "CL-04",
        "kind": "local-fallback-probe",
        "generated_at": started_at,
        "command": "python scripts/cl04_fallback_probe.py --out .harness/evidence/CL-04/fallback-probe.json",
        "python": sys.version.split()[0],
        "host": args.host,
        "port": port,
        "db": args.db,
        "static_dir": "web/dist",
        "started": False,
        "health_status": 0,
        "root_status": 0,
        "login_ok": False,
        "me_ok": False,
        "demo_mode": False,
        "injected_message_id": None,
        "messages_after_inject": 0,
        "status_after_process": "",
        "cleanup": False,
        "ok": False,
        "steps": [],
        "boundary": "demo 演示模式：隔离演示库 + MockTransport，不连接真实平台",
    }

    proc = None
    try:
        cmd = [sys.executable, "-m", "src.runtime.demo_serve", "--host", args.host,
               "--port", str(port), "--db", db_path, "--static", str(ROOT / "web" / "dist")]
        proc = subprocess.Popen(cmd, cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, encoding="utf-8", errors="replace")
        record["started"] = True
        client = Client(base)

        deadline = time.time() + args.timeout_seconds
        health = None
        while time.time() < deadline:
            if proc.poll() is not None:
                break
            try:
                status, payload = client.request("GET", "/api/v1/health", timeout=2)
                if status == 200 and isinstance(payload, dict) and payload.get("status") == "ok":
                    health = payload
                    record["health_status"] = 200
                    break
            except Exception:
                pass
            time.sleep(0.3)
        if record["health_status"] == 200:
            record["health_checks"] = health.get("checks", {})

        if record["health_status"] == 200:
            user, password = _credentials()
            status, _ = client.request("POST", "/api/v1/auth/login", {"username": user, "password": password})
            record["login_ok"] = status == 200
            record["steps"].append({"name": "login", "status": status, "ok": status == 200})
            if record["login_ok"]:
                status, me = client.request("GET", "/api/v1/auth/me")
                record["me_ok"] = status == 200
                status, mode = client.request("GET", "/api/v1/demo/mode")
                record["demo_mode"] = status == 200 and isinstance(mode, dict) and mode.get("demo") is True
                record["steps"].append({"name": "demo_mode", "status": status, "ok": record["demo_mode"]})
                client.request("POST", "/api/v1/demo/reset", {})
                status, injected = client.request("POST", "/api/v1/demo/inject", {
                    "platform": "dingtalk", "text": "CL-04 本地兜底环境实测消息"})
                if status == 200 and isinstance(injected, dict):
                    record["injected_message_id"] = injected.get("message_id")
                record["steps"].append({"name": "inject", "status": status, "ok": bool(record["injected_message_id"])})
                status, messages = client.request("GET", "/api/v1/messages")
                items = (messages or {}).get("items", []) if isinstance(messages, dict) else []
                record["messages_after_inject"] = len(items)
                if items and status == 200:
                    item = items[0]
                    record["message_text"] = str(item.get("content_text") or "")[:80]
                    pstatus, pbody = client.request("POST", f"/api/v1/messages/{item['message_id']}/process",
                                                     {"version": item.get("version", 0)})
                    record["status_after_process"] = (pbody or {}).get("status", "") if isinstance(pbody, dict) else ""
                    record["steps"].append({"name": "process", "status": pstatus, "ok": pstatus == 200})
                status, root_html = client.request("GET", "/")
                record["root_status"] = status
                record["root_has_app"] = "id=\"app\"" in str(root_html)
                record["steps"].append({"name": "root_static", "status": status, "ok": status == 200})
    except Exception as exc:  # noqa: BLE001 - 探针失败须如实写入结果
        record["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        if proc is not None:
            if proc.poll() is None:
                proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
            record["cleanup"] = proc.poll() is not None
        record["duration_seconds"] = round(time.time() - t0, 2)

    checks_ok = all([
        record["started"], record["health_status"] == 200, record["login_ok"], record["me_ok"],
        record["demo_mode"], record["injected_message_id"] is not None,
        record["messages_after_inject"] >= 1, record["cleanup"],
    ])
    record["ok"] = bool(checks_ok)
    out_path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if not args.quiet:
        print(f"CL-04 fallback probe: {'PASS' if record['ok'] else 'FAIL'} port={port} "
              f"health={record['health_status']} login={record['login_ok']} "
              f"demo={record['demo_mode']} message={record['injected_message_id']} "
              f"cleanup={record['cleanup']}")
    return 0 if record["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
