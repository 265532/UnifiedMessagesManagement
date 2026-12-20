"""PROD-13 待办增强：``todo_extensions`` 侧表（截止时间 / 负责人 / 内部备注）+ 超期判定。

- 待办本身是消息的聚合视图（``src/core/feedback.py``），本模块只加侧表字段：不改
  ``UnifiedMessage`` 契约、不改状态机、不碰 ``messages`` 表，``status`` / ``version`` 一律不变。
- ``note`` 是**内部备注**：只存侧表、只回待办视图，绝不进 outbox 载荷或平台发送路径。
- 超期 = ``due_at`` 已过且待办仍 ``pending``；已处理待办不再超期。判定用服务端时钟，
  前端不自造截止时间。``due_at`` 统一归一化为 UTC ISO-8601，因此可直接做字符串比较。
- 边界：本模块不发送消息、不广播、不写审计；副作用由 app.py 接线。
"""

from __future__ import annotations

import threading
from datetime import datetime, timezone

TODO_PATCH_FIELDS = ("due_at", "assignee", "note")
MAX_ASSIGNEE_LEN = 64
MAX_NOTE_LEN = 500
TODO_DUE_SUGGESTION_KIND = "todo_due"
EMPTY_EXTENSION = {"due_at": None, "assignee": None, "note": None}

_SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS todo_extensions (
  message_id INTEGER PRIMARY KEY,
  due_at TEXT,
  assignee TEXT,
  note TEXT,
  updated_at TEXT NOT NULL,
  updated_by TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_todo_due ON todo_extensions (due_at);
"""

_MYSQL_SCHEMA = """
CREATE TABLE IF NOT EXISTS todo_extensions (
  message_id BIGINT UNSIGNED NOT NULL,
  due_at VARCHAR(40) NULL,
  assignee VARCHAR(64) NULL,
  note TEXT NULL,
  updated_at VARCHAR(40) NOT NULL,
  updated_by VARCHAR(64) NOT NULL,
  PRIMARY KEY (message_id),
  KEY idx_todo_due (due_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
"""


class TodoExtError(ValueError):
    """待办字段校验失败（API 映射为 422）。"""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_due_at(value) -> str | None:
    """校验并归一化截止时间：null 表示清除；必须带时区，统一转 UTC。"""
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise TodoExtError("due_at 必须是带时区的 ISO-8601 字符串或 null")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise TodoExtError("due_at 不是合法 ISO-8601 时间") from exc
    if parsed.tzinfo is None:
        raise TodoExtError("due_at 必须带时区偏移")
    return parsed.astimezone(timezone.utc).isoformat()


def clean_patch(body) -> dict:
    """只接受三个待办字段；未知字段、空补丁、类型/长度越界一律拒绝。"""
    if not isinstance(body, dict):
        raise TodoExtError("请求体必须是 JSON 对象")
    unknown = sorted(set(body) - set(TODO_PATCH_FIELDS))
    if unknown:
        raise TodoExtError(f"契约不允许的待办字段: {', '.join(unknown)}")
    if not body:
        raise TodoExtError(f"至少提供一个待办字段: {', '.join(TODO_PATCH_FIELDS)}")
    patch: dict = {}
    if "due_at" in body:
        patch["due_at"] = parse_due_at(body["due_at"])
    if "assignee" in body:
        value = body["assignee"]
        if value is not None and not isinstance(value, str):
            raise TodoExtError("assignee 必须是字符串或 null")
        text = (value or "").strip()
        if len(text) > MAX_ASSIGNEE_LEN:
            raise TodoExtError(f"assignee 最长 {MAX_ASSIGNEE_LEN} 字符")
        patch["assignee"] = text or None
    if "note" in body:
        value = body["note"]
        if value is not None and not isinstance(value, str):
            raise TodoExtError("note 必须是字符串或 null")
        text = (value or "").strip()
        if len(text) > MAX_NOTE_LEN:
            raise TodoExtError(f"note 最长 {MAX_NOTE_LEN} 字符")
        patch["note"] = text or None
    return patch


def is_overdue(due_at, status: str, now=None) -> bool:
    """只有仍未处理且已过截止时间的待办算超期。"""
    if not due_at or status != "pending":
        return False
    current = now if isinstance(now, str) else _now_iso()
    return str(due_at) <= current


class TodoExtStore:
    """``todo_extensions`` 访问层：只存待办附加字段，不碰 messages 表。"""

    def __init__(self, conn, lock=None):
        self.conn = conn
        self.lock = lock if lock is not None else threading.RLock()
        with self.lock:
            self.conn.executescript(_MYSQL_SCHEMA if self.conn.is_mysql else _SQLITE_SCHEMA)
            self.conn.commit()

    def get(self, message_id: int) -> dict:
        with self.lock:
            row = self.conn.execute(
                "SELECT due_at, assignee, note FROM todo_extensions WHERE message_id = ?",
                (int(message_id),),
            ).fetchone()
            if row is None:
                return dict(EMPTY_EXTENSION)
            return {key: row[key] for key in TODO_PATCH_FIELDS}

    def for_ids(self, message_ids) -> dict[int, dict]:
        ids = [int(value) for value in message_ids]
        if not ids:
            return {}
        placeholders = ",".join("?" for _ in ids)
        with self.lock:
            rows = self.conn.execute(
                "SELECT message_id, due_at, assignee, note FROM todo_extensions "
                f"WHERE message_id IN ({placeholders})",
                ids,
            ).fetchall()
            return {
                int(row["message_id"]): {key: row[key] for key in TODO_PATCH_FIELDS}
                for row in rows
            }

    def apply(self, message_id: int, patch: dict, actor: str) -> dict:
        """按字段增量 upsert；未提交的字段保持原值，返回合并后的完整字段。"""
        with self.lock:
            merged = {**self.get(message_id), **patch}
            self.conn.execute(
                "DELETE FROM todo_extensions WHERE message_id = ?", (int(message_id),)
            )
            self.conn.execute(
                "INSERT INTO todo_extensions "
                "(message_id, due_at, assignee, note, updated_at, updated_by) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (int(message_id), merged["due_at"], merged["assignee"], merged["note"],
                 _now_iso(), str(actor)),
            )
            self.conn.commit()
            return merged

    def overdue_ids(self, now=None) -> set[int]:
        """已过截止时间的待办 id（不区分状态，由调用方与 pending 取交集）。"""
        current = now if isinstance(now, str) else _now_iso()
        with self.lock:
            rows = self.conn.execute(
                "SELECT message_id FROM todo_extensions WHERE due_at IS NOT NULL AND due_at <= ?",
                (current,),
            ).fetchall()
            return {int(row["message_id"]) for row in rows}

    def decorate(self, items: list[dict], now=None) -> list[dict]:
        """给待办行补 due_at / assignee / note / overdue；不改原有字段。"""
        extensions = self.for_ids([item["message_id"] for item in items])
        current = now if isinstance(now, str) else _now_iso()
        decorated = []
        for item in items:
            extra = extensions.get(int(item["message_id"]), EMPTY_EXTENSION)
            decorated.append({
                **item,
                **{key: extra[key] for key in TODO_PATCH_FIELDS},
                "overdue": is_overdue(extra["due_at"], item["status"], now=current),
            })
        return decorated

    def clear_all(self) -> int:
        """清空全部待办附加字段（演示库 reset 用：id 会复用，旧字段不能挂到新消息上）。"""
        with self.lock:
            count = len(self.conn.execute("SELECT message_id FROM todo_extensions").fetchall())
            self.conn.execute("DELETE FROM todo_extensions")
            self.conn.commit()
            return count