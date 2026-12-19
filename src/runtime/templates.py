"""PROD-12 自定义回复模板库：``reply_templates`` 表、CRUD 与占位符渲染。

- 与运行时同库同连接（SQLite 离线/演示、MySQL 正式运行），DDL 幂等；首次建表时种入原有
  3 条前端硬编码模板（已收到 / 处理中 / 已完成），此后以库内数据为准。
- 字段：title（下拉短标签）、body（模板正文）、position（排序，越小越靠前）、active（停用
  即软删，不提供硬删）、created_at / updated_at。
- 占位符：``{sender}`` → 消息发送人显示名，``{message_id}`` → 内部消息 id
  （兼容提案里的 ``{messageId}`` 别名）；未知占位符原样保留。
- 管理写操作（新增/编辑/停用/排序）仅 admin；读取（回复框下拉）任意已登录用户可读。
- 边界：模板管理界面归 PROD-11 设置中心；本模块不发送消息、不触碰状态机。
"""

from __future__ import annotations

import re
import threading
from datetime import datetime, timezone

MAX_TITLE_LENGTH = 24
MAX_BODY_LENGTH = 500

# 原有前端硬编码的 3 条模板（P0–P2 的文案）；种入后由库内数据接管。
DEFAULT_TEMPLATES = (
    ("已收到", "已收到，{sender}，正在核实处理中，稍后回复您。"),
    ("处理中", "已定位问题（#{message_id}），正在处理，预计 10 分钟内反馈。"),
    ("已完成", "已处理完成，请确认，谢谢。"),
)

PLACEHOLDERS = ("{sender}", "{message_id}", "{messageId}")

_SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS reply_templates (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL,
  body TEXT NOT NULL,
  position INTEGER NOT NULL DEFAULT 0,
  active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_reply_templates_position ON reply_templates (position, id);
"""

_MYSQL_SCHEMA = """
CREATE TABLE IF NOT EXISTS reply_templates (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  title VARCHAR(64) NOT NULL,
  body VARCHAR(1000) NOT NULL,
  position INT NOT NULL DEFAULT 0,
  active TINYINT(1) NOT NULL DEFAULT 1,
  created_at VARCHAR(40) NOT NULL,
  updated_at VARCHAR(40) NOT NULL,
  PRIMARY KEY (id),
  KEY idx_reply_templates_position (position, id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
"""

_PUBLIC_COLUMNS = "id, title, body, position, active, created_at, updated_at"


class TemplateError(ValueError):
    """模板参数校验失败（API 映射为 422）。"""


class TemplateNotFound(KeyError):
    """模板不存在（API 映射为 404）。"""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def render_template(body, sender="", message_id=None) -> str:
    """把模板正文里的占位符替换为当前消息字段；未知占位符保持原样。"""
    sender_text = "" if sender is None else str(sender)
    id_text = "" if message_id is None else str(message_id)
    # 单次扫描替换：替换进来的发送人名里若含 {message_id} 字样，不会被二次展开。
    return re.sub(
        r"\{(sender|message_id|messageId)\}",
        lambda match: sender_text if match.group(1) == "sender" else id_text,
        str(body or ""),
    )


class TemplateStore:
    """reply_templates 表访问层：列表 / 新增 / 编辑（含停用、排序）/ 批量排序。"""

    def __init__(self, conn, lock=None, seed: bool = True):
        self.conn = conn
        self.lock = lock if lock is not None else threading.RLock()
        self._init_schema()
        if seed:
            self._seed_defaults()

    # --- schema -----------------------------------------------------------
    def _init_schema(self) -> None:
        with self.lock:
            self.conn.executescript(_MYSQL_SCHEMA if self.conn.is_mysql else _SQLITE_SCHEMA)
            self.conn.commit()

    def _seed_defaults(self) -> None:
        with self.lock:
            count = int(self.conn.execute("SELECT COUNT(*) FROM reply_templates").fetchone()[0])
            if count:
                return
            now = _now_iso()
            for index, (title, body) in enumerate(DEFAULT_TEMPLATES):
                self.conn.execute(
                    "INSERT INTO reply_templates (title, body, position, active, created_at, updated_at) "
                    "VALUES (?, ?, ?, 1, ?, ?)",
                    (title, body, index, now, now),
                )
            self.conn.commit()

    # --- 工具 -------------------------------------------------------------
    @staticmethod
    def _public(row) -> dict:
        return {
            "id": int(row["id"]),
            "title": row["title"],
            "body": row["body"],
            "position": int(row["position"]),
            "active": bool(row["active"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    @staticmethod
    def _clean_title(title) -> str:
        value = str(title if title is not None else "").strip()
        if not value or len(value) > MAX_TITLE_LENGTH:
            raise TemplateError(f"模板标题长度需为 1~{MAX_TITLE_LENGTH} 个字符")
        return value

    @staticmethod
    def _clean_body(body) -> str:
        value = str(body if body is not None else "").strip()
        if not value or len(value) > MAX_BODY_LENGTH:
            raise TemplateError(f"模板正文长度需为 1~{MAX_BODY_LENGTH} 个字符")
        return value

    @staticmethod
    def _clean_position(position) -> int:
        if isinstance(position, bool) or not isinstance(position, int) or position < 0:
            raise TemplateError("position 必须是非负整数")
        return position

    def _row(self, template_id):
        return self.conn.execute(
            f"SELECT {_PUBLIC_COLUMNS} FROM reply_templates WHERE id = ?", (int(template_id),)
        ).fetchone()

    # --- 查询 -------------------------------------------------------------
    def list_templates(self) -> list[dict]:
        with self.lock:
            rows = self.conn.execute(
                f"SELECT {_PUBLIC_COLUMNS} FROM reply_templates ORDER BY position ASC, id ASC"
            ).fetchall()
        return [self._public(row) for row in rows]

    def get_template(self, template_id: int) -> dict | None:
        with self.lock:
            row = self._row(template_id)
        return self._public(row) if row is not None else None

    # --- 管理操作 ---------------------------------------------------------
    def create_template(self, title, body, position=None, active: bool = True) -> dict:
        title = self._clean_title(title)
        body = self._clean_body(body)
        if active is None:
            active = True
        if not isinstance(active, bool):
            raise TemplateError("active 必须是布尔值")
        with self.lock:
            if position is None:
                row = self.conn.execute(
                    "SELECT COALESCE(MAX(position), -1) AS p FROM reply_templates"
                ).fetchone()
                position = int(row["p"]) + 1
            else:
                position = self._clean_position(position)
            now = _now_iso()
            cursor = self.conn.execute(
                "INSERT INTO reply_templates (title, body, position, active, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (title, body, position, 1 if active else 0, now, now),
            )
            self.conn.commit()
            row = self._row(cursor.lastrowid)
        return self._public(row)

    def update_template(self, template_id: int, *, title=None, body=None,
                        position=None, active=None) -> dict:
        with self.lock:
            row = self._row(template_id)
            if row is None:
                raise TemplateNotFound(f"模板不存在: {template_id}")
            assignments: list[str] = []
            params: list = []
            if title is not None:
                assignments.append("title = ?")
                params.append(self._clean_title(title))
            if body is not None:
                assignments.append("body = ?")
                params.append(self._clean_body(body))
            if position is not None:
                assignments.append("position = ?")
                params.append(self._clean_position(position))
            if active is not None:
                if not isinstance(active, bool):
                    raise TemplateError("active 必须是布尔值")
                assignments.append("active = ?")
                params.append(1 if active else 0)
            if not assignments:
                raise TemplateError("至少提供一个可更新字段: title / body / position / active")
            self.conn.execute(
                f"UPDATE reply_templates SET {', '.join(assignments)}, updated_at = ? WHERE id = ?",
                params + [_now_iso(), int(template_id)],
            )
            self.conn.commit()
            updated = self._row(template_id)
        return self._public(updated)

    def reorder(self, ids) -> list[dict]:
        """按给定 id 顺序重排全部模板（position = 序号）；ids 必须是现有全部 id 的排列。"""
        if not isinstance(ids, (list, tuple)):
            raise TemplateError("ids 必须是模板 id 数组")
        cleaned: list[int] = []
        for value in ids:
            if isinstance(value, bool) or not isinstance(value, int):
                raise TemplateError("ids 只能包含整数")
            cleaned.append(value)
        if len(set(cleaned)) != len(cleaned):
            raise TemplateError("ids 不能包含重复值")
        with self.lock:
            existing = {
                int(row["id"]) for row in self.conn.execute("SELECT id FROM reply_templates").fetchall()
            }
            if set(cleaned) != existing:
                raise TemplateError("ids 必须恰好包含当前全部模板 id")
            now = _now_iso()
            for index, template_id in enumerate(cleaned):
                self.conn.execute(
                    "UPDATE reply_templates SET position = ?, updated_at = ? WHERE id = ?",
                    (index, now, template_id),
                )
            self.conn.commit()
        return self.list_templates()


__all__ = [
    "DEFAULT_TEMPLATES", "MAX_BODY_LENGTH", "MAX_TITLE_LENGTH", "PLACEHOLDERS",
    "TemplateError", "TemplateNotFound", "TemplateStore", "render_template",
]
