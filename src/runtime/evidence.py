"""运行证据记录：JSONL 落盘 + 脱敏指纹。

红线：``sessionWebhook``（含临时访问令牌）、AppSecret、tenant_access_token、
真人昵称/明文 userId 一律不落盘；人员标识只保留 SHA-256 前缀。
"""

from __future__ import annotations

import hashlib
import json
import threading
from datetime import datetime, timezone
from pathlib import Path

SENSITIVE_KEYS = {
    "session_webhook", "sessionWebhook", "url", "app_secret", "appkey", "appSecret",
    "token", "tenant_access_token", "authorization", "sign", "signing_key",
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class EvidenceRecorder:
    def __init__(self, directory: str | Path, filename: str = "live-run.jsonl"):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.path = self.directory / filename
        self._lock = threading.Lock()

    @staticmethod
    def hash(value: str) -> str:
        if not value:
            return ""
        return hashlib.sha256(str(value).encode("utf-8")).hexdigest()[:32]

    def _scrub(self, payload):
        if isinstance(payload, dict):
            cleaned = {}
            for key, value in payload.items():
                if key in SENSITIVE_KEYS:
                    cleaned[key] = "<redacted>"
                elif key in {"sender_id", "sender_staff_id", "open_id", "user_id", "chat_id"}:
                    cleaned[f"{key}_sha256"] = self.hash(value)
                else:
                    cleaned[key] = self._scrub(value)
            return cleaned
        if isinstance(payload, list):
            return [self._scrub(item) for item in payload]
        return payload

    def record(self, kind: str, payload: dict) -> dict:
        entry = {"captured_at": _now_iso(), "kind": kind, "payload": self._scrub(payload)}
        line = json.dumps(entry, ensure_ascii=False)
        with self._lock:
            with self.path.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(line + "\n")
        return entry
