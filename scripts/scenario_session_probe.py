#!/usr/bin/env python3
"""会话空闲超时与续期真实验证（NFR-13）。

默认 30 分钟空闲窗口无法在一次跑测内观察，故另起一个实例并把
``SESSION_IDLE_MINUTES=1`` 注入环境（产品代码零改动，只改配置）：

    SESSION_IDLE_MINUTES=1 python -m src.runtime.serve --port 8001 --no-ingress \
        --db .runtime/scenario-idle.sqlite3

必须带 ``--no-ingress``：同凭据的第二个长连接会与主实例争抢平台事件。
本脚本只打 8001，不触碰主实例与平台。
"""
from __future__ import annotations

import http.cookiejar
import json
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = "http://127.0.0.1:8001"
OUT = ROOT / ".runtime" / "scenario-20261216"


def client():
    jar = http.cookiejar.CookieJar()
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))


def call(op, method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with op.open(req, timeout=20) as resp:
            return resp.status
    except urllib.error.HTTPError as exc:
        return exc.code


def main() -> int:
    cases = []

    def check(name, ok, expect, actual, note=""):
        cases.append({"case": name, "pass": bool(ok), "expect": expect,
                      "actual": actual, "note": note,
                      "at": datetime.now(timezone.utc).isoformat()})
        print(f"{'PASS' if ok else 'FAIL'} | {name} | expect={expect} actual={actual}", flush=True)

    op = client()
    check("登录成功", call(op, "POST", "/api/v1/auth/login",
                          {"username": "admin", "password": "admin123"}) == 200, 200, "login")
    check("登录后立即访问受保护路由", call(op, "GET", "/api/v1/messages") == 200, 200, "immediate")

    print("静默 65s（> 1 分钟空闲窗口）...", flush=True)
    time.sleep(65)
    status = call(op, "GET", "/api/v1/messages")
    check("空闲超过窗口后会话失效 401", status == 401, 401, status, "SESSION_IDLE_MINUTES=1")

    op = client()
    call(op, "POST", "/api/v1/auth/login", {"username": "admin", "password": "admin123"})
    print("每 40s 访问一次，共 3 次（累计 120s > 窗口，但每次间隔 < 窗口）...", flush=True)
    codes = []
    for _ in range(3):
        time.sleep(40)
        codes.append(call(op, "GET", "/api/v1/messages"))
    check("持续访问续期空闲窗口不掉线", codes == [200, 200, 200], [200, 200, 200], codes,
          "每次有效访问续期")

    print("再静默 65s...", flush=True)
    time.sleep(65)
    status = call(op, "GET", "/api/v1/messages")
    check("续期后再次静默超窗仍失效 401", status == 401, 401, status)

    OUT.mkdir(parents=True, exist_ok=True)
    doc = {"schema_version": 1, "phase": "session-idle", "base_url": BASE,
           "config": {"SESSION_IDLE_MINUTES": 1},
           "captured_at": datetime.now(timezone.utc).isoformat(),
           "passed": sum(1 for c in cases if c["pass"]), "total": len(cases), "cases": cases}
    (OUT / "session-idle.json").write_text(
        json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"\n[session-idle] {doc['passed']}/{doc['total']}")
    return 0 if doc["passed"] == doc["total"] else 1


if __name__ == "__main__":
    sys.exit(main())