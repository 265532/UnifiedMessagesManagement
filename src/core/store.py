"""消息持久化：幂等去重、乐观锁、状态历史与 outbox。

对齐 contracts/schema.sql 的两组唯一约束：
- uk_inbound_event (platform, platform_event_id)：入站事件去重；
- uk_reply_request (message_id, client_request_id)：回复幂等。
连接层由 ``src/core/db.py`` 统一封装：离线单测与演示用 SQLite，实时运行与
docker-compose 部署用 MySQL（同一套 SQL 语义与约束）。
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from .db import Database, IntegrityError
from .schema import validate_message
from .state_machine import can_transition, TransitionError

_SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  platform TEXT NOT NULL,
  platform_event_id TEXT NOT NULL,
  direction TEXT NOT NULL,
  message_type TEXT NOT NULL,
  status TEXT NOT NULL,
  version INTEGER NOT NULL DEFAULT 0,
  payload_json TEXT NOT NULL,
  CONSTRAINT uk_inbound_event UNIQUE (platform, platform_event_id)
);
CREATE TABLE IF NOT EXISTS message_status_history (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  message_id INTEGER NOT NULL,
  from_status TEXT,
  to_status TEXT NOT NULL,
  reason TEXT,
  actor TEXT NOT NULL,
  occurred_at TEXT NOT NULL,
  FOREIGN KEY (message_id) REFERENCES messages (id)
);
CREATE TABLE IF NOT EXISTS outbox_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  message_id INTEGER NOT NULL,
  client_request_id TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending',
  CONSTRAINT uk_reply_request UNIQUE (message_id, client_request_id)
);
"""

# MySQL 运行时表：与 SQLite 运行时表同列同约束；时间列沿用 ISO-8601 UTC 文本，
# 不改写冻结契约 contracts/schema.sql。
_MYSQL_SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  platform VARCHAR(32) NOT NULL,
  platform_event_id VARCHAR(191) NOT NULL,
  direction VARCHAR(16) NOT NULL,
  message_type VARCHAR(16) NOT NULL,
  status VARCHAR(24) NOT NULL,
  version INT UNSIGNED NOT NULL DEFAULT 0,
  payload_json LONGTEXT NOT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_inbound_event (platform, platform_event_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS message_status_history (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  message_id BIGINT UNSIGNED NOT NULL,
  from_status VARCHAR(24) NULL,
  to_status VARCHAR(24) NOT NULL,
  reason TEXT NULL,
  actor VARCHAR(64) NOT NULL,
  occurred_at VARCHAR(40) NOT NULL,
  PRIMARY KEY (id),
  KEY idx_history_message (message_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS outbox_events (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  message_id BIGINT UNSIGNED NOT NULL,
  client_request_id VARCHAR(191) NOT NULL,
  payload_json LONGTEXT NOT NULL,
  status VARCHAR(16) NOT NULL DEFAULT 'pending',
  PRIMARY KEY (id),
  UNIQUE KEY uk_reply_request (message_id, client_request_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
"""


def _utc_now_ms() -> str:
    """UTC ISO-8601 毫秒时间戳（与 SQLite strftime('%Y-%m-%dT%H:%M:%fZ') 同格式）。"""
    now = datetime.now(timezone.utc)
    return now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{now.microsecond // 1000:03d}Z"


class VersionConflict(RuntimeError):
    """乐观锁版本不匹配或状态已被他人推进。"""


class DuplicateReply(RuntimeError):
    """同一 client_request_id 的回复重复提交。"""


class MessageStore:
    def __init__(self, path: str = ":memory:", database_url: str | None = None):
        self.conn = Database(path=path, database_url=database_url)
        self._init_schema()

    def _init_schema(self) -> None:
        self.conn.executescript(_MYSQL_SCHEMA if self.conn.is_mysql else _SQLITE_SCHEMA)
        self.conn.commit()

    def _append_history(
        self, message_id: int, from_status: str | None, to_status: str,
        actor: str, reason: str,
    ) -> None:
        self.conn.execute(
            "INSERT INTO message_status_history "
            "(message_id, from_status, to_status, reason, actor, occurred_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (message_id, from_status, to_status, reason, actor, _utc_now_ms()),
        )
        self.conn.commit()

    def insert_inbound(self, unified: dict) -> dict:
        """入库一条入站统一消息；重复事件返回 inserted=False，不产生第二条消息。"""
        message = validate_message(unified)
        event_id = message.get("platform_event_id")
        if not event_id:
            raise ValueError("入站消息缺少 platform_event_id，无法幂等去重")
        try:
            cursor = self.conn.execute(
                "INSERT INTO messages "
                "(platform, platform_event_id, direction, message_type, status, version, payload_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    message["platform"], event_id, message["direction"],
                    message["message_type"], message["status"], message["version"],
                    json.dumps(message, ensure_ascii=False),
                ),
            )
            self.conn.commit()
        except IntegrityError:
            row = self.conn.execute(
                "SELECT id FROM messages WHERE platform = ? AND platform_event_id = ?",
                (message["platform"], event_id),
            ).fetchone()
            return {"inserted": False, "duplicate": True, "message_id": row["id"]}
        message_id = cursor.lastrowid
        self._append_history(message_id, None, message["status"], "ingest", "平台事件到达")
        return {"inserted": True, "duplicate": False, "message_id": message_id}

    def add_outbox_event(self, message_id: int, client_request_id: str, payload: dict) -> int:
        try:
            cursor = self.conn.execute(
                "INSERT INTO outbox_events (message_id, client_request_id, payload_json) "
                "VALUES (?, ?, ?)",
                (message_id, client_request_id, json.dumps(payload, ensure_ascii=False)),
            )
            self.conn.commit()
            return cursor.lastrowid
        except IntegrityError as exc:
            raise DuplicateReply(f"回复请求重复: {client_request_id}") from exc

    def update_status(
        self, message_id: int, from_status: str, to_status: str,
        expected_version: int, actor: str, reason: str,
    ) -> dict:
        """按状态机与乐观锁推进状态，并追加一条状态历史。"""
        if not can_transition(from_status, to_status):
            raise TransitionError(f"非法状态流转: {from_status} -> {to_status}")
        cursor = self.conn.execute(
            "UPDATE messages SET status = ?, version = version + 1 "
            "WHERE id = ? AND status = ? AND version = ?",
            (to_status, message_id, from_status, expected_version),
        )
        if cursor.rowcount != 1:
            raise VersionConflict(
                f"消息 {message_id} 版本或状态已变化（期望 {from_status}/v{expected_version}）"
            )
        row = self.conn.execute(
            "SELECT payload_json FROM messages WHERE id = ?", (message_id,)
        ).fetchone()
        payload = json.loads(row["payload_json"])
        payload["status"] = to_status
        payload["version"] = expected_version + 1
        payload["message_id"] = message_id
        self.conn.execute(
            "UPDATE messages SET payload_json = ? WHERE id = ?",
            (json.dumps(payload, ensure_ascii=False), message_id),
        )
        self._append_history(message_id, from_status, to_status, actor, reason)
        return self.get_message(message_id)

    def get_message(self, message_id: int) -> dict:
        row = self.conn.execute(
            "SELECT * FROM messages WHERE id = ?", (message_id,)
        ).fetchone()
        if row is None:
            raise KeyError(f"消息不存在: {message_id}")
        payload: dict[str, Any] = json.loads(row["payload_json"])
        payload["message_id"] = row["id"]
        payload["status"] = row["status"]
        payload["version"] = row["version"]
        return payload

    def count_messages(self) -> int:
        return self.conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]

    def history(self, message_id: int) -> list[dict]:
        rows = self.conn.execute(
            "SELECT id, from_status, to_status, reason, actor, occurred_at "
            "FROM message_status_history WHERE message_id = ? ORDER BY id",
            (message_id,),
        ).fetchall()
        return [dict(row) for row in rows]

    def cursor(self) -> int:
        """全局事件游标，供断线补拉使用。"""
        return self.conn.execute(
            "SELECT COALESCE(MAX(id), 0) FROM message_status_history"
        ).fetchone()[0]

    def close(self) -> None:
        self.conn.close()
