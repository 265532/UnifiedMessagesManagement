#!/usr/bin/env python3
"""真实场景可用性跑测驱动（2026-12-16，Owner 批准全真机收发）。

场景：IT 服务台 / 客户支持统一值班。三条真实入站（飞书群@ / 钉钉群@ / 钉钉单聊）
经本仓库 ingress/normalize 入库，在统一入口完成 处理 -> 回复 -> 状态回流 -> 回执查询
-> 回执确认，并覆盖并发冲突、重复回复幂等、AI 摘要与降级、统计与归档口径。

只调用产品 API 与只读查询平台回执，不修改任何产品代码。
落盘脱敏：platform_event_id / platform_message_id / sender / conversation / receipt_key
一律 SHA-256 前 32 位；sessionWebhook 不落盘。

用法：
    python scripts/scenario_usability_run.py --phase boundary
    python scripts/scenario_usability_run.py --phase loop --allow-send
    python scripts/scenario_usability_run.py --phase ai
    python scripts/scenario_usability_run.py --phase overview
退出码：0=全部断言通过；1=存在失败断言；5=登录失败。
"""
from __future__ import annotations

import argparse
import hashlib
import http.cookiejar
import json
import os
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

BASE = "http://127.0.0.1:8000"
OUT = ROOT / ".runtime" / "scenario-20261216"
ARCHIVE_STATUSES = ("confirmed", "dead")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def fp(value) -> str:
    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()[:32]


class Client:
    def __init__(self, base: str):
        self.base = base
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def call(self, method: str, path: str, body=None, raw_body: bytes | None = None):
        data = raw_body if raw_body is not None else (
            json.dumps(body).encode("utf-8") if body is not None else None
        )
        req = urllib.request.Request(
            self.base + path, data=data, method=method,
            headers={"Content-Type": "application/json"},
        )
        try:
            with self.opener.open(req, timeout=30) as resp:
                text = resp.read().decode("utf-8", "replace")
                return resp.status, (json.loads(text) if text else None)
        except urllib.error.HTTPError as exc:
            text = exc.read().decode("utf-8", "replace")
            try:
                return exc.code, json.loads(text)
            except json.JSONDecodeError:
                return exc.code, {"raw": text[:200]}

    def login(self) -> bool:
        status, body = self.call("POST", "/api/v1/auth/login", {
            "username": os.environ.get("UM_ADMIN_USERNAME", "admin"),
            "password": os.environ.get("UM_ADMIN_PASSWORD", "admin123"),
        })
        return status == 200 and bool((body or {}).get("username"))


class Recorder:
    def __init__(self, base: str = BASE):
        self.cases: list[dict] = []
        self.base = base

    def check(self, name: str, ok: bool, expect, actual, note: str = ""):
        self.cases.append({
            "case": name, "pass": bool(ok), "expect": expect, "actual": actual,
            "note": note, "at": now_iso(),
        })
        print(f"{'PASS' if ok else 'FAIL'} | {name} | expect={expect} actual={actual}"
              + (f" | {note}" if note else ""))
        return ok

    def status(self, name: str, expect: int, got: tuple, note: str = ""):
        return self.check(name, got[0] == expect, expect, got[0],
                          note or json.dumps(got[1], ensure_ascii=False)[:180])

    def save(self, phase: str, extra: dict | None = None):
        OUT.mkdir(parents=True, exist_ok=True)
        doc = {
            "schema_version": 1,
            "phase": phase,
            "captured_at": now_iso(),
            "base_url": self.base,
            "passed": sum(1 for c in self.cases if c["pass"]),
            "total": len(self.cases),
            "cases": self.cases,
            **(extra or {}),
        }
        path = OUT / f"{phase}.json"
        path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8", newline="\n")
        print(f"\n[{phase}] {doc['passed']}/{doc['total']} -> {path.relative_to(ROOT)}")
        return doc


def db_readonly(db_path: Path):
    conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def phase_boundary(client: Client, rec: Recorder, args):
    anon = Client(args.base)
    for path in ("/api/v1/messages", "/api/v1/todos", "/api/v1/stats",
                 "/api/v1/ai/providers", "/api/v1/ai/metrics", "/api/v1/auth/me"):
        rec.status(f"未认证 GET {path} 必须 401", 401, anon.call("GET", path))
    rec.status("未认证 POST reply 必须 401", 401,
               anon.call("POST", "/api/v1/messages/1/reply",
                         {"text": "x", "client_request_id": "abcdefgh"}))
    rec.status("公开 /health 无需认证", 200, anon.call("GET", "/api/v1/health"))

    rec.status("登录空体 422", 422, anon.call("POST", "/api/v1/auth/login", {}))
    rec.status("登录缺密码 422", 422, anon.call("POST", "/api/v1/auth/login", {"username": "admin"}))
    rec.status("登录错口令 401", 401,
               anon.call("POST", "/api/v1/auth/login", {"username": "admin", "password": "wrong-password"}))
    rec.status("登录错用户名 401", 401,
               anon.call("POST", "/api/v1/auth/login", {"username": "nobody", "password": "admin123"}))

    mutating = [
        ("POST", "/api/v1/auth/login"),
        ("POST", "/api/v1/messages/1/process"),
        ("POST", "/api/v1/messages/1/reply"),
        ("POST", "/api/v1/messages/1/confirm"),
        ("PUT", "/api/v1/ai/active"),
    ]
    for method, path in mutating:
        rec.status(f"非法 JSON 裸字节 {method} {path} 应 422", 422,
                   client.call(method, path, raw_body=b"not-json"))
    non_object = {"字符串": b'"not-json"', "数组": b"[1,2]", "数字": b"42",
                  "null": b"null", "布尔": b"true"}
    for label, payload in non_object.items():
        for method, path in mutating:
            rec.status(f"合法JSON非对象({label}) {method} {path} 应 422", 422,
                       client.call(method, path, raw_body=payload),
                       "DEF-01：解析结果未校验类型，直接 .get() 抛 AttributeError")

    rec.status("不存在消息 404", 404, client.call("GET", "/api/v1/messages/999999"))
    rec.status("process 缺 version 422", 422, client.call("POST", "/api/v1/messages/1/process", {}))
    rec.status("process 负 version 422", 422, client.call("POST", "/api/v1/messages/1/process", {"version": -1}))
    rec.status("reply 空文本 400", 400,
               client.call("POST", "/api/v1/messages/1/reply", {"text": "  ", "client_request_id": "abcdefgh"}))
    rec.status("reply 短 client_request_id 422", 422,
               client.call("POST", "/api/v1/messages/1/reply", {"text": "hi", "client_request_id": "short"}))
    rec.status("todos 非法 status 422", 422, client.call("GET", "/api/v1/todos?status=bogus"))
    rec.status("ai/active 未注册模型 422", 422,
               client.call("PUT", "/api/v1/ai/active", {"provider": "mock", "model": "nope/x"}))
    rec.status("ai/active 模型与供应商不匹配 422", 422,
               client.call("PUT", "/api/v1/ai/active", {"provider": "deepseek", "model": "mock/fast"}))
    rec.status("summary 不存在 404", 404, client.call("POST", "/api/v1/messages/999999/summary"))
    rec.status("confirm 缺 receipt 对象 422", 422, client.call("POST", "/api/v1/messages/1/confirm", {}))
    rec.status("未知平台 webhook 400", 400, client.call("POST", "/webhooks/wecom", {}))
    rec.status("真实入口不挂载 demo 路由", 404, client.call("GET", "/api/v1/demo/mode"))
    rec.status("retry 对非对象体不崩溃", 404,
               client.call("POST", "/api/v1/messages/999999/retry", raw_body=b"true"))
    return {}


def discover(client: Client):
    status, page = client.call("GET", "/api/v1/messages?limit=100")
    items = (page or {}).get("items") or []
    return status, items


def phase_loop(client: Client, rec: Recorder, args):
    from src.runtime.credentials import load_credentials
    from src.runtime.serve import build_adapters

    adapters = build_adapters(load_credentials())
    conn = db_readonly(Path(args.db))
    status, items = discover(client)
    rec.check("入站消息列表可拉取", status == 200, 200, status, f"count={len(items)}")
    targets = [m for m in items if m["status"] in ("stored", "displayed")]
    rec.check("存在待处理真实入站", len(targets) >= args.expect_inbound,
              f">={args.expect_inbound}", len(targets),
              "不足说明 Owner 尚未触发或长连接未收到")
    links = []
    for item in targets[: args.expect_inbound]:
        mid = item["message_id"]
        platform = item["platform"]
        detail_status, before = client.call("GET", f"/api/v1/messages/{mid}")
        row = conn.execute("SELECT payload_json FROM messages WHERE id=?", (mid,)).fetchone()
        payload = json.loads(row["payload_json"])
        link = {
            "message_id": mid, "platform": platform,
            "conversation_type": (payload.get("conversation") or {}).get("conversation_type"),
            "inbound": {
                "platform_event_id_sha256": fp(payload.get("platform_event_id")),
                "platform_message_id_sha256": fp(payload.get("platform_message_id")),
                "sender_sha256": fp((payload.get("sender") or {}).get("platform_user_id")),
                "conversation_sha256": fp((payload.get("conversation") or {}).get("platform_conversation_id")),
                "text": (payload.get("content") or {}).get("text"),
                "occurred_at": payload.get("occurred_at"),
            },
            "initial_status": before["status"], "initial_version": before["version"],
        }
        print(f"\n--- 链路 #{mid} {platform}/{link['conversation_type']} ---")

        # 并发处理：两个值班人同时点「处理」，同一 version 只应有一个成功
        results: dict = {}

        def worker(tag):
            results[tag] = client.call("POST", f"/api/v1/messages/{mid}/process",
                                       {"version": before["version"], "note": f"值班受理 {tag}"})

        threads = [threading.Thread(target=worker, args=(t,)) for t in ("A", "B")]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        codes = sorted(results[t][0] for t in results)
        rec.check(f"#{mid} 并发处理同 version 恰好一个成功", codes == [200, 409],
                  "[200, 409]", codes, "乐观锁 NFR：重复受理必须 409 conflict")
        link["concurrent_process"] = {t: results[t][0] for t in results}

        _, processed = client.call("GET", f"/api/v1/messages/{mid}")
        rec.check(f"#{mid} 处理后状态 processed", processed["status"] == "processed",
                  "processed", processed["status"])
        # DEF-01 台账观察项 1（2026-12-19 更正）：repo.process 对 stored 入站连走
        # stored→displayed→processed 两跳，每跳 version +1，故 stored 初态应 +2；
        # displayed 初态只走一跳应 +1。乐观锁仍用 before.version 校验。
        expected_jump = 2 if before["status"] == "stored" else 1
        rec.check(f"#{mid} 处理后 version 按跳数递增",
                  processed["version"] == before["version"] + expected_jump,
                  before["version"] + expected_jump, processed["version"],
                  f"initial={before['status']}，stored 两跳 +2 / displayed 一跳 +1")

        # 过期 version 再处理必须 409
        rec.status(f"#{mid} 过期 version 再处理 409", 409,
                   client.call("POST", f"/api/v1/messages/{mid}/process", {"version": before["version"]}))

        request_id = f"scenario-{mid}-{int(datetime.now(timezone.utc).timestamp())}"
        text = args.reply_text
        if not args.allow_send:
            rec.check(f"#{mid} 真实发送未授权，跳过", False, "allow-send", "skipped",
                      "未加 --allow-send，不向平台发送")
            links.append(link)
            continue
        reply_status, reply_body = client.call("POST", f"/api/v1/messages/{mid}/reply",
                                              {"text": text, "client_request_id": request_id})
        rec.status(f"#{mid} 回复受理 202", 202, (reply_status, reply_body))
        link["client_request_id"] = request_id
        link["reply_text"] = text

        final = None
        for _ in range(60):
            _, view = client.call("GET", f"/api/v1/messages/{mid}")
            if view["status"] in ("replied", "send_failed", "dead", "confirmed"):
                final = view
                break
            time.sleep(1)
        rec.check(f"#{mid} 出站到达终态 replied", bool(final) and final["status"] == "replied",
                  "replied", (final or {}).get("status"), "send_failed 表示平台拒绝，如实记录")
        link["after_send_status"] = (final or {}).get("status")
        link["after_send_version"] = (final or {}).get("version")

        dup_status, dup_body = client.call("POST", f"/api/v1/messages/{mid}/reply",
                                          {"text": text, "client_request_id": request_id})
        rec.check(f"#{mid} 同 client_request_id 重复回复被拦截", dup_status == 409,
                  409, dup_status, json.dumps(dup_body, ensure_ascii=False)[:160])
        link["duplicate_reply"] = {"status": dup_status, "body": dup_body}

        row = conn.execute("SELECT payload_json FROM messages WHERE id=?", (mid,)).fetchone()
        key = (json.loads(row["payload_json"]).get("content") or {}).get("receipt_key")
        link["receipt_key_sha256"] = fp(key) if key else None
        rec.check(f"#{mid} 出站回执键已结构化留存", bool(key), "non-empty",
                  "present" if key else "missing", "PROD-01 receipt_key")

        query = None
        if key and platform in adapters:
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
        link["receipt_query"] = query
        rec.check(f"#{mid} 平台回执主动查询成功", bool(query and query.get("ok")),
                  "ok=True", query, "只读查询，不代 mark 已读")

        receipt = {"ok": bool(query and query.get("ok"))}
        confirm_status, confirm_body = client.call("POST", f"/api/v1/messages/{mid}/confirm",
                                                  {"receipt": receipt})
        rec.check(f"#{mid} 回执确认 confirmed",
                  confirm_status == 200 and (confirm_body or {}).get("result") == "confirmed",
                  "confirmed", (confirm_body or {}).get("result"),
                  "ok 取自真实平台查询结果，非人工断言")
        again_status, again_body = client.call("POST", f"/api/v1/messages/{mid}/confirm",
                                              {"receipt": receipt})
        rec.check(f"#{mid} 重复回执返回 duplicate 不改状态",
                  (again_body or {}).get("result") == "duplicate", "duplicate",
                  (again_body or {}).get("result"))

        history = [{"to": r["to_status"], "reason": r["reason"], "actor": r["actor"]}
                   for r in conn.execute(
                       "SELECT to_status, reason, actor FROM message_status_history "
                       "WHERE message_id=? ORDER BY id", (mid,))]
        link["status_chain"] = [h["to"] for h in history]
        link["status_history"] = history
        print(f"链路 #{mid} 状态链: {' -> '.join(link['status_chain'])}")
        links.append(link)

    conn.close()
    return {"links": links, "allow_send": args.allow_send,
            "adapters": sorted(adapters)}


def phase_ai(client: Client, rec: Recorder, args):
    _, providers = client.call("GET", "/api/v1/ai/providers")
    rec.check("AI 注册表返回 3 供应商", len(providers["providers"]) == 3, 3,
              len(providers["providers"]),
              ",".join(p["id"] for p in providers["providers"]))
    rec.check("未配置密钥的候选供应商如实标注",
              all(p["key_present"] is False for p in providers["providers"]
                  if p["id"] in ("deepseek", "doubao")),
              "key_present=False",
              {p["id"]: p["key_present"] for p in providers["providers"]})
    before_active = providers["active"]
    _, switched = client.call("PUT", "/api/v1/ai/active",
                              {"provider": "mock", "model": "mock/pro", "scene": "summary"})
    rec.check("运行时切换激活模型生效", switched["active"] == "mock/pro", "mock/pro", switched["active"])
    rec.check("切换无需重启", switched.get("restarted") is False, False, switched.get("restarted"))

    _, items = discover(client)
    summaries = []
    for item in items[: args.expect_inbound]:
        mid = item["message_id"]
        _, pre = client.call("GET", f"/api/v1/messages/{mid}")
        status, summary = client.call("POST", f"/api/v1/messages/{mid}/summary")
        _, post = client.call("GET", f"/api/v1/messages/{mid}")
        rec.check(f"#{mid} 摘要可回溯 message_id",
                  status == 200 and summary.get("message_id") == mid, mid, summary.get("message_id"))
        # DEF-01 台账观察项 2（2026-12-19 更正）：产品摘要实际返回
        # message_id / summary / degraded / source / provider / model / error_kind / latency_ms，
        # 无独立 source_message_id；message_id 本身可回溯。改为校验 source 与 degraded
        # 口径自洽、provider/model/summary 完整。
        source = summary.get("source")
        expected_source = "rule" if summary.get("degraded") else "ai"
        rec.check(f"#{mid} 摘要 source/degraded 自洽且字段完整",
                  source == expected_source and isinstance(summary.get("degraded"), bool)
                  and bool(summary.get("provider")) and bool(summary.get("model"))
                  and isinstance(summary.get("summary"), str) and bool(summary.get("summary").strip()),
                  f"source={expected_source}、degraded 为 bool、provider/model/summary 非空",
                  {"source": source, "degraded": summary.get("degraded"),
                   "provider": summary.get("provider"), "model": summary.get("model")})
        rec.check(f"#{mid} 摘要不改状态与版本",
                  (pre["status"], pre["version"]) == (post["status"], post["version"]),
                  (pre["status"], pre["version"]), (post["status"], post["version"]),
                  "摘要只读，主闭环不阻断")
        summaries.append({"message_id": mid, "provider": summary.get("provider"),
                          "model": summary.get("model"), "degraded": summary.get("degraded"),
                          "source": source, "error_kind": summary.get("error_kind"),
                          "summary_text": summary.get("summary")})
    _, metrics = client.call("GET", "/api/v1/ai/metrics")
    rec.check("AI 指标按实际调用入库", metrics["calls"] >= len(summaries),
              f">={len(summaries)}", metrics["calls"], json.dumps(metrics, ensure_ascii=False))
    client.call("PUT", "/api/v1/ai/active",
                {"provider": "mock", "model": before_active, "scene": "summary"})
    return {"before_active": before_active, "summaries": summaries, "metrics": metrics}


def phase_overview(client: Client, rec: Recorder, args):
    _, stats = client.call("GET", "/api/v1/stats")
    _, todos = client.call("GET", "/api/v1/todos")
    _, page = client.call("GET", "/api/v1/messages?limit=100")
    items = page["items"]
    archived = [m for m in items if m["status"] in ARCHIVE_STATUSES]
    active = [m for m in items if m["status"] not in ARCHIVE_STATUSES]
    total = stats["total"]
    confirmed = stats["by_status"].get("confirmed", 0)
    expect_rate = round(confirmed / total, 4) if total else 0.0
    rec.check("统计总数与消息列表一致", total == len(items), len(items), total)
    rec.check("闭环完成率口径 confirmed/total", stats["completion_rate"] == expect_rate,
              expect_rate, stats["completion_rate"])
    rec.check("待回执数等于 replied 计数",
              stats["awaiting_receipt"] == stats["by_status"].get("replied", 0),
              stats["by_status"].get("replied", 0), stats["awaiting_receipt"])
    rec.check("归档集合=confirmed/dead", len(archived) == confirmed + stats["by_status"].get("dead", 0),
              confirmed + stats["by_status"].get("dead", 0), len(archived))
    rec.check("待办 summary 与 items 口径一致",
              todos["summary"]["total"] == len(todos["items"]),
              len(todos["items"]), todos["summary"]["total"])
    rec.check("分类建议逐条可追踪 message_id",
              all(s.get("message_id") for s in stats["suggestions"]),
              "all non-empty", len(stats["suggestions"]))
    rec.check("平台维度覆盖飞书与钉钉",
              set(stats["by_platform"]) >= {"feishu", "dingtalk"},
              "feishu+dingtalk", stats["by_platform"])
    return {"stats": stats, "todos_summary": todos["summary"],
            "active_count": len(active), "archived_count": len(archived),
            "archived_ids": [m["message_id"] for m in archived],
            "by_status": stats["by_status"]}


def phase_ws(client: Client, rec: Recorder, args):
    import asyncio

    import websockets

    ws_url = args.base.replace("http://", "ws://").replace("https://", "wss://") + "/ws/v1"
    cookie = "; ".join(f"{c.name}={c.value}" for c in client.jar)

    async def unauth():
        try:
            async with websockets.connect(ws_url) as ws:
                frame = await asyncio.wait_for(ws.recv(), timeout=5)
                return {"outcome": "opened", "frame": str(frame)[:200]}
        except Exception as exc:  # noqa: BLE001 - 记录真实可观测结果
            response = getattr(exc, "response", None)
            return {"outcome": type(exc).__name__, "detail": str(exc)[:200],
                    "http_status": getattr(response, "status_code", None)}

    async def ready():
        async with websockets.connect(ws_url, additional_headers={"Cookie": cookie}) as ws:
            return json.loads(await asyncio.wait_for(ws.recv(), timeout=10))

    async def listen(seconds):
        events = []
        async with websockets.connect(ws_url, additional_headers={"Cookie": cookie}) as ws:
            events.append(json.loads(await asyncio.wait_for(ws.recv(), timeout=10)))
            deadline = time.time() + seconds
            while time.time() < deadline:
                try:
                    frame = await asyncio.wait_for(ws.recv(), timeout=max(0.5, deadline - time.time()))
                    events.append(json.loads(frame))
                except (asyncio.TimeoutError, websockets.exceptions.ConnectionClosed):
                    break
        return events

    unauth_result = asyncio.run(unauth())
    rec.check("未认证 WebSocket 不得建立可用连接",
              unauth_result["outcome"] != "opened", "rejected", unauth_result,
              "契约声明 4401；记录客户端真实可观测结果")
    ready_frame = asyncio.run(ready())
    rec.check("已认证 WS 首帧 connection.ready",
              ready_frame.get("type") == "connection.ready", "connection.ready", ready_frame.get("type"))
    rec.check("connection.ready 携带 cursor", isinstance(ready_frame.get("cursor"), int),
              "int", ready_frame.get("cursor"))

    _, page_all = client.call("GET", "/api/v1/messages?limit=100")
    cur = ready_frame.get("cursor") or 0
    _, page_after = client.call("GET", f"/api/v1/messages?cursor={cur}")
    rec.check("按 cursor 补拉不返回旧消息",
              all((m.get("cursor") or 0) > cur for m in (page_after or {}).get("items", [])),
              f"all cursor > {cur}", len((page_after or {}).get("items", [])),
              "断线重连补拉去重的服务端侧前提")

    events = []
    if args.listen_seconds > 0:
        print(f"监听 WS 事件 {args.listen_seconds}s ...")
        events = asyncio.run(listen(args.listen_seconds))
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / "ws-events.jsonl").write_text(
            "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in events),
            encoding="utf-8", newline="\n")
        print(f"捕获 {len(events)} 帧 -> .runtime/scenario-20261216/ws-events.jsonl")
    return {"unauth": unauth_result, "ready": ready_frame,
            "listened_seconds": args.listen_seconds, "events": events,
            "message_count": len((page_all or {}).get("items", []))}


PHASES = {"boundary": phase_boundary, "loop": phase_loop, "ai": phase_ai,
          "overview": phase_overview, "ws": phase_ws}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="真实场景可用性跑测驱动")
    parser.add_argument("--phase", required=True, choices=sorted(PHASES))
    parser.add_argument("--base", default=BASE)
    parser.add_argument("--db", default=str(ROOT / ".runtime" / "scenario-20261216.sqlite3"))
    parser.add_argument("--allow-send", action="store_true", help="授权向测试企业真实发送")
    parser.add_argument("--expect-inbound", type=int, default=3)
    parser.add_argument("--listen-seconds", type=int, default=0, help="ws 阶段监听事件的秒数")
    parser.add_argument("--reply-text", default="收到，这条回复来自统一入口（12-16 真实场景可用性跑测）")
    args = parser.parse_args(argv)

    client = Client(args.base)
    if not client.login():
        print("登录失败，检查 UM_ADMIN_USERNAME / UM_ADMIN_PASSWORD")
        return 5
    rec = Recorder(args.base)
    extra = PHASES[args.phase](client, rec, args)
    doc = rec.save(args.phase, extra)
    return 0 if doc["passed"] == doc["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())