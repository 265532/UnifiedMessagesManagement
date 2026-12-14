#!/usr/bin/env python3
"""IM-03/04 + PROD-01 全链路真机复跑（2026-12-15，Owner 批准真实发送与入站触发）。

链路：Owner 手机入站（飞书群@ / 钉钉群@ / 钉钉单聊）→ 本仓库 ingress/normalize 入库 →
统一入口 API 真实回复（outbox → Adapter send）→ 平台成功回执 → PROD-01 只读回执查询
（钉钉 readStatus 新键 / 飞书 read_users 新出站 message_id）。

边界：仅回复 Owner 本人触发的三条测试消息；凭据仅本地 .env；落盘脱敏（sessionWebhook、
senderId、conversationId、回执键仅 SHA-256 前 32 位；已读列表仅计数）。
退出码：0=完成；2=任一链路发送失败；5=登录/凭证失败。
"""
from __future__ import annotations

import hashlib
import http.cookiejar
import json
import sqlite3
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.runtime.credentials import load_credentials  # noqa: E402
from src.runtime.serve import build_adapters  # noqa: E402

BASE = "http://127.0.0.1:8000"
REPLY_TEXT = "收到，这条回复来自统一入口（12-15 全链路真机复跑）"
LINKS = ((5, "dingtalk", "group"), (6, "dingtalk", "direct"), (8, "feishu", "group"))


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def fp(v):
    return hashlib.sha256(str(v).encode("utf-8")).hexdigest()[:32]


def main():
    cj = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))

    def call(method, path, body=None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(BASE + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"})
        with opener.open(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8", "replace"))

    import os
    login = call("POST", "/api/v1/auth/login", {
        "username": os.environ.get("UM_ADMIN_USERNAME", "admin"),
        "password": os.environ.get("UM_ADMIN_PASSWORD", "admin123"),
    })
    if not login.get("username"):
        raise SystemExit(5)

    adapters = build_adapters(load_credentials())
    conn = sqlite3.connect(f"file:{(ROOT / '.runtime' / 'unified.sqlite3').as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    results = {}
    for mid, platform, ctype in LINKS:
        view = call("GET", f"/api/v1/messages/{mid}")
        if view["status"] in ("stored", "displayed"):
            call("POST", f"/api/v1/messages/{mid}/process", {"version": view["version"]})
        request_id = f"rerun-{mid}-{int(datetime.now(timezone.utc).timestamp())}"
        reply = call("POST", f"/api/v1/messages/{mid}/reply",
                     {"text": REPLY_TEXT, "client_request_id": request_id})
        import time
        for _ in range(40):
            view = call("GET", f"/api/v1/messages/{mid}")
            if view["status"] in ("replied", "send_failed", "confirmed"):
                break
            time.sleep(1)
        row = conn.execute("SELECT payload_json, status FROM messages WHERE id=?", (mid,)).fetchone()
        payload = json.loads(row["payload_json"])
        history = [{"to": r["to_status"], "reason": r["reason"]} for r in conn.execute(
            "SELECT to_status, reason FROM message_status_history WHERE message_id=? ORDER BY id", (mid,))]
        key = (payload.get("content") or {}).get("receipt_key")
        query = None
        if key:
            q = adapters[platform].query_receipt(key)
            body = q.get("response") or {}
            if platform == "dingtalk":
                reads = body.get("messageReadInfoList") or []
                query = {"ok": q.get("ok"), "http_status": body.get("http_status"),
                         "code": body.get("code"), "send_status": body.get("sendStatus"),
                         "read_count": sum(1 for i in reads if i.get("readStatus") == "READ"),
                         "unread_count": sum(1 for i in reads if i.get("readStatus") == "UNREAD")}
            else:
                query = {"ok": q.get("ok"), "http_status": body.get("http_status"),
                         "code": body.get("code"), "msg": body.get("msg"),
                         "read_count": len((body.get("data") or {}).get("items") or [])}
        results[mid] = {
            "message_id": mid, "platform": platform, "conversation_type": ctype,
            "inbound": {
                "platform_event_id_sha256": fp(payload.get("platform_event_id")),
                "platform_message_id_sha256": fp(payload.get("platform_message_id")),
                "sender_sha256": fp(payload.get("sender", {}).get("platform_user_id")),
                "conversation_sha256": fp(payload.get("conversation", {}).get("platform_conversation_id")),
                "text": (payload.get("content") or {}).get("text"),
            },
            "reply_api": reply,
            "client_request_id": request_id,
            "status_chain": [h["to"] for h in history],
            "status_reasons": history,
            "final_status": row["status"],
            "receipt_key_sha256": fp(key) if key else None,
            "receipt_query": query,
            "captured_at": now_iso(),
        }
        ok = reply.get("ok") or (reply.get("result") or {}).get("ok") or reply.get("status") == "replied"
        print(f"link {mid} {platform}/{ctype}: reply_ok={ok} status={row['status']} query={query}")
    conn.close()

    approved = "廖俊健"
    for path, mids in (
        (ROOT / ".harness/evidence/IM-04/adapter-live-run-2026-12-15-full.json", (5, 6)),
        (ROOT / ".harness/evidence/IM-03/adapter-live-run-2026-12-15-full.json", (8,)),
    ):
        doc = {
            "schema_version": 1,
            "task_id": "IM-04" if "IM-04" in str(path) else "IM-03",
            "evidence_type": "real",
            "source_type": "repository_adapter",
            "producer": "本仓库 connectors/<platform>_adapter.py + src/runtime（ingress/outbox/transports），真实测试企业",
            "approved_by": approved,
            "captured_at": now_iso(),
            "scenario": "Owner 手机入站测试消息 → 统一入口 API 真实回复 → 平台成功回执 → PROD-01 只读回执查询",
            "links": [results[m] for m in mids],
            "sanitization": "sessionWebhook 不落盘；senderId/conversationId/回执键仅 SHA-256 前 32 位；已读列表仅计数。",
        }
        path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
        print("evidence:", path.name)
    probe = {
        "schema_version": 1, "task_id": "PROD-01", "evidence_type": "real",
        "source_type": "repository_adapter", "approved_by": approved, "captured_at": now_iso(),
        "method": "全链路复跑后以新回执键只读查询：钉钉 readStatus（<=24h 新键）/ 飞书 read_users（新出站 message_id）",
        "platforms": {
            "dingtalk": {"availability": "available" if (results[6]["receipt_query"] or {}).get("ok") else "unavailable",
                         "live_probe": dict(results[6]["receipt_query"] or {}, probed_at=results[6]["captured_at"], approved_by=approved)},
            "feishu": {"availability": "available" if (results[8]["receipt_query"] or {}).get("ok") else "unavailable",
                       "live_probe": dict(results[8]["receipt_query"] or {}, probed_at=results[8]["captured_at"], approved_by=approved)},
        },
        "full_run_evidence": [
            ".harness/evidence/IM-04/adapter-live-run-2026-12-15-full.json",
            ".harness/evidence/IM-03/adapter-live-run-2026-12-15-full.json",
        ],
    }
    (ROOT / ".harness/evidence/PROD-01/live-probe-2026-12-15-success.json").write_text(
        json.dumps(probe, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print("probe:", json.dumps({k: v["availability"] for k, v in probe["platforms"].items()}, ensure_ascii=False))
    return 0 if all((r["receipt_query"] or {}).get("ok") for r in (results[6], results[8])) else 2


if __name__ == "__main__":
    raise SystemExit(main())