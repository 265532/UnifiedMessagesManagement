#!/usr/bin/env python3
"""PROD-02 真机文件/图片发送探针（须 Owner 另行批准真实发送）。

链路：本仓库 Adapter.upload_media（oapi media/upload / im/v1/files / im/v1/images）→
build_send_payload（sampleFile/sampleImageMsg / msg_type=file/image）→ send → 平台回执。
会话范围：仅 Owner 已触发的测试会话（钉钉单聊 id6、飞书群 id8），每平台 1 文件 + 1 图片。
脱敏：media_id/file_key/image_key/收件人仅 SHA-256 前 32 位；凭据仅本地 .env。
退出码：0=四链路全成功；2=任一失败；5=凭证/装配失败；6=未提供批准人。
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


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def fp(v):
    return hashlib.sha256(str(v).encode("utf-8")).hexdigest()[:32]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--approved-by", required=True)
    parser.add_argument("--out", default=str(ROOT / ".harness/evidence/PROD-02/live-file-probe.json"))
    args = parser.parse_args()
    if not args.approved_by.strip():
        raise SystemExit(6)

    adapters = build_adapters(load_credentials())
    conn = sqlite3.connect(f"file:{(ROOT / '.runtime' / 'unified.sqlite3').as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row

    def context(mid):
        row = conn.execute("SELECT payload_json FROM reply_contexts WHERE message_id=?", (mid,)).fetchone()
        return json.loads(row["payload_json"]) if row else {}

    results = {}
    stamp = int(datetime.now(timezone.utc).timestamp())

    # 钉钉单聊 id6：robot_chat 文件 + 图片
    dt = adapters["dingtalk"]
    ctx6 = context(6)
    staff = ctx6.get("sender_staff_id")
    dt_entry = {"conversation_fp": fp(6), "recipient_fp": fp(staff), "probes": []}
    if not staff:
        dt_entry["send_ok"] = False
        dt_entry["reason"] = "缺少入站 sender_staff_id，拒绝冒充收件人"
    else:
        ok_all = True
        for kind, content, name in (("file", PDF_BYTES, "prod02-test.pdf"), ("image", PNG_BYTES, "prod02-test.png")):
            probe = {"kind": kind, "probed_at": now_iso(), "approved_by": args.approved_by}
            try:
                up = dt.upload_media(content, kind, name)
                probe["media_fp"] = fp(up["media_id"])
                payload = dt.build_send_payload({
                    "client_request_id": f"prod02-dt-{kind}-{stamp}",
                    "channel": "robot_chat", "recipient": staff,
                    "media": {"kind": kind, "media_id": up["media_id"], "file_name": name},
                })
                res = dt.send(payload)
                probe["errcode"] = res.get("errcode")
                probe["http_status"] = res.get("http_status")
                probe["ok"] = bool(res.get("ok"))
            except Exception as exc:  # noqa: BLE001 - 失败如实记录
                probe["ok"] = False
                probe["error"] = f"{type(exc).__name__}: {exc}"
            ok_all = ok_all and probe["ok"]
            dt_entry["probes"].append(probe)
        dt_entry["send_ok"] = ok_all
        dt_entry["live_probe"] = dt_entry["probes"][0]
    results["dingtalk"] = dt_entry

    # 飞书群 id8：reply 文件 + 图片
    fs = adapters["feishu"]
    ctx8 = context(8)
    reply_to = ctx8.get("platform_message_id")
    fs_entry = {"conversation_fp": fp(8), "reply_to_fp": fp(reply_to), "probes": []}
    if not reply_to:
        fs_entry["send_ok"] = False
        fs_entry["reason"] = "缺少入站 message_id，无法原路回复"
    else:
        ok_all = True
        for kind, content, name in (("file", PDF_BYTES, "prod02-test.pdf"), ("image", PNG_BYTES, "prod02-test.png")):
            probe = {"kind": kind, "probed_at": now_iso(), "approved_by": args.approved_by}
            try:
                up = fs.upload_media(content, kind, name)
                key_field = "file_key" if kind == "file" else "image_key"
                probe["media_fp"] = fp(up[key_field])
                payload = fs.build_send_payload({
                    "client_request_id": f"prod02-fs-{kind}-{stamp}",
                    "channel": "reply", "reply_to": reply_to,
                    "media": {"kind": kind, key_field: up[key_field]},
                })
                res = fs.send(payload)
                probe["code"] = res.get("code")
                probe["http_status"] = res.get("http_status")
                probe["ok"] = bool(res.get("ok"))
            except Exception as exc:  # noqa: BLE001
                probe["ok"] = False
                probe["error"] = f"{type(exc).__name__}: {exc}"
            ok_all = ok_all and probe["ok"]
            fs_entry["probes"].append(probe)
        fs_entry["send_ok"] = ok_all
        fs_entry["live_probe"] = fs_entry["probes"][0]
    results["feishu"] = fs_entry

    out = Path(args.out)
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