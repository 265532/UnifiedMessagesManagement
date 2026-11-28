"""消息持久化：幂等去重、乐观锁、状态历史与 outbox（标准库 sqlite3）。

对齐 contracts/schema.sql 的两组唯一约束：
- uk_inbound_event (platform, platform_event_id)：入站事件去重；
- uk_reply_request (platform, conversation_id, client_request_id)：回复幂等。
本轮用 SQLite 承载可重跑单测；MySQL 8 部署形态由后续 DP 任务承担。
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from .schema import validate_message
from .state_machine import can_transition, TransitionError


class VersionConflict(RuntimeError):
    """乐观锁版本不匹配或状态已被他人推进。"""


class DuplicateReply(RuntimeError):
    """同一 client_request_id 的回复重复提交。"""


class MessageStore:
    def __init__(self, path: str = ":memory:"):
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        self.conn.executescript(
            """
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
        )
        self.conn.commit()

    def _append_history(
        self, message_id: int, from_status: str | None, to_status: str,
        actor: str, reason: str,
    ) -> None:
        self.conn.execute(
            "INSERT INTO message_status_history "
            "(message_id, from_status, to_status, reason, actor, occurred_at) "
            "VALUES (?, ?, ?, ?, ?, strftime('%Y-%m-%dT%H:%M:%fZ','now'))",
            (message_id, from_status, to_status, reason, actor),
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
        except sqlite3.IntegrityError:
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
        except sqlite3.IntegrityError as exc:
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
