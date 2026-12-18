"""文件传输双向闭环 · 独立原型后端（纯新增，不改动任何 Harness 已绑定文件）。

设计边界（如实声明，勿对外夸大）：
- 这是**独立可运行原型**，不是把功能并入主产品；不改 ``contracts/``（G2 冻结）、
  不改 ``src/runtime/app.py``、不改 ``web/src/``，也不产生任何 Harness 验收证据。
- 平台侧一律使用离线 ``MockTransport`` 注入现有 Adapter，**不连接真实平台、不读取任何
  真实凭据、不向真实用户发消息**。响应里的 errcode=0 / code=0 均为 mock，不代表平台连通。
- 复用的是仓库既有能力：``connectors/*_adapter.py`` 的 ``upload_media`` /
  ``build_send_payload`` / ``send``（含重试与幂等编排），以及 ``contracts/message.schema.json``
  的 ``message_type=file`` + ``content.attachments[]`` 形状。

闭环：入站（平台文件事件 → 落地 + SHA-256）→ 展示/下载 → 处理 → 上传并原路回复
      → 平台编排（mock）→ 状态回流（replied / confirmed）。

运行：``python prototype/file_transfer/server.py --port 8010``
"""

from __future__ import annotations

import argparse
import hashlib
import json
import mimetypes
import os
import re
import sys
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from connectors.dingtalk_adapter import DingTalkAdapter  # noqa: E402
from connectors.feishu_adapter import FeishuAdapter  # noqa: E402

# --------------------------------------------------------------------------- 常量

MAX_FILE_BYTES = 8 * 1024 * 1024
ALLOWED_EXT = {
    "txt", "md", "csv", "json", "log", "pdf",
    "png", "jpg", "jpeg", "gif", "webp", "bmp",
    "doc", "docx", "xls", "xlsx", "ppt", "pptx",
    "zip", "mp4", "opus", "mp3",
}
ALLOWED_MIME = {
    "text/plain", "text/markdown", "text/csv", "application/json",
    "application/pdf", "image/png", "image/jpeg", "image/gif", "image/webp", "image/bmp",
    "application/msword",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.ms-excel",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.ms-powerpoint",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "application/zip", "video/mp4", "audio/opus", "audio/mpeg",
    "application/octet-stream",
}
MOCK_ROBOT_CODE = "prototype-mock-robot-code"  # 显式占位，非真实凭据

ALLOWED_TRANSITIONS = {
    "received": {"stored", "send_failed"},
    "stored": {"displayed", "send_failed"},
    "displayed": {"processed", "replying", "replied", "send_failed"},
    "processed": {"replying", "replied", "send_failed"},
    "replying": {"replied", "send_failed"},
    "replied": {"confirmed", "replying", "send_failed"},
    "confirmed": {"replying", "send_failed"},
    "send_failed": {"replying"},
}


class PrototypeError(Exception):
    def __init__(self, status: int, code: str, message: str, retryable: bool = False):
        super().__init__(message)
        self.status, self.code, self.message, self.retryable = status, code, message, retryable


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _safe_name(name: str) -> str:
    """文件名净化：去路径、去 NUL/控制字符，拒绝遍历。"""
    if not isinstance(name, str) or not name.strip():
        raise PrototypeError(400, "invalid_file_name", "文件名不能为空")
    cleaned = name.replace("\\", "/").split("/")[-1].strip()
    cleaned = "".join(c for c in cleaned if ord(c) >= 32 and c not in "\x7f")
    if not cleaned or cleaned in {".", ".."}:
        raise PrototypeError(400, "invalid_file_name", "文件名非法")
    if len(cleaned) > 255:
        raise PrototypeError(400, "invalid_file_name", "文件名过长")
    return cleaned


def _mime_of(name: str, declared: str | None) -> str:
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in ALLOWED_EXT:
        raise PrototypeError(400, "unsupported_extension", f"不支持的文件扩展名: {ext or '(无)'}")
    guess = mimetypes.guess_type(name)[0] or "application/octet-stream"
    mime = (declared or "").split(";", 1)[0].strip().lower() or guess
    if mime not in ALLOWED_MIME:
        raise PrototypeError(400, "unsupported_mime", f"不支持的 MIME 类型: {mime}")
    return mime


def _validate_file(name: str, declared_mime: str | None, data: bytes) -> tuple[str, str, str]:
    safe = _safe_name(name)
    mime = _mime_of(safe, declared_mime)
    if not data:
        raise PrototypeError(400, "empty_file", "空文件拒绝上传（失败关闭）")
    if len(data) > MAX_FILE_BYTES:
        raise PrototypeError(413, "file_too_large", f"文件超过 {MAX_FILE_BYTES} 字节上限")
    return safe, mime, _sha256(data)


# --------------------------------------------------------------------------- 平台 Mock 编排

class MockTransport:
    """离线平台 transport：只记录调用并给出结构正确的 mock 响应，绝不发网络请求。

    ``upload_media`` 与 ``send`` 的编排仍由仓库现有 Adapter 完成；这里只替换最外层 I/O。
    """

    def __init__(self, platform: str):
        self.platform = platform
        self.calls: list[dict] = []

    def __call__(self, payload: dict) -> dict:
        channel = str(payload.get("channel") or "")
        self.calls.append({
            "channel": channel,
            "at": _now(),
            "body_keys": sorted((payload.get("body") or {}).keys()),
            "file_name": payload.get("file_name"),
            "mock": True,
        })
        if channel == "media_upload":
            digest = _sha256(payload.get("content_bytes") or b"")[:16]
            if self.platform == "dingtalk":
                return {"errcode": 0, "errmsg": "ok", "media_id": f"mock_media_{digest}",
                        "http_status": 200, "mock": True}
            key = "image_key" if payload.get("kind") == "image" else "file_key"
            return {"code": 0, "msg": "success", "data": {key: f"mock_{key}_{digest}"},
                    "http_status": 200, "mock": True}
        if self.platform == "dingtalk":
            return {"errcode": 0, "errmsg": "ok", "processQueryKey": "mock_receipt_key",
                    "http_status": 200, "mock": True}
        return {"code": 0, "msg": "success", "data": {"message_id": "mock_platform_message_id"},
                "http_status": 200, "mock": True}

    def summary(self) -> list[dict]:
        return [dict(c) for c in self.calls]


def _make_adapter(platform: str, transport: MockTransport):
    if platform == "dingtalk":
        return DingTalkAdapter(
            credentials={"client_id": MOCK_ROBOT_CODE}, transport=transport,
            sleeper=lambda _s: None, retry_rejected_only=True,
        )
    if platform == "feishu":
        return FeishuAdapter(
            transport=transport, sleeper=lambda _s: None, retry_rejected_only=True,
        )
    raise PrototypeError(400, "unsupported_platform", f"不支持的平台: {platform}")


# --------------------------------------------------------------------------- 原型服务

class FileTransferService:
    """内存态 + JSON 落盘的原型服务；blob 用内容寻址存放，避免路径穿越。"""

    def __init__(self, root: Path):
        self.root = root
        self.blob_dir = root / "blobs"
        self.blob_dir.mkdir(parents=True, exist_ok=True)
        self.state_path = root / "state.json"
        self.lock = threading.RLock()
        if self.state_path.exists():
            self.state = json.loads(self.state_path.read_text(encoding="utf-8"))
        else:
            self.state = {"version": 1, "next_id": 1, "messages": {},
                          "by_event": {}, "by_request": {}}
            self._save()

    # -- 持久化 -------------------------------------------------------------
    def _save(self) -> None:
        tmp = self.state_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self.state, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.state_path)

    def _blob_path(self, digest: str) -> Path:
        if not re.fullmatch(r"[a-f0-9]{64}", digest):
            raise PrototypeError(400, "invalid_blob", "blob 标识非法")
        return self.blob_dir / digest

    def _put_blob(self, data: bytes, digest: str) -> str:
        path = self._blob_path(digest)
        if not path.exists():
            path.write_bytes(data)
        return f"blobs/{digest}"

    def _read_blob(self, digest: str) -> bytes:
        path = self._blob_path(digest)
        if not path.exists():
            raise PrototypeError(404, "blob_missing", "文件实体缺失")
        data = path.read_bytes()
        if _sha256(data) != digest:
            raise PrototypeError(409, "checksum_mismatch", "文件 SHA-256 校验失败")
        return data

    # -- 内部工具 -----------------------------------------------------------
    def _get(self, message_id: int) -> dict:
        msg = self.state["messages"].get(str(message_id))
        if msg is None:
            raise PrototypeError(404, "message_not_found", f"消息 {message_id} 不存在")
        return msg

    @staticmethod
    def _transition(msg: dict, to: str, note: str, extra: dict | None = None) -> None:
        current = msg["status"]
        if to not in ALLOWED_TRANSITIONS.get(current, set()):
            raise PrototypeError(409, "illegal_transition", f"非法状态跃迁: {current} → {to}")
        msg["status"] = to
        msg["version"] += 1
        entry = {"at": _now(), "from": current, "to": to, "note": note}
        if extra:
            entry.update(extra)
        msg["timeline"].append(entry)

    @staticmethod
    def _attachment(name: str, mime: str, data: bytes, digest: str,
                    platform_file_id: str | None) -> dict:
        """严格对齐 contracts/message.schema.json 的 content.attachments[] 五项字段。"""
        return {
            "file_name": name,
            "mime_type": mime,
            "size_bytes": len(data),
            "platform_file_id": platform_file_id,
            "checksum_sha256": digest,
        }

    @staticmethod
    def _unified_envelope(platform: str, msg_id: int, direction: str, status: str,
                          text: str, attachments: list, occurred_at: str) -> dict:
        return {
            "schema_version": "1.0.0",
            "message_id": msg_id,
            "platform": platform,
            "conversation": {"platform_conversation_id": f"proto-{platform}-conv",
                             "conversation_type": "direct"},
            "sender": {"platform_user_id": "proto-sender", "display_name": None},
            "message_type": "file",
            "content": {"text": text, "attachments": attachments},
            "direction": direction,
            "status": status,
            "occurred_at": occurred_at,
            "version": 0,
        }

    # -- 入站 ---------------------------------------------------------------
    def ingest(self, *, platform: str, name: str, mime: str | None, data: bytes,
               platform_event_id: str, platform_file_id: str | None = None,
               text: str = "", sender: str = "proto-sender") -> dict:
        if platform not in {"feishu", "dingtalk"}:
            raise PrototypeError(400, "unsupported_platform", f"不支持的平台: {platform}")
        if not platform_event_id.strip():
            raise PrototypeError(400, "missing_event_id", "缺少 platform_event_id（入站幂等键）")
        with self.lock:
            known = self.state["by_event"].get(platform_event_id)
            if known is not None:
                return {"message": dict(self._get(known)), "duplicate": True}
            safe, mime, digest = _validate_file(name, mime, data)
            storage_path = self._put_blob(data, digest)
            mid = self.state["next_id"]
            self.state["next_id"] += 1
            att = self._attachment(safe, mime, data, digest, platform_file_id)
            msg = self._unified_envelope(platform, mid, "inbound", "received", text,
                                         [att], _now())
            msg["sender"] = {"platform_user_id": sender, "display_name": None}
            msg.update({
                "id": mid,
                "platform_event_id": platform_event_id,
                "platform_message_id": platform_file_id or f"proto-in-{mid}",
                "reply_to": None,
                "client_request_id": None,
                "timeline": [{"at": _now(), "from": None, "to": "received",
                              "note": f"收到 {platform} 文件消息（原型离线注入）", "mock": True}],
                "prototype": {"blob": digest, "storage_path": storage_path, "mock": True,
                              "platform_calls": []},
            })
            self._transition(msg, "stored", f"内容寻址落盘 + SHA-256 {digest[:12]}…")
            self.state["messages"][str(mid)] = msg
            self.state["by_event"][platform_event_id] = mid
            self._save()
            return {"message": dict(msg), "duplicate": False}

    # -- 展示与下载 ---------------------------------------------------------
    def list_messages(self) -> list[dict]:
        with self.lock:
            return [dict(m) for m in sorted(self.state["messages"].values(),
                                            key=lambda x: int(x["id"]))]

    def get_message(self, mid: int) -> dict:
        with self.lock:
            return dict(self._get(mid))

    def timeline(self, mid: int) -> list[dict]:
        return list(self.get_message(mid)["timeline"])

    def mark_displayed(self, mid: int) -> dict:
        with self.lock:
            msg = self._get(mid)
            if msg["status"] != "stored":
                return dict(msg)
            self._transition(msg, "displayed", "值班台展示")
            self._save()
            return dict(msg)

    def mark_processed(self, mid: int) -> dict:
        with self.lock:
            msg = self._get(mid)
            if msg["status"] != "displayed":
                raise PrototypeError(409, "not_displayed", "请先展示再标记已处理")
            self._transition(msg, "processed", "值班人员标记已处理")
            self._save()
            return dict(msg)

    def download(self, mid: int) -> tuple[bytes, str, str]:
        with self.lock:
            msg = self._get(mid)
            att = (msg.get("content") or {}).get("attachments") or []
            if not att:
                raise PrototypeError(404, "no_attachment", "该消息无附件")
            digest = msg["prototype"]["blob"]
            data = self._read_blob(digest)
            if _sha256(data) != att[0]["checksum_sha256"]:
                raise PrototypeError(409, "checksum_mismatch", "附件 SHA-256 与契约记录不一致")
            return data, att[0]["file_name"], att[0]["mime_type"]

    # -- 出站：上传 + 原路回复 ----------------------------------------------
    def reply_with_file(self, mid: int, *, name: str, mime: str | None, data: bytes,
                        client_request_id: str, text: str = "") -> dict:
        if len(client_request_id or "") < 8:
            raise PrototypeError(400, "invalid_request_id", "client_request_id 至少 8 字符（幂等键）")
        with self.lock:
            known = self.state["by_request"].get(client_request_id)
            if known is not None:
                return {"message": dict(self._get(known)), "duplicate": True}
            inbound = self._get(mid)
            if inbound["direction"] != "inbound":
                raise PrototypeError(400, "not_inbound", "只能回复入站消息")
            if inbound["status"] not in {"displayed", "processed", "replied", "confirmed"}:
                raise PrototypeError(409, "not_ready", "入站消息尚未展示/处理，不能回复")
            platform = inbound["platform"]
            safe, mime, digest = _validate_file(name, mime, data)
            storage_path = self._put_blob(data, digest)

            # ① 走现有 Adapter 的媒体上传编排，取平台侧 media_id / file_key
            transport = MockTransport(platform)
            adapter = _make_adapter(platform, transport)
            kind = "image" if mime.startswith("image/") else "file"
            try:
                uploaded = adapter.upload_media(data, kind, safe)
            except Exception as exc:  # AdapterError / CredentialsMissing 等
                self._transition(inbound, "send_failed", f"媒体上传失败: {exc}")
                self._save()
                raise PrototypeError(502, "upload_failed", f"媒体上传失败: {exc}", True) from exc

            # ② 走现有 Adapter 的载荷组装（平台专有结构由 Adapter 负责）
            media = {"kind": kind, "file_name": safe, **uploaded}
            outbound = {
                "client_request_id": client_request_id,
                "text": text or None,
                "media": media,
                "recipient": inbound["sender"]["platform_user_id"],
                "reply_to": inbound["platform_message_id"],
                "message_id": inbound["platform_message_id"],
                "channel": "robot_chat" if platform == "dingtalk" else "reply",
            }
            try:
                payload = adapter.build_send_payload(outbound)
                send_result = adapter.send(payload)
            except Exception as exc:
                raise PrototypeError(502, "build_payload_failed", f"出站编排失败: {exc}") from exc

            ok = bool(send_result.get("ok"))
            code_key = "errcode" if platform == "dingtalk" else "code"
            platform_code = send_result.get(code_key)
            response_summary = {
                "ok": ok, "platform_code": platform_code, "attempts": send_result.get("attempts"),
                "mock": True,
            }
            calls = transport.summary()

            # ③ 出站消息：契约形状对齐 + 状态回流
            out_id = self.state["next_id"]
            self.state["next_id"] += 1
            att = self._attachment(safe, mime, data, digest, None)
            out = self._unified_envelope(platform, out_id, "outbound", "replying", text,
                                         [att], _now())
            out["sender"] = {"platform_user_id": "proto-console", "display_name": "统一工作台"}
            out.update({
                "id": out_id,
                "platform_event_id": None,
                "platform_message_id": "mock_platform_message_id" if ok else None,
                "reply_to": str(mid),
                "client_request_id": client_request_id,
                "timeline": [{"at": _now(), "from": None, "to": "replying",
                              "note": f"上传文件并原路回复 {platform}（离线 mock）", "mock": True}],
                "prototype": {"blob": digest, "storage_path": storage_path, "mock": True,
                              "platform_calls": calls, "platform_response": response_summary},
            })
            self._transition(out, "replied" if ok else "send_failed",
                             f"平台编排结果 {code_key}={platform_code}（mock）",
                             {"platform_response": response_summary, "mock": True})
            self.state["messages"][str(out_id)] = out
            self.state["by_request"][client_request_id] = out_id

            # ④ 入站消息状态回流（允许从 processed/displayed/replied/confirmed 推进）
            self._transition(inbound, "replying", "开始原路回复",
                             {"mock": True, "platform_calls": calls})
            self._transition(inbound, "replied" if ok else "send_failed",
                             f"回复完成 {code_key}={platform_code}（mock）",
                             {"platform_response": response_summary, "mock": True})
            inbound["prototype"]["platform_calls"].extend(calls)
            self._save()
            return {"message": dict(out), "inbound": dict(inbound), "duplicate": False,
                    "platform_response": response_summary, "platform_calls": calls}

    # -- 状态回流：回执确认 -------------------------------------------------
    def confirm(self, mid: int, receipt: str = "") -> dict:
        with self.lock:
            msg = self._get(mid)
            if msg["status"] != "replied":
                raise PrototypeError(409, "not_replied", "仅 replied 可确认回执")
            self._transition(msg, "confirmed", f"回执确认（原型模拟，非平台回调）{receipt}",
                             {"mock": True})
            self._save()
            return dict(msg)


# --------------------------------------------------------------------------- HTTP 层

def parse_multipart(body: bytes, content_type: str) -> tuple[dict[str, str], dict[str, tuple[str, bytes]]]:
    match = re.search(r'boundary=(?:"([^"]+)"|([^;]+))', content_type or "")
    if not match:
        raise PrototypeError(400, "invalid_multipart", "缺少 multipart boundary")
    boundary = (match.group(1) or match.group(2)).strip()
    delimiter = b"--" + boundary.encode("utf-8")
    fields: dict[str, str] = {}
    files: dict[str, tuple[str, bytes]] = {}
    for part in body.split(delimiter)[1:]:
        if part.startswith(b"--"):
            break
        part = part.lstrip(b"\r\n")
        if b"\r\n\r\n" not in part:
            continue
        head, data = part.split(b"\r\n\r\n", 1)
        if data.endswith(b"\r\n"):
            data = data[:-2]
        headers = head.decode("utf-8", "replace")
        name = re.search(r'name="([^"]*)"', headers)
        if not name:
            continue
        filename = re.search(r'filename="([^"]*)"', headers)
        if filename:
            files[name.group(1)] = (filename.group(1), data)
        else:
            fields[name.group(1)] = data.decode("utf-8", "replace")
    return fields, files


class Handler(BaseHTTPRequestHandler):
    service: FileTransferService = None  # type: ignore[assignment]
    static_dir: Path = HERE

    def log_message(self, fmt: str, *args) -> None:
        print(f"[file-transfer-prototype] {self.address_string()} {fmt % args}", flush=True)

    def _send(self, status: int, data: bytes, ctype: str, headers: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def _json(self, status: int, obj) -> None:
        self._send(status, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _body(self) -> tuple[dict[str, str], dict[str, tuple[str, bytes]]]:
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_FILE_BYTES + 1024 * 1024:
            raise PrototypeError(413, "payload_too_large", "请求体过大")
        raw = self.rfile.read(length) if length else b""
        ctype = self.headers.get("Content-Type") or ""
        if ctype.startswith("multipart/form-data"):
            return parse_multipart(raw, ctype)
        if ctype.startswith("application/json") and raw:
            try:
                return json.loads(raw.decode("utf-8")), {}
            except (ValueError, UnicodeDecodeError) as exc:
                raise PrototypeError(400, "invalid_json", "JSON 解析失败") from exc
        return {}, {}

    @staticmethod
    def _file_arg(files: dict, fields: dict) -> tuple[str, bytes, str | None]:
        if "file" not in files:
            raise PrototypeError(400, "missing_file", "缺少 multipart 字段 file")
        name, data = files["file"]
        return name, data, fields.get("mime_type") or None

    def _route(self) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path).rstrip("/") or "/"
        method = self.command

        if method == "GET" and path in {"/", "/index.html", "/app.js", "/styles.css"}:
            rel = "index.html" if path in {"/", "/index.html"} else path.lstrip("/")
            target = self.static_dir / rel
            if not target.is_file():
                raise PrototypeError(404, "not_found", "静态资源不存在")
            ctype = {"index.html": "text/html; charset=utf-8",
                     "app.js": "text/javascript; charset=utf-8",
                     "styles.css": "text/css; charset=utf-8"}[rel]
            self._send(200, target.read_bytes(), ctype)
            return
        if method == "GET" and path == "/api/health":
            self._json(200, {"ok": True, "mode": "offline-prototype",
                             "platform_calls": "mock", "max_file_bytes": MAX_FILE_BYTES,
                             "messages": len(self.service.list_messages())})
            return
        if method == "GET" and path == "/api/messages":
            self._json(200, {"mode": "offline-prototype", "messages": self.service.list_messages()})
            return

        mm = re.fullmatch(r"/api/messages/(\d+)(?:/(timeline|displayed|process|reply|confirm))?", path)
        if mm:
            mid, action = int(mm.group(1)), mm.group(2)
            if action is None and method == "GET":
                self._json(200, {"message": self.service.get_message(mid)})
                return
            if action == "timeline" and method == "GET":
                self._json(200, {"timeline": self.service.timeline(mid)})
                return
            if action == "displayed" and method == "POST":
                self._json(200, {"message": self.service.mark_displayed(mid)})
                return
            if action == "process" and method == "POST":
                self._json(200, {"message": self.service.mark_processed(mid)})
                return
            if action == "confirm" and method == "POST":
                fields, _ = self._body()
                self._json(200, {"message": self.service.confirm(mid, fields.get("receipt", ""))})
                return
            if action == "reply" and method == "POST":
                fields, files = self._body()
                name, data, mime = self._file_arg(files, fields)
                result = self.service.reply_with_file(
                    mid, name=name, mime=mime, data=data,
                    client_request_id=fields.get("client_request_id", ""),
                    text=fields.get("text", ""),
                )
                self._json(200, result)
                return

        dm = re.fullmatch(r"/api/files/(\d+)/download", path)
        if dm and method == "GET":
            data, name, mime = self.service.download(int(dm.group(1)))
            quoted = name.replace('"', "")
            self._send(200, data, mime, {"Content-Disposition":
                                        f'attachment; filename="{quoted}"; filename*=UTF-8\'\'{quote(name)}'})
            return

        if path == "/api/inbound" and method == "POST":
            fields, files = self._body()
            name, data, mime = self._file_arg(files, fields)
            result = self.service.ingest(
                platform=fields.get("platform", "feishu"), name=name, mime=mime, data=data,
                platform_event_id=fields.get("platform_event_id", ""),
                platform_file_id=fields.get("platform_file_id") or None,
                text=fields.get("text", ""), sender=fields.get("sender", "proto-sender"),
            )
            self._json(200, result)
            return

        raise PrototypeError(404, "not_found", f"未知路由: {method} {path}")

    def do_GET(self) -> None:
        self._handle()

    def do_POST(self) -> None:
        self._handle()

    def _handle(self) -> None:
        try:
            self._route()
        except PrototypeError as exc:
            self._json(exc.status, {"code": exc.code, "message": exc.message,
                                   "retryable": exc.retryable, "mock": True})
        except Exception as exc:  # 原型仍需显式失败，不静默吞错
            self._json(500, {"code": "internal_error", "message": str(exc), "retryable": False})


def quote(value: str) -> str:
    from urllib.parse import quote as _quote
    return _quote(value, safe="")


def main() -> int:
    parser = argparse.ArgumentParser(description="文件传输双向闭环独立原型（离线 mock）")
    parser.add_argument("--port", type=int, default=8010)
    parser.add_argument("--storage", default=str(HERE / ".storage"))
    args = parser.parse_args()
    storage = Path(args.storage).resolve()
    storage.mkdir(parents=True, exist_ok=True)
    Handler.service = FileTransferService(storage)
    Handler.static_dir = HERE
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"文件传输原型已启动: http://127.0.0.1:{args.port}/  (离线 mock，不连真实平台)")
    print(f"存储目录: {storage}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
