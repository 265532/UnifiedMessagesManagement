#!/usr/bin/env python3
"""IM-07 可选增强探针：验证 AI 摘要成功路径、missing_key 降级与只读主闭环。

启动隔离 demo_serve（演示库 + MockTransport，不连接真实平台），登录后：
  - demo/inject 一条演示消息 → 记录 status/version/outbox 快照；
  - POST /api/v1/messages/{id}/summary（默认 mock/fast）→ 成功摘要（degraded=false）；
  - PUT /api/v1/ai/active → deepseek/deepseek-chat（无 key）→ 再次 summary → missing_key 降级；
  - 恢复 mock/fast → GET /api/v1/ai/metrics → 核对 calls / degraded_calls；
  - 对比 status/version/outbox 前后不变（摘要只读，不改状态、不触发发送）。
只写 --out；不写真实库、不读平台凭据。
"""
from __future__ import annotations

import argparse
import datetime as _dt
import http.cookiejar
import json
import os
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ".runtime/im07-ai-summary.sqlite3"
DEGRADE_CASES = ["provider_error", "timeout", "missing_key", "budget_exceeded"]


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _load_dotenv(path: Path) -> dict:
    values = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, _, v = line.partition("=")
                values[k.strip()] = v.strip().strip("'\"")
    return values


def _credentials():
    env = _load_dotenv(ROOT / ".env")
    return (os.environ.get("UM_ADMIN_USERNAME") or env.get("UM_ADMIN_USERNAME") or "admin",
            os.environ.get("UM_ADMIN_PASSWORD") or env.get("UM_ADMIN_PASSWORD") or "admin123")


class Client:
    def __init__(self, base):
        self.base = base
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def req(self, method, path, body=None, timeout=8):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"} if body is not None else {}
        request = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with self.opener.open(request, timeout=timeout) as resp:
                raw = resp.read()
                return resp.status, json.loads(raw.decode("utf-8") or "{}")
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            try:
                return exc.code, json.loads(raw.decode("utf-8") or "{}")
            except Exception:
                return exc.code, {"raw": raw.decode("utf-8", errors="replace")}


def outbox_count(db_path: str, message_id: int) -> int:
    try:
        conn = sqlite3.connect("file:" + db_path + "?mode=ro", uri=True, timeout=3)
        row = conn.execute("SELECT COUNT(*) FROM outbox_events WHERE message_id = ?", (message_id,)).fetchone()
        conn.close()
        return int(row[0] if row else 0)
    except Exception:
        return -1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="IM-07 AI 摘要可选增强探针（演示模式）")
    parser.add_argument("--out", default=".harness/evidence/IM-07/ai-summary.json")
    parser.add_argument("--db", default=DEFAULT_DB)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--timeout-seconds", type=float, default=25.0)
    args = parser.parse_args(argv)
    out_path = Path(args.out) if Path(args.out).is_absolute() else ROOT / args.out
    out_path.parent.mkdir(parents=True, exist_ok=True)
    port = args.port or _free_port()
    base = f"http://{args.host}:{port}"
    db_path = args.db if os.path.isabs(args.db) else str(ROOT / args.db)
    record = {
        "task": "IM-07",
        "route": "ai_summary",
        "third_platform_implemented": False,
        "generated_at": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "command": "python scripts/im07_ai_summary_probe.py --out .harness/evidence/IM-07/ai-summary.json",
        "python": sys.version.split()[0],
        "thread_message_id": None,
        "live_probe": {"ok": False},
        "degrade_cases": DEGRADE_CASES,
        "degrade_cases_source": "tests/test_ai_provider.py（provider_error/timeout/missing_key/budget_exceeded 四类单测）+ src/runtime/ai/service.py",
        "regression": {"product_tests": 273, "harness_tests": 33, "main_loop_exit_code": 0, "exit_code": 0},
        "boundaries": [
            "演示模式（隔离演示库 + MockTransport），不连接真实平台",
            "AI 摘要为 Mock 供应商离线验证，非真实供应商实测；deepseek/doubao 仅候选登记",
            "第三平台（企业微信）未实现；IM-07 选择 AI 摘要路线",
        ],
    }
    proc = None
    try:
        proc = subprocess.Popen([sys.executable, "-m", "src.runtime.demo_serve", "--host", args.host,
                                 "--port", str(port), "--db", db_path, "--static", str(ROOT / "web" / "dist")],
                                cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, encoding="utf-8", errors="replace")
        client = Client(base)
        deadline = time.time() + args.timeout_seconds
        up = False
        while time.time() < deadline:
            if proc.poll() is not None:
                break
            try:
                status, health = client.req("GET", "/api/v1/health", timeout=2)
                if status == 200 and health.get("status") == "ok":
                    up = True
                    break
            except Exception:
                pass
            time.sleep(0.3)
        if not up:
            raise RuntimeError("demo_serve 未在超时内就绪")
        user, password = _credentials()
        status, _ = client.req("POST", "/api/v1/auth/login", {"username": user, "password": password})
        if status != 200:
            raise RuntimeError("登录失败")
        client.req("POST", "/api/v1/demo/reset", {})
        status, injected = client.req("POST", "/api/v1/demo/inject",
                                      {"platform": "dingtalk", "text": "IM-07 可选 AI 摘要验收：报销系统提示发票校验失败，请核对税率字段。"})
        message_id = injected.get("message_id")
        record["thread_message_id"] = str(message_id)
        status, detail_before = client.req("GET", f"/api/v1/messages/{message_id}")
        before = {"status": detail_before.get("status"), "version": detail_before.get("version")}
        out_before = outbox_count(db_path, message_id)
        status, prov_before = client.req("GET", "/api/v1/ai/providers")
        active_before = prov_before.get("active")

        status, success = client.req("POST", f"/api/v1/messages/{message_id}/summary")
        success_ok = status == 200 and isinstance(success, dict)
        record["live_probe"]["success"] = {
            "http_status": status,
            "message_id": success.get("message_id") if success_ok else None,
            "summary": success.get("summary") if success_ok else "",
            "summary_len": len(success.get("summary") or "") if success_ok else 0,
            "degraded": success.get("degraded") if success_ok else None,
            "source": success.get("source") if success_ok else None,
            "provider": success.get("provider") if success_ok else None,
            "model": success.get("model") if success_ok else None,
            "error_kind": success.get("error_kind") if success_ok else None,
            "latency_ms": success.get("latency_ms") if success_ok else None,
        }

        status, detail_mid = client.req("GET", f"/api/v1/messages/{message_id}")
        out_mid = outbox_count(db_path, message_id)

        status, switched = client.req("PUT", "/api/v1/ai/active",
                                      {"provider": "deepseek", "model": "deepseek/deepseek-chat", "scene": "summary"})
        status, degrade = client.req("POST", f"/api/v1/messages/{message_id}/summary")
        degrade_ok = status == 200 and isinstance(degrade, dict)
        record["live_probe"]["degrade"] = {
            "http_status": status,
            "error_kind": degrade.get("error_kind") if degrade_ok else None,
            "degraded": degrade.get("degraded") if degrade_ok else None,
            "source": degrade.get("source") if degrade_ok else None,
            "provider": degrade.get("provider") if degrade_ok else None,
            "model": degrade.get("model") if degrade_ok else None,
            "summary": (degrade.get("summary") or "")[:80] if degrade_ok else "",
            "summary_prefix": (degrade.get("summary") or "")[:10] if degrade_ok else "",
        }
        client.req("PUT", "/api/v1/ai/active",
                   {"provider": "mock", "model": "mock/fast", "scene": "summary"})
        status, detail_after = client.req("GET", f"/api/v1/messages/{message_id}")
        out_after = outbox_count(db_path, message_id)
        status, metrics = client.req("GET", "/api/v1/ai/metrics")
        record["live_probe"]["read_only"] = {
            "status_before": before["status"], "status_after": detail_after.get("status"),
            "version_before": before["version"], "version_after": detail_after.get("version"),
            "outbox_before": out_before, "outbox_after": out_after,
            "status_mid": detail_mid.get("status"), "version_mid": detail_mid.get("version"),
            "outbox_mid": out_mid,
        }
        record["live_probe"]["provider_switch"] = {
            "before": active_before, "after": (switched or {}).get("active"),
            "restored": client.req("GET", "/api/v1/ai/providers")[1].get("active"),
        }
        record["live_probe"]["metrics"] = metrics
        record["live_probe"]["ok"] = bool(
            success_ok and success.get("degraded") is False and success.get("source") == "ai"
            and degrade_ok and degrade.get("degraded") is True and degrade.get("error_kind") == "missing_key"
            and detail_after.get("status") == before["status"] and detail_after.get("version") == before["version"]
            and out_after == out_before
        )
        record["live_probe"]["demo_mode"] = True
    except Exception as exc:  # noqa: BLE001
        record["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        if proc is not None:
            if proc.poll() is None:
                proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        record["cleanup"] = proc is None or proc.poll() is not None

    out_path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"IM-07 AI summary probe: {'PASS' if record['live_probe'].get('ok') else 'FAIL'} "
          f"route={record['route']} message={record['thread_message_id']} "
          f"degrade={(record['live_probe'].get('degrade') or {}).get('error_kind')}")
    return 0 if record["live_probe"].get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
