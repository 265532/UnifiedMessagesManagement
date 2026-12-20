"""PROD-15 入站附件下载并入主产品：类型/大小白名单、SHA-256 内容寻址与下载复核哈希。

- 入站消息的 ``content.attachments[]``（冻结契约：file_name / mime_type / size_bytes /
  platform_file_id / checksum_sha256）声明待落地的附件；本模块按声明向平台下载
  （``file_key`` 飞书 / ``downloadCode``（兼容 ``media_id``）钉钉），校验白名单与大小，
  计算 SHA-256，落内容寻址 blob（``<blob_dir>/<sha256>``），并回读复核哈希。
- 元数据存 ``attachments`` 侧表（message_id + attachment_index 主键，双后端 DDL 幂等）；
  **不改 messages 表、不改 status/version、不写 outbox、不发送**。
- 复用 ``prototype/file_transfer`` 的校验与内容寻址思路，但为运行时独立实现（隔离原型
  不反向依赖）。下载通道通过注入的 downloader / Adapter.download_media / MockTransport 完成，
  离线验证不连接真实平台；未配置 downloader 时明确失败关闭，不伪造成功。
- 边界：MIME 只按声明与扩展名做白名单（不做魔数嗅探）；超限文件在下载到内存后按大小
  拒绝（不落盘）；已落地记录以 ``(message_id, attachment_index)`` 幂等，同一消息的附件
  声明变化后重新下载会覆盖旧记录。
"""

from __future__ import annotations

import hashlib
import mimetypes
import os
import re
import threading
from datetime import datetime, timezone
from pathlib import Path

MAX_ATTACHMENT_BYTES = 8 * 1024 * 1024

# 与 prototype/file_transfer 同口径的白名单（文本/文档/表格/演示/图片/压缩包/音视频）。
ALLOWED_EXTENSIONS = frozenset({
    "txt", "md", "csv", "json", "log", "pdf",
    "png", "jpg", "jpeg", "gif", "webp", "bmp",
    "doc", "docx", "xls", "xlsx", "ppt", "pptx",
    "zip", "mp4", "opus", "mp3",
})
ALLOWED_MIME_TYPES = frozenset({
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
})

_SHA256_PATTERN = re.compile(r"[0-9a-f]{64}")

_SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS attachments (
  message_id INTEGER NOT NULL,
  attachment_index INTEGER NOT NULL,
  file_name TEXT NOT NULL,
  mime_type TEXT NOT NULL,
  size_bytes INTEGER NOT NULL,
  platform_file_id TEXT,
  sha256 TEXT NOT NULL,
  storage_key TEXT NOT NULL,
  downloaded_at TEXT NOT NULL,
  PRIMARY KEY (message_id, attachment_index)
);
"""

_MYSQL_SCHEMA = """
CREATE TABLE IF NOT EXISTS attachments (
  message_id BIGINT UNSIGNED NOT NULL,
  attachment_index INT NOT NULL,
  file_name VARCHAR(255) NOT NULL,
  mime_type VARCHAR(128) NOT NULL,
  size_bytes BIGINT UNSIGNED NOT NULL,
  platform_file_id VARCHAR(255) NULL,
  sha256 CHAR(64) NOT NULL,
  storage_key CHAR(64) NOT NULL,
  downloaded_at VARCHAR(40) NOT NULL,
  PRIMARY KEY (message_id, attachment_index)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
"""


class AttachmentError(Exception):
    """附件校验/下载失败（带 HTTP 语义，app.py 直接映射）。"""

    def __init__(self, status: int, code: str, message: str, retryable: bool = False):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.retryable = retryable


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def default_blob_dir() -> Path:
    """默认 blob 目录：``UM_ATTACHMENT_DIR`` 或仓库 ``.runtime/attachments``。"""
    configured = (os.environ.get("UM_ATTACHMENT_DIR") or "").strip()
    if configured:
        return Path(configured)
    return Path(__file__).resolve().parents[2] / ".runtime" / "attachments"


def safe_file_name(raw) -> str:
    """文件名净化：去路径、去控制字符，拒绝空名/`.`/`..`/超长与路径分隔符。"""
    if not isinstance(raw, str) or not raw.strip():
        raise AttachmentError(422, "invalid_file_name", "附件文件名不能为空")
    cleaned = raw.replace("\\", "/").split("/")[-1].strip()
    cleaned = "".join(ch for ch in cleaned if ord(ch) >= 32 and ch != "\x7f")
    if not cleaned or cleaned in {".", ".."} or len(cleaned) > 200:
        raise AttachmentError(422, "invalid_file_name", "附件文件名非法")
    return cleaned


def _clean_mime(declared, file_name: str) -> str:
    mime = str(declared or "").split(";", 1)[0].strip().lower()
    if not mime:
        mime = (mimetypes.guess_type(file_name)[0] or "application/octet-stream").lower()
    if mime not in ALLOWED_MIME_TYPES:
        raise AttachmentError(422, "unsupported_mime", f"不支持的附件类型: {mime}")
    return mime


def _clean_declaration(declared) -> dict:
    if not isinstance(declared, dict):
        raise AttachmentError(422, "invalid_attachment", "附件声明必须是对象")
    file_name = safe_file_name(declared.get("file_name"))
    ext = file_name.rsplit(".", 1)[-1].lower() if "." in file_name else ""
    if ext not in ALLOWED_EXTENSIONS:
        raise AttachmentError(422, "unsupported_file_type", f"不支持的附件扩展名: {ext or '(无)'}")
    mime = _clean_mime(declared.get("mime_type"), file_name)
    size = declared.get("size_bytes")
    if isinstance(size, bool) or not isinstance(size, int) or size < 0:
        raise AttachmentError(422, "invalid_size", "附件 size_bytes 必须是非负整数")
    if size > MAX_ATTACHMENT_BYTES:
        raise AttachmentError(422, "file_too_large", f"附件超过 {MAX_ATTACHMENT_BYTES} 字节上限")
    checksum = declared.get("checksum_sha256")
    if checksum is not None:
        if not isinstance(checksum, str) or not _SHA256_PATTERN.fullmatch(checksum.lower()):
            raise AttachmentError(422, "invalid_checksum", "checksum_sha256 必须是 64 位十六进制")
        checksum = checksum.lower()
    platform_file_id = declared.get("platform_file_id")
    if platform_file_id is not None and not isinstance(platform_file_id, str):
        raise AttachmentError(422, "invalid_platform_file_id", "platform_file_id 必须是字符串或 null")
    return {
        "file_name": file_name,
        "mime_type": mime,
        "size_bytes": size,
        "checksum_sha256": checksum,
        "platform_file_id": platform_file_id or None,
    }


def declared_attachments(message: dict) -> list:
    content = message.get("content") if isinstance(message, dict) else None
    attachments = content.get("attachments") if isinstance(content, dict) else None
    return attachments if isinstance(attachments, list) else []


def download_url(message_id: int, attachment_index: int) -> str:
    return f"/api/v1/messages/{int(message_id)}/attachments/{int(attachment_index)}/download"


class AttachmentStore:
    """``attachments`` 元数据表 + 内容寻址 blob 目录。"""

    def __init__(self, conn, blob_dir=None, lock=None):
        self.conn = conn
        self.lock = lock if lock is not None else threading.RLock()
        self.blob_dir = Path(blob_dir) if blob_dir is not None else default_blob_dir()
        self.blob_dir.mkdir(parents=True, exist_ok=True)
        with self.lock:
            self.conn.executescript(_MYSQL_SCHEMA if self.conn.is_mysql else _SQLITE_SCHEMA)
            self.conn.commit()

    # --- blob 内容寻址 -----------------------------------------------------
    def blob_path(self, digest: str) -> Path:
        if not isinstance(digest, str) or not _SHA256_PATTERN.fullmatch(digest):
            raise AttachmentError(400, "invalid_blob_id", "blob 标识非法")
        return self.blob_dir / digest

    def write_blob(self, data: bytes) -> str:
        """按内容 SHA-256 写 blob；已存在则回读复核（不一致即失败关闭）。"""
        digest = sha256_hex(data)
        path = self.blob_path(digest)
        with self.lock:
            if path.is_file():
                existing = path.read_bytes()
                if sha256_hex(existing) != digest:
                    raise AttachmentError(500, "blob_corrupt", "既有 blob 哈希不一致")
                return digest
            tmp = path.with_suffix(".tmp")
            tmp.write_bytes(data)
            os.replace(tmp, path)
        return digest

    def read_blob(self, digest: str) -> bytes:
        """读 blob 并复核 SHA-256；缺失或篡改都失败关闭。"""
        path = self.blob_path(digest)
        if not path.is_file():
            raise AttachmentError(404, "blob_missing", "附件实体缺失，请重新下载")
        data = path.read_bytes()
        if sha256_hex(data) != digest:
            raise AttachmentError(500, "blob_corrupt", "附件实体哈希复核失败")
        return data

    # --- 元数据 ------------------------------------------------------------
    @staticmethod
    def _public(row, message_id: int) -> dict:
        return {
            "index": int(row["attachment_index"]),
            "file_name": row["file_name"],
            "mime_type": row["mime_type"],
            "size_bytes": int(row["size_bytes"]),
            "sha256": row["sha256"],
            "downloaded": True,
            "downloaded_at": row["downloaded_at"],
            "download_url": download_url(message_id, row["attachment_index"]),
        }

    def get(self, message_id: int, attachment_index: int) -> dict | None:
        with self.lock:
            row = self.conn.execute(
                "SELECT attachment_index, file_name, mime_type, size_bytes, platform_file_id, "
                "sha256, storage_key, downloaded_at FROM attachments "
                "WHERE message_id = ? AND attachment_index = ?",
                (int(message_id), int(attachment_index)),
            ).fetchone()
        return self._public(row, message_id) if row is not None else None

    def list_for_message(self, message_id: int) -> list[dict]:
        with self.lock:
            rows = self.conn.execute(
                "SELECT attachment_index, file_name, mime_type, size_bytes, platform_file_id, "
                "sha256, storage_key, downloaded_at FROM attachments "
                "WHERE message_id = ? ORDER BY attachment_index",
                (int(message_id),),
            ).fetchall()
        return [self._public(row, message_id) for row in rows]

    def save(self, message_id: int, attachment_index: int, *, file_name: str, mime_type: str,
             size_bytes: int, platform_file_id: str | None, sha256: str) -> dict:
        with self.lock:
            self.conn.execute(
                "REPLACE INTO attachments (message_id, attachment_index, file_name, mime_type, "
                "size_bytes, platform_file_id, sha256, storage_key, downloaded_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (int(message_id), int(attachment_index), file_name, mime_type, int(size_bytes),
                 platform_file_id, sha256, sha256, _now_iso()),
            )
            self.conn.commit()
        return self.get(message_id, attachment_index)

    def clear_all(self) -> int:
        """清空全部附件元数据与 blob（演示库 reset 用：消息 id 会复用）。"""
        with self.lock:
            count = len(self.conn.execute("SELECT message_id FROM attachments").fetchall())
            self.conn.execute("DELETE FROM attachments")
            self.conn.commit()
        if self.blob_dir.is_dir():
            for path in self.blob_dir.iterdir():
                if path.is_file():
                    try:
                        path.unlink()
                    except OSError:
                        pass
        return count


def list_message_attachments(store: AttachmentStore, message: dict) -> list[dict]:
    """返回该消息的附件清单：已落地的用库内元数据，未落地的用消息声明（downloaded=false）。"""
    message_id = int(message["message_id"])
    stored = {item["index"]: item for item in store.list_for_message(message_id)}
    items: list[dict] = []
    for index, declared in enumerate(declared_attachments(message)):
        if index in stored:
            items.append(stored[index])
            continue
        base = declared if isinstance(declared, dict) else {}
        size = base.get("size_bytes")
        checksum = base.get("checksum_sha256")
        items.append({
            "index": index,
            "file_name": str(base.get("file_name") or ""),
            "mime_type": str(base.get("mime_type") or ""),
            "size_bytes": int(size) if isinstance(size, int) and not isinstance(size, bool) else 0,
            "sha256": checksum.lower() if isinstance(checksum, str) else None,
            "downloaded": False,
            "downloaded_at": None,
            "download_url": download_url(message_id, index),
        })
    return items


def download_attachment(store: AttachmentStore, message: dict, attachment_index: int,
                        downloader, *, now=None) -> dict:
    """下载并落地一条入站附件（幂等）：校验声明 → 取平台文件 → 白名单/大小 → SHA-256
    复核 → 内容寻址写 blob → 回读复核 → 元数据落库。返回 ``{"item", "content", "cached"}``。"""
    message_id = int(message["message_id"])
    attachments = declared_attachments(message)
    if isinstance(attachment_index, bool) or not isinstance(attachment_index, int) \
            or attachment_index < 0 or attachment_index >= len(attachments):
        raise AttachmentError(404, "attachment_not_found", "附件不存在")
    declared = _clean_declaration(attachments[attachment_index])

    existing = store.get(message_id, attachment_index)
    if existing is not None:
        path = store.blob_path(existing["sha256"])
        if path.is_file():
            content = store.read_blob(existing["sha256"])
            return {"item": existing, "content": content, "cached": True}

    file_id = declared["platform_file_id"]
    if not file_id:
        raise AttachmentError(409, "attachment_not_linked", "附件缺少 platform_file_id，无法向平台下载")
    if downloader is None:
        raise AttachmentError(502, "download_unavailable", "未配置附件下载通道（不伪造成功）")
    try:
        data = downloader(message.get("platform"), file_id, message)
    except AttachmentError:
        raise
    except Exception as exc:  # noqa: BLE001 - 平台下载异常统一 502 失败关闭
        raise AttachmentError(502, "download_failed", f"平台附件下载失败: {exc}") from exc
    if not isinstance(data, (bytes, bytearray)):
        raise AttachmentError(502, "download_failed", "平台未返回附件字节")
    data = bytes(data)
    if not data:
        raise AttachmentError(422, "empty_file", "平台返回空文件，拒绝落地")
    if len(data) > MAX_ATTACHMENT_BYTES:
        raise AttachmentError(422, "file_too_large", f"附件超过 {MAX_ATTACHMENT_BYTES} 字节上限")
    digest = sha256_hex(data)
    if declared["checksum_sha256"] and digest != declared["checksum_sha256"]:
        raise AttachmentError(422, "checksum_mismatch", "下载内容 SHA-256 与声明校验和不一致")
    store.write_blob(data)
    if sha256_hex(store.read_blob(digest)) != digest:  # 回读复核（read_blob 已校验，双保险显式登记）
        raise AttachmentError(500, "checksum_mismatch", "附件落盘后哈希复核失败")
    saved = store.save(
        message_id, attachment_index,
        file_name=declared["file_name"], mime_type=declared["mime_type"],
        size_bytes=len(data), platform_file_id=file_id, sha256=digest,
    )
    return {"item": saved, "content": data, "cached": False}


__all__ = [
    "ALLOWED_EXTENSIONS", "ALLOWED_MIME_TYPES", "AttachmentError", "AttachmentStore",
    "MAX_ATTACHMENT_BYTES", "declared_attachments", "default_blob_dir", "download_attachment",
    "download_url", "list_message_attachments", "safe_file_name", "sha256_hex",
]
