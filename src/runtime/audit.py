"""PROD-10 操作审计日志：追加式 ``audit_log``。

- 只记录五个要素：时间（occurred_at）、操作者（actor，登录用户名）、动作（action）、
  对象 id（object_id）、结果（result）。**不写消息正文、口令/摘要、Cookie、平台用户标识
  或任何其他个人信息**；对象 id 只是内部数字 id 或模型 id。
- 追加式：本模块只有 ``record``（INSERT）与 ``list_entries``（SELECT），不提供修改或
  删除接口；数据库层未加触发器，直接改库仍需 DB 权限（如实登记，不冒充防篡改）。
- 双后端与运行时同库同连接（SQLite 离线/演示、MySQL 正式运行），DDL 幂等可重复执行。
- 查询由 ``GET /api/v1/audit`` 提供，仅 admin 可读；支持动作精确过滤与 occurred_at
  日期闭区间（YYYY-MM-DD，与消息列表同口径）。
"""

from __future__ import annotations

import re
import threading
from datetime import datetime, timezone

ACTION_LOGIN = "auth.login"
ACTION_LOGOUT = "auth.logout"
ACTION_MESSAGE_PROCESS = "message.process"
ACTION_MESSAGE_REPLY = "message.reply"
ACTION_MESSAGE_RETRY = "message.retry"
ACTION_MESSAGE_CONFIRM = "message.confirm"
ACTION_MESSAGE_BATCH = "message.batch"
ACTION_AI_ACTIVE = "ai.active"
ACTION_USER_CREATE = "user.create"
ACTION_USER_UPDATE = "user.update"
ACTION_TEMPLATE_CREATE = "template.create"
ACTION_TEMPLATE_UPDATE = "template.update"
ACTION_TEMPLATE_REORDER = "template.reorder"
ACTION_TODO_UPDATE = "todo.update"
ACTION_ATTACHMENT_DOWNLOAD = "attachment.download"
# PROD-16（ADR-0007）：导出下载、保留配置变更与清理都留痕；清理即使删 0 条也写一条。
ACTION_EXPORT_CSV = "export.csv"
ACTION_RETENTION_UPDATE = "retention.update"
ACTION_RETENTION_CLEANUP = "retention.cleanup"
# PROD-23（ADR-0011）：规则自动化中心 —— 创建 / 更新（含启停）/ 执行都留痕。
ACTION_RULE_CREATE = "rule.create"
ACTION_RULE_UPDATE = "rule.update"
ACTION_RULE_RUN = "rule.run"

ACTIONS = (
    ACTION_LOGIN,
    ACTION_LOGOUT,
    ACTION_MESSAGE_PROCESS,
    ACTION_MESSAGE_REPLY,
    ACTION_MESSAGE_RETRY,
    ACTION_MESSAGE_CONFIRM,
    ACTION_MESSAGE_BATCH,
    ACTION_AI_ACTIVE,
    ACTION_USER_CREATE,
    ACTION_USER_UPDATE,
    ACTION_TEMPLATE_CREATE,
    ACTION_TEMPLATE_UPDATE,
    ACTION_TEMPLATE_REORDER,
    ACTION_TODO_UPDATE,
    ACTION_ATTACHMENT_DOWNLOAD,
    ACTION_EXPORT_CSV,
    ACTION_RETENTION_UPDATE,
    ACTION_RETENTION_CLEANUP,
    ACTION_RULE_CREATE,
    ACTION_RULE_UPDATE,
    ACTION_RULE_RUN,
)

_ACTION_PATTERN = re.compile(r"[a-z][a-z0-9_.]{1,47}")

_SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS audit_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  occurred_at TEXT NOT NULL,
  actor TEXT NOT NULL,
  action TEXT NOT NULL,
  object_id TEXT,
  result TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_audit_action ON audit_log (action);
CREATE INDEX IF NOT EXISTS idx_audit_occurred ON audit_log (occurred_at);
"""

_MYSQL_SCHEMA = """
CREATE TABLE IF NOT EXISTS audit_log (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  occurred_at VARCHAR(40) NOT NULL,
  actor VARCHAR(64) NOT NULL,
  action VARCHAR(48) NOT NULL,
  object_id VARCHAR(64) NULL,
  result VARCHAR(24) NOT NULL,
  PRIMARY KEY (id),
  KEY idx_audit_action (action),
  KEY idx_audit_occurred (occurred_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
"""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class AuditError(ValueError):
    """审计记录参数非法。"""


class AuditLog:
    """追加式审计表访问层：只有 record / list_entries。"""

    def __init__(self, conn, lock=None):
        self.conn = conn
        self.lock = lock if lock is not None else threading.RLock()
        self._init_schema()

    def _init_schema(self) -> None:
        with self.lock:
            self.conn.executescript(_MYSQL_SCHEMA if self.conn.is_mysql else _SQLITE_SCHEMA)
            self.conn.commit()

    @staticmethod
    def _public(row) -> dict:
        return {
            "id": int(row["id"]),
            "occurred_at": row["occurred_at"],
            "actor": row["actor"],
            "action": row["action"],
            "object_id": row["object_id"],
            "result": row["result"],
        }

    def record(self, actor, action, object_id=None, result="ok") -> dict:
        """写入一条审计记录并返回公开字段；只 INSERT，不修改既有记录。"""
        action = str(action or "").strip()
        if not _ACTION_PATTERN.fullmatch(action):
            raise AuditError(f"非法审计动作: {action!r}")
        actor = str(actor if actor is not None else "").strip() or "anonymous"
        result = str(result if result is not None else "").strip() or "ok"
        occurred_at = _now_iso()
        with self.lock:
            cursor = self.conn.execute(
                "INSERT INTO audit_log (occurred_at, actor, action, object_id, result) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    occurred_at,
                    actor[:64],
                    action,
                    None if object_id is None else str(object_id)[:64],
                    result[:24],
                ),
            )
            self.conn.commit()
            row = self.conn.execute(
                "SELECT id, occurred_at, actor, action, object_id, result "
                "FROM audit_log WHERE id = ?",
                (cursor.lastrowid,),
            ).fetchone()
        return self._public(row)

    def list_entries(self, action: str | None = None, date_from: str | None = None,
                     date_to: str | None = None, limit: int = 50, offset: int = 0) -> dict:
        """按动作精确匹配 + occurred_at 日期闭区间查询；按 id 倒序（最新在前）。"""
        limit = max(1, min(int(limit), 200))
        offset = max(0, int(offset))
        clauses: list[str] = []
        params: list = []
        if action:
            clauses.append("action = ?")
            params.append(str(action))
        if date_from:
            clauses.append("SUBSTR(occurred_at, 1, 10) >= ?")
            params.append(str(date_from))
        if date_to:
            clauses.append("SUBSTR(occurred_at, 1, 10) <= ?")
            params.append(str(date_to))
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        with self.lock:
            total = int(self.conn.execute(
                f"SELECT COUNT(*) FROM audit_log{where}", params
            ).fetchone()[0])
            rows = self.conn.execute(
                f"SELECT id, occurred_at, actor, action, object_id, result FROM audit_log"
                f"{where} ORDER BY id DESC LIMIT ? OFFSET ?",
                params + [limit, offset],
            ).fetchall()
        return {"items": [self._public(row) for row in rows], "total": total}


__all__ = [
    "ACTION_AI_ACTIVE", "ACTION_ATTACHMENT_DOWNLOAD", "ACTION_EXPORT_CSV",
    "ACTION_RETENTION_CLEANUP", "ACTION_RETENTION_UPDATE",
    "ACTION_LOGIN", "ACTION_LOGOUT", "ACTION_MESSAGE_CONFIRM",
    "ACTION_MESSAGE_PROCESS", "ACTION_MESSAGE_REPLY", "ACTION_MESSAGE_RETRY",
    "ACTION_TEMPLATE_CREATE", "ACTION_TEMPLATE_REORDER", "ACTION_TEMPLATE_UPDATE",
    "ACTION_USER_CREATE", "ACTION_USER_UPDATE", "ACTIONS", "AuditError", "AuditLog",
]
