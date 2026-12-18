#!/usr/bin/env python3
"""真实 AI 供应商接入探针（端点级，脱敏输出）。

在隔离 demo_serve（独立演示库 + MockTransport，不连接真实平台、不读取平台凭据）下，
通过环境变量提供的供应商密钥完成一次**真实 HTTP 大模型调用**：

  - 登录 → 注入一条合成消息 → GET /api/v1/ai/providers 记录 key_present；
  - PUT /api/v1/ai/active 运行时切到 deepseek/deepseek-chat（restarted=false）；
  - POST /api/v1/messages/{id}/summary 发起真实供应商调用，核对 source=ai / degraded=false；
  - 切到未配置密钥的 doubao/doubao-pro 做 missing_key 降级对照；
  - GET /api/v1/ai/metrics 核对实算指标，并核对摘要前后 status/version/outbox 不变。

输出只含字段名、布尔值、长度、耗时与公开 endpoint 主机，**不写入密钥值、消息正文、
摘要全文、真实姓名、会话标识或任何平台凭据**。只写 --out，不改产品代码与既有证据。
运行前需由 Owner 在环境变量中提供 DEEPSEEK_API_KEY。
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
DEFAULT_DB = ".runtime/ai-live-probe.sqlite3"
LIVE_MODEL = "deepseek/deepseek-chat"
DEGRADE_MODEL = "doubao/doubao-pro"
PUBLIC_ENDPOINT_HOST = "api.deepseek.com"
INTEGRATION = [
    "src/runtime/ai/transport.py (OpenAI-compatible HTTP POST, Bearer key, 8s timeout)",
    "src/runtime/ai/registry.py (provider/model registry, runtime active switch)",
    "src/runtime/ai/service.py (degrade matrix, ai_calls metrics)",
    "POST /api/v1/messages/{messageId}/summary",
    "web/src/components/AiProviderPanel.vue",
]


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


def _summary_view(status, body, timeout_note=None) -> dict:
    ok = status == 200 and isinstance(body, dict)
    summary = body.get("summary") or "" if ok else ""
    return {
        "http_status": status,
        "message_id": body.get("message_id") if ok else None,
        "summary_len": len(summary),
        "summary_is_rule_prefix": summary.startswith("【规则式摘要】"),
        "summary_is_mock_prefix": summary.startswith("【摘要】"),
        "degraded": body.get("degraded") if ok else None,
        "source": body.get("source") if ok else None,
        "provider": body.get("provider") if ok else None,
        "model": body.get("model") if ok else None,
        "error_kind": body.get("error_kind") if ok else None,
        "latency_ms": body.get("latency_ms") if ok else None,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="真实 AI 供应商接入探针（脱敏）")
    parser.add_argument("--out", default="docs/testing/ai-live-probe-2026-12-18.json")
    parser.add_argument("--db", default=DEFAULT_DB)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--timeout-seconds", type=float, default=30.0)
    args = parser.parse_args(argv)
    out_path = Path(args.out) if Path(args.out).is_absolute() else ROOT / args.out
    out_path.parent.mkdir(parents=True, exist_ok=True)
    port = args.port or _free_port()
    base = f"http://{args.host}:{port}"
    db_path = args.db if os.path.isabs(args.db) else str(ROOT / args.db)
    record = {
        "task": "AI live provider integration (non-Harness evidence)",
        "generated_at": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "command": "python scripts/ai_live_probe.py --out docs/testing/ai-live-probe-2026-12-18.json",
        "python": sys.version.split()[0],
        "service": {
            "name": "DeepSeek",
            "model": LIVE_MODEL,
            "api_style": "OpenAI-compatible chat completions",
            "endpoint_host": PUBLIC_ENDPOINT_HOST,
            "key_env": "DEEPSEEK_API_KEY",
            "key_present": bool(os.environ.get("DEEPSEEK_API_KEY", "")),
            "call_method": "HTTP POST with Bearer key, 8s provider timeout",
            "integration": INTEGRATION,
        },
        "boundaries": [
            "隔离 demo_serve：独立演示库 + MockTransport，不连接真实平台、不读取平台凭据",
            "消息为探针注入的合成文本，非真实用户消息；未向任何真实企业或用户发送消息",
            "本记录不是 Harness 验收证据，不改变任何任务 passes、验证规则或门禁",
            "密钥只存在于本地 .env / 进程环境变量，不入库、不打印、不写入证据或日志",
        ],
        "live_probe": {"ok": False},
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
                                      {"platform": "dingtalk", "text": "接入联调：报销系统提示发票校验失败，请核对税率字段并在今日下班前反馈处理结果。"})
        message_id = injected.get("message_id")
        record["synthetic_message_id"] = str(message_id)
        status, detail_before = client.req("GET", f"/api/v1/messages/{message_id}")
        before = {"status": detail_before.get("status"), "version": detail_before.get("version")}
        out_before = outbox_count(db_path, message_id)
        status, prov_before = client.req("GET", "/api/v1/ai/providers")
        active_before = prov_before.get("active")
        deepseek_key = next((p.get("key_present") for p in prov_before.get("providers", [])
                             if p.get("id") == "deepseek"), None)
        record["live_probe"]["provider_registry"] = {
            "active_before": active_before,
            "deepseek_key_present": deepseek_key,
        }

        status, switched = client.req("PUT", "/api/v1/ai/active",
                                      {"provider": "deepseek", "model": LIVE_MODEL, "scene": "summary"})
        record["live_probe"]["runtime_switch"] = {
            "http_status": status,
            "active": (switched or {}).get("active"),
            "restarted": (switched or {}).get("restarted"),
        }

        status, live = client.req("POST", f"/api/v1/messages/{message_id}/summary", timeout=25)
        record["live_probe"]["real_call"] = _summary_view(status, live)

        switch2_status, _ = client.req("PUT", "/api/v1/ai/active",
                                               {"provider": "doubao", "model": DEGRADE_MODEL, "scene": "summary"})
        status, degrade = client.req("POST", f"/api/v1/messages/{message_id}/summary", timeout=25)
        record["live_probe"]["degrade_control"] = _summary_view(status, degrade)
        record["live_probe"]["degrade_control"]["switch_http_status"] = switch2_status

        client.req("PUT", "/api/v1/ai/active",
                   {"provider": "mock", "model": "mock/fast", "scene": "summary"})
        status, detail_after = client.req("GET", f"/api/v1/messages/{message_id}")
        out_after = outbox_count(db_path, message_id)
        status, metrics = client.req("GET", "/api/v1/ai/metrics")
        record["live_probe"]["read_only"] = {
            "status_before": before["status"], "status_after": detail_after.get("status"),
            "version_before": before["version"], "version_after": detail_after.get("version"),
            "outbox_before": out_before, "outbox_after": out_after,
        }
        record["live_probe"]["metrics"] = metrics
        record["live_probe"]["restored_active"] = client.req("GET", "/api/v1/ai/providers")[1].get("active")
        real = record["live_probe"]["real_call"]
        deg = record["live_probe"]["degrade_control"]
        record["live_probe"]["ok"] = bool(
            deepseek_key is True
            and (switched or {}).get("restarted") is False
            and (switched or {}).get("active") == LIVE_MODEL
            and real["http_status"] == 200 and real["degraded"] is False
            and real["source"] == "ai" and real["provider"] == "deepseek"
            and real["summary_len"] > 0 and not real["summary_is_rule_prefix"]
            and not real["summary_is_mock_prefix"] and (real["latency_ms"] or 0) > 0
            and deg["degraded"] is True and deg["error_kind"] == "missing_key"
            and deg["source"] == "rule"
            and detail_after.get("status") == before["status"]
            and detail_after.get("version") == before["version"]
            and out_after == out_before
            and (metrics.get("avg_latency_ms") or 0) > 0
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
    real = record["live_probe"].get("real_call") or {}
    print(f"AI live probe: {'PASS' if record['live_probe'].get('ok') else 'FAIL'} "
          f"source={real.get('source')} degraded={real.get('degraded')} "
          f"latency_ms={real.get('latency_ms')} "
          f"degrade={(record['live_probe'].get('degrade_control') or {}).get('error_kind')}")
    if record.get("error"):
        print("error:", record["error"])
    return 0 if record["live_probe"].get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
