#!/usr/bin/env python3
"""PROD-01 平台回执主动查询真机可用性探针（本仓库 Adapter 真实发送 + 只读查询）。

边界：
- 仅用于已获 Owner 明确批准的真实测试企业联调；--approved-by 必填并落盘留痕。
- 收件人取自本地运行时库中 Owner 本人最近一条入站消息的发送者标识（不查通讯录、
  不群发、不向任何第三方发送）；凭据仅经 src.runtime.credentials 从本地 .env 读取。
- 每平台仅发 1 条无业务含义测试文本，随后只读查询已读回执（钉钉 readStatus /
  飞书 read_users），不做任何写操作、不代 mark 已读。
- 落盘脱敏：收件人标识仅存 SHA-256 前 32 位；processQueryKey / 出站 message_id
  仅存 SHA-256 前 32 位；已读列表仅存状态计数，不存任何用户标识；token 绝不落盘。

退出码：0=双平台探针完成（含 unavailable 如实记录）；2=发送或查询异常中断；5=凭证缺失。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.runtime.credentials import load_credentials  # noqa: E402
from src.runtime.outbox import receipt_key_from_result  # noqa: E402
from src.runtime.serve import build_adapters  # noqa: E402

PROBE_TEXT = "PROD-01 回执查询可用性测试消息（无业务含义，可忽略）"


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def fp(value: str) -> str:
    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()[:32]


def latest_inbound_sender(db_path: Path, platform: str) -> dict:
    conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            "SELECT payload_json FROM messages WHERE direction='inbound' AND platform=? "
            "ORDER BY id DESC LIMIT 1",
            (platform,),
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        raise SystemExit(f"运行时库缺少 {platform} 入站记录，无法确定 Owner 本人收件标识")
    payload = json.loads(row["payload_json"])
    return {
        "sender": payload.get("sender", {}).get("platform_user_id", ""),
        "conversation": payload.get("conversation", {}).get("platform_conversation_id", ""),
        "platform_message_id": payload.get("platform_message_id", ""),
    }


def legacy_dingtalk_key() -> str:
    """12-07 真机单聊回执键（24h 窗口已过）；仅用于只读探测查询通道可达性/鉴权。"""
    path = ROOT / ".harness" / "evidence" / "IM-04" / "adapter-live-run-2026-12-07.json"
    text = path.read_text(encoding="utf-8")
    match = re.search(r"processQueryKey=([A-Za-z0-9+/=]+)", text)
    return match.group(1) if match else ""


def sanitize_query(platform: str, result: dict) -> dict:
    body = result.get("response") or {}
    out = {
        "ok": bool(result.get("ok")),
        "http_status": body.get("http_status"),
    }
    if platform == "dingtalk":
        out["code"] = body.get("code")
        out["send_status"] = body.get("sendStatus")
        reads = body.get("messageReadInfoList") or []
        out["read_count"] = sum(1 for i in reads if i.get("readStatus") == "READ")
        out["unread_count"] = sum(1 for i in reads if i.get("readStatus") == "UNREAD")
    else:
        out["code"] = body.get("code")
        out["msg"] = body.get("msg")
        items = (body.get("data") or {}).get("items") or []
        out["read_count"] = len(items)
    return out


def probe_platform(platform: str, adapter, ids: dict, approved_by: str) -> dict:
    record = {"platform": platform, "probed_at": now_iso(), "approved_by": approved_by}
    if platform == "dingtalk":
        # 降级路径：单聊 batchSend 需实时入站 senderStaffId（不落库），Owner 未在线触发入站；
        # 改用 12-07 真机回执键只读探测 readStatus（24h 窗口已过，预期非成功，如实记录）。
        key = legacy_dingtalk_key()
        record["recipient_sha256"] = fp(ids["sender"])
        record["send"] = None
        record["receipt_key_sha256"] = fp(key) if key else None
        record["probe_mode"] = "read_only_legacy_key_24h_expired"
        if not key:
            record.update(availability="unavailable", reason="缺少历史回执键，无法探测")
            return record
        query_result = adapter.query_receipt(key)
        record["query"] = sanitize_query(platform, query_result)
        record["availability"] = "available" if query_result.get("ok") else "unavailable"
        if not query_result.get("ok"):
            record["reason"] = "readStatus 实测返回非成功（12-07 回执键超 24h 窗口）；查询通道可达性与鉴权以本次真实返回为准"
        return record
    # 飞书：原路回复 Owner 本人最近入站消息（im_send 需 open_id，库中为 user_id，故走 reply 通道）
    reply_to = ids.get("platform_message_id")
    record["recipient_sha256"] = fp(ids["sender"])
    if not reply_to:
        record.update(availability="unavailable", reason="运行时库入站记录缺少 platform_message_id")
        return record
    outbound = {
        "text": PROBE_TEXT,
        "channel": "reply",
        "reply_to": reply_to,
        "client_request_id": f"probe-{platform}-{int(datetime.now(timezone.utc).timestamp())}",
    }
    payload = adapter.build_send_payload(outbound)
    send_result = adapter.send(payload)
    body = send_result.get("response") or {}
    record["send"] = {
        "ok": bool(send_result.get("ok")),
        "http_status": body.get("http_status"),
        "code": body.get("code", body.get("errcode")),
        "msg": body.get("msg", body.get("errmsg")),
    }
    key = receipt_key_from_result(platform, send_result)
    record["receipt_key_sha256"] = fp(key) if key else None
    if not send_result.get("ok") or not key:
        record.update(availability="unavailable", reason="发送失败或缺回执查询键，查询通道不可实测")
        return record
    query_result = adapter.query_receipt(key)
    record["query"] = sanitize_query(platform, query_result)
    record["availability"] = "available" if query_result.get("ok") else "unavailable"
    if not query_result.get("ok"):
        record["reason"] = f"查询返回非成功: {record['query']}"
    return record


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="PROD-01 回执查询真机可用性探针")
    parser.add_argument("--approved-by", required=True, help="Owner 真实批准人姓名")
    parser.add_argument("--db", default=str(ROOT / ".runtime" / "unified.sqlite3"))
    parser.add_argument("--out", default=str(ROOT / ".harness" / "evidence" / "PROD-01" / "live-probe-2026-12-15.json"))
    args = parser.parse_args(argv)

    adapters = build_adapters(load_credentials())
    platforms = {}
    for platform in ("dingtalk", "feishu"):
        adapter = adapters.get(platform)
        if adapter is None:
            platforms[platform] = {
                "platform": platform, "probed_at": now_iso(),
                "approved_by": args.approved_by,
                "availability": "unavailable", "reason": "凭据缺失，通道未装配",
            }
            continue
        ids = latest_inbound_sender(Path(args.db), platform)
        platforms[platform] = probe_platform(platform, adapter, ids, args.approved_by)

    evidence = {
        "schema_version": 1,
        "task_id": "PROD-01",
        "evidence_type": "real",
        "source_type": "repository_adapter",
        "producer": "本仓库 connectors/<platform>_adapter.py + src/runtime/transports.py（真实测试企业）",
        "method": "repository_adapter_live_probe：飞书原路回复 Owner 本人入站消息 1 条 + read_users 只读查询；钉钉以 12-07 过期回执键只读探测 readStatus（降级路径，Owner 未在线触发入站）",
        "approved_by": args.approved_by,
        "captured_at": now_iso(),
        "platforms": platforms,
        "sanitization": "收件人/回执键仅存 SHA-256 前 32 位；已读列表仅存计数；token 与密钥不落盘。",
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    for platform, rec in platforms.items():
        send = rec.get("send") or {}
        print(f"{platform}: availability={rec.get('availability')} send_ok={send.get('ok')} query={rec.get('query')}")
    print(f"evidence: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())