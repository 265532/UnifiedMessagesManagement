"""PROD-16 数据保留：天数配置 + 只删超期归档消息的清理器（双后端同构）。

红线（DoD「数据保留天数可配置，清理只删超期归档消息且留审计」）：
- 归档状态集合与前端 ``web/src/archive/filter.js`` 一致：``confirmed`` / ``dead``；
  活跃态（含 send_failed / parse_failed 等需人工干预的状态）**一律不删**；
- 只有 ``occurred_at`` 日期段严格早于 ``now - retention_days`` 的归档消息才算超期；
  时间缺失/格式非法的消息按保守策略保留，不猜测时间；
- 清理显式调用才发生（``POST /api/v1/retention/cleanup``，仅 admin），不做后台定时删除；
  删除消息时同步清理按 message_id 关联的侧表，避免孤儿行；``audit_log`` 永不删除；
- 审计写入由 ``app.py`` 接线（``retention.update`` / ``retention.cleanup``），本模块不发广播、
  不写状态历史、不改状态机；配置存 ``retention_config`` 侧表，进程重启后仍在。
"""

from __future__ import annotations

import json
import os
import re
import threading
from datetime import datetime, timedelta, timezone

DEFAULT_RETENTION_DAYS = 90
MIN_RETENTION_DAYS = 1
MAX_RETENTION_DAYS = 3650
ARCHIVE_STATUSES = ("confirmed", "dead")

# 与 messages 按 message_id 关联的表；只清这些表，审计表与 users / templates 等全局表不动。
LINKED_TABLES = (
    ("message_status_history", "message_id"),
    ("outbox_events", "message_id"),
    ("feedback_events", "message_id"),
    ("reply_contexts", "message_id"),
    ("todo_extensions", "message_id"),
    ("message_ignores", "message_id"),
    ("attachments", "message_id"),
)

_DATE_PATTERN = re.compile(r"\d{4}-\d{2}-\d{2}")

_SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS retention_config (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  retention_days INTEGER NOT NULL,
  updated_at TEXT NOT NULL,
  updated_by TEXT NOT NULL
);
"""

_MYSQL_SCHEMA = """
CREATE TABLE IF NOT EXISTS retention_config (
  id TINYINT UNSIGNED NOT NULL,
  retention_days INT UNSIGNED NOT NULL,
  updated_at VARCHAR(40) NOT NULL,
  updated_by VARCHAR(64) NOT NULL,
  PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
"""


class RetentionError(ValueError):
    """保留天数非法（API 映射为 422）。"""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_days(value) -> int:
    """只接受 1..3650 的整数（或纯整数字符串），拒绝布尔、浮点与科学计数法。"""
    if isinstance(value, bool):
        raise RetentionError("retention_days 必须是整数")
    if isinstance(value, int):
        days = value
    elif isinstance(value, str) and re.fullmatch(r"-?\d+", value.strip()):
        days = int(value.strip())
    else:
        raise RetentionError("retention_days 必须是整数")
    if not MIN_RETENTION_DAYS <= days <= MAX_RETENTION_DAYS:
        raise RetentionError(
            f"retention_days 必须在 {MIN_RETENTION_DAYS}–{MAX_RETENTION_DAYS} 天之间"
        )
    return days


def default_days_from_env(environ=None) -> int:
    """``UM_RETENTION_DAYS`` 为部署侧默认天数；缺失或非法时回退 90（不阻断服务）。"""
    source = os.environ if environ is None else environ
    raw = source.get("UM_RETENTION_DAYS")
    if raw is None or not str(raw).strip():
        return DEFAULT_RETENTION_DAYS
    try:
        return parse_days(raw)
    except RetentionError:
        return DEFAULT_RETENTION_DAYS


def cutoff_date(now=None, days: int = DEFAULT_RETENTION_DAYS) -> str:
    """按 UTC 自然日算截止日期 YYYY-MM-DD；早于该日期的归档消息才属超期。"""
    days = parse_days(days)
    current = now or datetime.now(timezone.utc)
    if isinstance(current, str):
        current = datetime.fromisoformat(current.replace("Z", "+00:00"))
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return (current.astimezone(timezone.utc) - timedelta(days=days)).date().isoformat()


def is_expired_archive(status, occurred_at, cutoff: str) -> bool:
    """只认归档态 + 有合法 occurred_at + 日期段严格早于截止日。"""
    if status not in ARCHIVE_STATUSES or not isinstance(occurred_at, str):
        return False
    date = occurred_at[:10]
    if not _DATE_PATTERN.fullmatch(date):
        return False
    try:
        datetime.strptime(date, "%Y-%m-%d")
    except ValueError:
        return False
    return date < cutoff


def table_names(conn) -> set[str]:
    """列出现存表名；SQLite / MySQL 各自的系统表查询。"""
    if conn.is_mysql:
        rows = conn.execute(
            "SELECT table_name AS name FROM information_schema.tables "
            "WHERE table_schema = DATABASE()"
        ).fetchall()
    else:
        rows = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    return {str(row["name"]) for row in rows}


def existing_linked_tables(conn) -> list[tuple[str, str]]:
    """只返回当前库里真实存在的 (关联表, message_id 列) 对。"""
    names = table_names(conn)
    return [(name, column) for name, column in LINKED_TABLES if name in names]


class RetentionStore:
    """``retention_config`` 访问层 + 超期归档清理器。"""

    def __init__(self, conn, lock=None, default_days=None):
        self.conn = conn
        self.lock = lock if lock is not None else threading.RLock()
        self.default_days = (
            default_days_from_env() if default_days is None else parse_days(default_days)
        )
        with self.lock:
            self.conn.executescript(_MYSQL_SCHEMA if self.conn.is_mysql else _SQLITE_SCHEMA)
            self.conn.commit()

    def config(self) -> dict:
        with self.lock:
            row = self.conn.execute(
                "SELECT retention_days, updated_at, updated_by FROM retention_config WHERE id = 1"
            ).fetchone()
        if row is None:
            return {
                "retention_days": self.default_days,
                "source": "default",
                "archive_statuses": list(ARCHIVE_STATUSES),
                "updated_at": None,
                "updated_by": None,
            }
        return {
            "retention_days": int(row["retention_days"]),
            "source": "config",
            "archive_statuses": list(ARCHIVE_STATUSES),
            "updated_at": row["updated_at"],
            "updated_by": row["updated_by"],
        }

    def set_days(self, days, actor: str) -> dict:
        parsed = parse_days(days)
        with self.lock:
            self.conn.execute("DELETE FROM retention_config WHERE id = 1")
            self.conn.execute(
                "INSERT INTO retention_config (id, retention_days, updated_at, updated_by) "
                "VALUES (1, ?, ?, ?)",
                (parsed, _now_iso(), str(actor)[:64]),
            )
            self.conn.commit()
        return self.config()

    def _expired(self, now=None) -> tuple[str, int, list[int]]:
        days = self.config()["retention_days"]
        cutoff = cutoff_date(now, days)
        with self.lock:
            rows = self.conn.execute(
                "SELECT id, status, payload_json FROM messages ORDER BY id"
            ).fetchall()
        ids = []
        for row in rows:
            try:
                payload = json.loads(row["payload_json"])
            except (TypeError, ValueError):
                payload = {}
            if is_expired_archive(row["status"], payload.get("occurred_at"), cutoff):
                ids.append(int(row["id"]))
        return cutoff, days, ids

    def candidates(self, now=None) -> list[int]:
        """只读列出将被清理的消息 id，供运维面板/接口展示，不产生任何删除。"""
        return self._expired(now)[2]

    def purge(self, now=None) -> dict:
        """删除超期归档消息及其关联行；返回可复核的删除清单。"""
        cutoff, days, ids = self._expired(now)
        with self.lock:
            tables = existing_linked_tables(self.conn)
            for message_id in ids:
                for table, column in tables:
                    self.conn.execute(
                        f"DELETE FROM {table} WHERE {column} = ?", (message_id,)
                    )
                self.conn.execute("DELETE FROM messages WHERE id = ?", (message_id,))
            self.conn.commit()
        return {
            "deleted": len(ids),
            "cutoff": cutoff,
            "retention_days": days,
            "message_ids": ids,
        }

    def clear_all(self) -> int:
        """清空配置（演示库 reset 场景）；不影响消息与审计。"""
        with self.lock:
            row = self.conn.execute("SELECT COUNT(*) AS n FROM retention_config").fetchone()
            count = int(row["n"] or 0)
            self.conn.execute("DELETE FROM retention_config")
            self.conn.commit()
            return count


__all__ = [
    "ARCHIVE_STATUSES", "DEFAULT_RETENTION_DAYS", "LINKED_TABLES",
    "MAX_RETENTION_DAYS", "MIN_RETENTION_DAYS", "RetentionError", "RetentionStore",
    "cutoff_date", "default_days_from_env", "existing_linked_tables",
    "is_expired_archive", "parse_days", "table_names",
]
