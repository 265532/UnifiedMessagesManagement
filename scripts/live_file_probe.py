#!/usr/bin/env python3
"""PROD-02 真机文件/图片发送探针（须 Owner 另行批准真实发送）。

链路：本仓库 Adapter.upload_media（oapi media/upload / im/v1/files / im/v1/images）→
build_send_payload（sampleFile/sampleImageMsg / msg_type=file/image）→ send → 平台回执。
会话范围：仅 Owner 已触发的测试会话（钉钉单聊 id6、飞书群 id8），每平台 1 文件 + 1 图片。
--only feishu:image 等可仅重跑失败腿，成功腿沿用上次证据，不重复发送。
脱敏：media_id/file_key/image_key/收件人仅 SHA-256 前 32 位；凭据仅本地 .env。
退出码：0=四腿全成功；2=任一失败；5=凭证/装配失败；6=未提供批准人。
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.runtime.credentials import load_credentials  # noqa: E402
from src.runtime.serve import build_adapters  # noqa: E402

PDF_BYTES = (
    b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
    b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
    b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]>>endobj\n"
    b"trailer<</Root 1 0 R>>\n%%EOF"
)
PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)
LEGS = (("file", PDF_BYTES, "prod02-test.pdf"), ("image", PNG_BYTES, "prod02-test.png"))


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def fp(v):
    return hashlib.sha256(str(v).encode("utf-8")).hexdigest()[:32]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--approved-by", required=True)
    parser.add_argument("--only", default="", help="仅重跑指定腿，如 feishu:image（逗号分隔）")
    parser.add_argument("--out", default=str(ROOT / ".harness/evidence/PROD-02/live-file-probe.json"))
    args = parser.parse_args()
    if not args.approved_by.strip():
        raise SystemExit(6)
    only = {s.strip() for s in args.only.split(",") if s.strip()}

    out = Path(args.out)
    prev = {}
    if out.is_file():
        prev = json.loads(out.read_text(encoding="utf-8")).get("platforms", {})

    adapters = build_adapters(load_credentials())
    conn = sqlite3.connect(f"file:{(ROOT / '.runtime' / 'unified.sqlite3').as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row

    def context(mid):
        row = conn.execute("SELECT payload_json FROM reply_contexts WHERE message_id=?", (mid,)).fetchone()
        return json.loads(row["payload_json"]) if row else {}

    stamp = int(datetime.now(timezone.utc).timestamp())
    results = {}
    for platform, mid, adapter in (("dingtalk", 6, adapters["dingtalk"]), ("feishu", 8, adapters["feishu"])):
        entry = dict(prev.get(platform, {}))
        probes = {p["kind"]: p for p in entry.get("probes", [])}
        ctx = context(mid)
        if platform == "dingtalk":
            target = ctx.get("sender_staff_id")
            entry["recipient_fp"] = fp(target)
            channel = "robot_chat"
            extra = {"recipient": target}
            missing_reason = "缺少入站 sender_staff_id，拒绝冒充收件人"
        else:
            target = ctx.get("platform_message_id")
            entry["reply_to_fp"] = fp(target)
            channel = "reply"
            extra = {"reply_to": target}
            missing_reason = "缺少入站 message_id，无法原路回复"
        entry["conversation_fp"] = fp(mid)
        if not target:
            entry["send_ok"] = False
            entry["reason"] = missing_reason
            results[platform] = entry
            continue
        for kind, content, name in LEGS:
            if only and f"{platform}:{kind}" not in only:
                continue
            probe = {"kind": kind, "probed_at": now_iso(), "approved_by": args.approved_by}
            try:
                up = adapter.upload_media(content, kind, name)
                key_field = "media_id" if platform == "dingtalk" else (
                    "file_key" if kind == "file" else "image_key")
                probe["media_fp"] = fp(up[key_field])
                media = {"kind": kind, "file_name": name}
                media[key_field] = up[key_field]
                payload = adapter.build_send_payload({
                    "client_request_id": f"prod02-{platform[:2]}-{kind}-{stamp}",
                    "channel": channel, "media": media, **extra,
                })
                res = adapter.send(payload)
                probe["errcode" if platform == "dingtalk" else "code"] = res.get(
                    "errcode" if platform == "dingtalk" else "code")
                probe["http_status"] = res.get("http_status")
                probe["ok"] = bool(res.get("ok"))
            except Exception as exc:  # noqa: BLE001 - 失败如实记录
                probe["ok"] = False
                probe["error"] = f"{type(exc).__name__}: {exc}"
            probes[kind] = probe
        entry["probes"] = [probes[k] for k, _, _ in LEGS if k in probes]
        entry["send_ok"] = all(p.get("ok") for p in entry["probes"]) and len(entry["probes"]) == 2
        file_probes = [p for p in entry["probes"] if p["kind"] == "file"]
        if file_probes:
            entry["live_probe"] = file_probes[0]
        results[platform] = entry

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({
        "schema_version": 1, "task_id": "PROD-02", "generated_at": now_iso(),
        "approved_by": args.approved_by, "platforms": results,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    all_ok = all(e.get("send_ok") for e in results.values())
    print(json.dumps({k: v.get("send_ok") for k, v in results.items()}, ensure_ascii=False))
    raise SystemExit(0 if all_ok else 2)


if __name__ == "__main__":
    main()