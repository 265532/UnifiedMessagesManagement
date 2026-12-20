"""实时运行仓储：串行化数据库访问 + 回复上下文（原路回复所需）。

核心消息/状态/outbox 仍由 ``src/core/store.py`` 与 ``src/core/service.py``
承担；本文件只加两件事：
1. 一把可重入锁：API 线程、Stream 入口线程、发送线程共用一个数据库连接；
   连接后端由 ``src/core/db.py`` 决定（MySQL 为正式运行时，SQLite 为离线/演示）；
2. ``reply_contexts`` 表：保存``sessionWebhook``、真实 userId、openConversationId
   等**平台回复定位信息**。这些字段不属于统一消息契约，因此单独存表，不塞进
   ``payload_json``，也不对外返回。
3. PROD-08：列表查询把 cursor 增量、关键词、日期闭区间与 offset 分页下推到 SQL，
   并返回过滤后的 ``total``；活跃与归档消息同表同查。
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone

from ..core.feedback import FeedbackTracker
from ..core.service import MAX_SEND_RETRIES, MessageService
from ..core.store import DuplicateReply, MessageStore, VersionConflict
from .todo_ext import TodoExtStore

# PROD-07：运行时发送重试上限沿用核心层 MAX_SEND_RETRIES（=5）。累计失败达到该值后
# 消息转 dead（终态，需人工介入）；attempts 以状态历史中 replying->send_failed 次数计量，
# 不新增表列，SQLite / MySQL 同构。

MYSQL_DDL = """
CREATE TABLE IF NOT EXISTS reply_contexts (
  message_id BIGINT UNSIGNED NOT NULL,
  platform VARCHAR(32) NOT NULL,
  payload_json LONGTEXT NOT NULL,
  created_at VARCHAR(40) NOT NULL,
  PRIMARY KEY (message_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
"""

SQLITE_DDL = """
CREATE TABLE IF NOT EXISTS reply_contexts (
  message_id INTEGER PRIMARY KEY,
  platform TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  created_at TEXT NOT NULL
)
"""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# PROD-08：关键词覆盖正文 / 发送人 / 会话名称；三者都在 payload_json 内，故用 JSON 取值
# 表达式下推到 SQL，让过滤、COUNT 与 LIMIT/OFFSET 全部在库内完成，两种后端同构。
SEARCHABLE_PATHS = ("$.content.text", "$.sender.display_name", "$.conversation.title")

# 单条消息的游标 = 其状态历史最大 id；补拉按「全局历史 id 递增」取增量。
MESSAGE_CURSOR_EXPR = (
    "(SELECT COALESCE(MAX(h.id), 0) FROM message_status_history h WHERE h.message_id = m.id)"
)


def _like_pattern(keyword: str) -> str:
    """把用户输入转成字面量 LIKE 模式，%/_/! 一律转义，避免被当作通配符。"""
    escaped = keyword.replace("!", "!!").replace("%", "!%").replace("_", "!_")
    return f"%{escaped}%"


def flatten(message: dict) -> dict:
    """把统一消息压成前端使用的列表/详情行（对齐 openapi 示例字段）。"""
    sender = message.get("sender") or {}
    content = message.get("content") or {}
    return {
        "schema_version": message.get("schema_version", "1.0.0"),
        "message_id": message.get("message_id"),
        "platform": message["platform"],
        "conversation": message.get("conversation"),
        "sender_name": sender.get("display_name"),
        "message_type": message["message_type"],
        "content_text": content.get("text"),
        "direction": message["direction"],
        "status": message["status"],
        "occurred_at": message["occurred_at"],
        "version": message["version"],
        "client_request_id": message.get("client_request_id"),
    }


class RuntimeRepo:
    def __init__(self, path: str = ":memory:", database_url: str | None = None):
        if database_url is None and isinstance(path, str) and path.startswith(
            ("mysql://", "mysql+pymysql://")
        ):
            database_url, path = path, ":memory:"
        self.store = MessageStore(path, database_url=database_url)
        self.service = MessageService(self.store)
        self.feedback = FeedbackTracker(self.store)
        self.lock = threading.RLock()
        with self.lock:
            if not self.store.conn.is_mysql:
                self.store.conn.execute("PRAGMA journal_mode=WAL")
            self.store.conn.executescript(
                MYSQL_DDL if self.store.conn.is_mysql else SQLITE_DDL
            )
            self.store.conn.commit()
            self.todo_ext = TodoExtStore(self.store.conn, lock=self.lock)

    # --- 入站 -------------------------------------------------------------
    def receive(self, platform: str, raw_payload: dict, adapter) -> dict:
        with self.lock:
            return self.service.receive(platform, raw_payload, adapter)

    def save_context(self, message_id: int, platform: str, context: dict) -> None:
        with self.lock:
            self.store.conn.execute(
                "REPLACE INTO reply_contexts (message_id, platform, payload_json, created_at) "
                "VALUES (?, ?, ?, ?)",
                (message_id, platform, json.dumps(context, ensure_ascii=False), _now_iso()),
            )
            self.store.conn.commit()

    def load_context(self, message_id: int) -> dict:
        with self.lock:
            row = self.store.conn.execute(
                "SELECT payload_json FROM reply_contexts WHERE message_id = ?", (message_id,)
            ).fetchone()
            return json.loads(row["payload_json"]) if row else {}

    # --- Outbox -----------------------------------------------------------
    def latest_outbox(self, message_id: int) -> dict | None:
        """取该消息最近一次受理的出站载荷（回复正文以 outbox 为准）。"""
        with self.lock:
            row = self.store.conn.execute(
                "SELECT id, payload_json, status FROM outbox_events "
                "WHERE message_id = ? ORDER BY id DESC LIMIT 1",
                (message_id,),
            ).fetchone()
            if row is None:
                return None
            payload = json.loads(row["payload_json"])
            payload["outbox_id"] = row["id"]
            payload["outbox_status"] = row["status"]
            return payload

    def mark_outbox(self, outbox_id: int, status: str) -> None:
        with self.lock:
            self.store.conn.execute(
                "UPDATE outbox_events SET status = ? WHERE id = ?", (status, outbox_id)
            )
            self.store.conn.commit()

    # --- 查询 -------------------------------------------------------------
    def get_message(self, message_id: int) -> dict:
        with self.lock:
            return self.store.get_message(message_id)

    def list_messages(
        self, limit: int = 50, platform: str | None = None, status: str | None = None,
        cursor: int | None = None, q: str | None = None,
        date_from: str | None = None, date_to: str | None = None, offset: int = 0,
    ) -> dict:
        with self.lock:
            clauses, params = [], []
            if platform:
                clauses.append("m.platform = ?")
                params.append(platform)
            if status:
                clauses.append("m.status = ?")
                params.append(status)
            keyword = (q or "").strip()
            if keyword:
                pattern = _like_pattern(keyword)
                clauses.append(
                    "(" + " OR ".join(
                        f"{self._payload_text(path)} LIKE ? ESCAPE '!'"
                        for path in SEARCHABLE_PATHS
                    ) + ")"
                )
                params.extend([pattern] * len(SEARCHABLE_PATHS))
            occurred_at = self._payload_text("$.occurred_at")
            if date_from:
                clauses.append(f"SUBSTR({occurred_at}, 1, 10) >= ?")
                params.append(date_from)
            if date_to:
                clauses.append(f"SUBSTR({occurred_at}, 1, 10) <= ?")
                params.append(date_to)
            if cursor is not None:
                clauses.append(f"{MESSAGE_CURSOR_EXPR} > ?")
                params.append(cursor)
            where = " WHERE " + " AND ".join(clauses) if clauses else ""
            total = int(self.store.conn.execute(
                f"SELECT COUNT(*) FROM messages m{where}", params
            ).fetchone()[0])
            order = f"{MESSAGE_CURSOR_EXPR} ASC" if cursor is not None else "m.id DESC"
            rows = self.store.conn.execute(
                f"SELECT m.id FROM messages m{where} ORDER BY {order} LIMIT ? OFFSET ?",
                params + [limit, offset],
            ).fetchall()
            items = []
            for row in rows:
                message = self.store.get_message(row["id"])
                item = flatten(message)
                item["cursor"] = self._message_cursor(row["id"])
                if message["status"] in ("send_failed", "dead", "parse_failed"):
                    history = self.store.history(row["id"])
                    item["error_message"] = history[-1]["reason"] if history else None
                items.append(item)
            return {
                "items": items,
                "next_cursor": self.store.cursor(),
                "total": total,
            }

    def _payload_text(self, path: str) -> str:
        """payload_json 内字段的 SQL 取值表达式；path 只来自 SEARCHABLE_PATHS 等字面量。"""
        expr = (
            f"JSON_UNQUOTE(JSON_EXTRACT(payload_json, '{path}'))"
            if self.store.conn.is_mysql
            else f"json_extract(payload_json, '{path}')"
        )
        # MySQL 的 JSON_UNQUOTE 把 JSON null 变成字符串 'null'，统一归零为 SQL NULL。
        return f"NULLIF({expr}, 'null')"

    def _message_cursor(self, message_id: int) -> int:
        row = self.store.conn.execute(
            "SELECT COALESCE(MAX(id), 0) FROM message_status_history WHERE message_id = ?",
            (message_id,),
        ).fetchone()
        return int(row[0] or 0)

    def detail(self, message_id: int) -> dict:
        with self.lock:
            message = flatten(self.store.get_message(message_id))
            message["status_history"] = self.feedback.status_history(message_id)
            return message

    def cursor(self) -> int:
        with self.lock:
            return self.store.cursor()

    # --- 处理与回复 -------------------------------------------------------
    def _advance_to_processed(self, message_id: int, note: str = "用户处理") -> dict:
        message = self.store.get_message(message_id)
        if message["status"] == "stored":
            message = self.store.update_status(
                message_id, "stored", "displayed", message["version"], "web", "前端展示"
            )
        if message["status"] == "displayed":
            message = self.store.update_status(
                message_id, "displayed", "processed", message["version"], "user", note
            )
        return message

    def process(self, message_id: int, version: int, note: str | None = None) -> dict:
        with self.lock:
            message = self.store.get_message(message_id)
            if message["status"] == "stored":
                message = self.store.update_status(
                    message_id, "stored", "displayed", version, "web", "前端展示"
                )
                version = message["version"]
            message = self.store.update_status(
                message_id, "displayed", "processed", version, "user", note or "用户处理"
            )
            return flatten(message)

    def accept_reply(self, message_id: int, text: str, client_request_id: str,
                     media: dict | None = None, version: int | None = None) -> dict:
        with self.lock:
            if version is not None:
                # PROD-07 乐观锁：客户端声明其看到的版本；过期版本拒绝受理，
                # 省略 version 时保持既有行为（自动推进 stored->displayed->processed）。
                current_version = self.store.get_message(message_id)["version"]
                if version != current_version:
                    raise VersionConflict(
                        f"消息 {message_id} 版本冲突：客户端 {version}，当前 {current_version}"
                    )
            message = self._advance_to_processed(message_id, "回复前标记已处理")
            accepted = self.service.reply(
                message_id, message["version"], text, client_request_id
            )
            if media is not None:
                # PROD-02：媒体引用随 outbox 载荷持久化，发送线程据此构造文件/图片消息。
                row = self.store.conn.execute(
                    "SELECT payload_json FROM outbox_events WHERE id = ?",
                    (accepted["outbox_id"],),
                ).fetchone()
                payload = json.loads(row["payload_json"]) if row else {}
                payload["media"] = media
                self.store.conn.execute(
                    "UPDATE outbox_events SET payload_json = ? WHERE id = ?",
                    (json.dumps(payload, ensure_ascii=False), accepted["outbox_id"]),
                )
                self.store.conn.commit()
            return {
                "message_id": message_id,
                "status": "replying",
                "accepted_at": _now_iso(),
                "outbox_id": accepted["outbox_id"],
                "client_request_id": accepted["client_request_id"],
            }

    def recover_interrupted(self, reason: str = "服务重启，发送中断（可重试）") -> int:
        """把上次进程遗留的 replying 消息落为 send_failed，保证页面可重试。

        发送线程随进程退出会遗留 replying；状态机允许 replying -> send_failed，
        这里只做崩溃恢复，不改动其他状态。
        """
        with self.lock:
            rows = self.store.conn.execute(
                "SELECT id FROM messages WHERE status = 'replying'"
            ).fetchall()
            recovered = 0
            for row in rows:
                message = self.store.get_message(row["id"])
                self.store.update_status(
                    row["id"], "replying", "send_failed", message["version"], "system", reason
                )
                recovered += 1
            return recovered

    def mark_retrying(self, message_id: int) -> dict:
        with self.lock:
            current = self.store.get_message(message_id)
            if current["status"] != "send_failed":
                raise VersionConflict(f"消息 {message_id} 当前状态 {current['status']} 不允许重试")
            message = self.store.update_status(
                message_id, "send_failed", "replying", current["version"], "worker", "用户手动重试"
            )
            return flatten(message)

    def send_attempts(self, message_id: int) -> int:
        """PROD-07：累计发送失败次数（状态历史中 replying->send_failed 的条数）。"""
        with self.lock:
            row = self.store.conn.execute(
                "SELECT COUNT(*) AS n FROM message_status_history "
                "WHERE message_id = ? AND from_status = 'replying' AND to_status = 'send_failed'",
                (message_id,),
            ).fetchone()
            return int(row["n"] or 0)

    def outbox_backlog(self) -> dict:
        """PROD-07：health 深度报告用的积压/失败计数（只读）。"""
        with self.lock:
            pending = self.store.conn.execute(
                "SELECT COUNT(*) AS n FROM outbox_events WHERE status = 'pending'"
            ).fetchone()["n"]
            failed = self.store.conn.execute(
                "SELECT COUNT(*) AS n FROM messages WHERE status = 'send_failed'"
            ).fetchone()["n"]
            dead = self.store.conn.execute(
                "SELECT COUNT(*) AS n FROM messages WHERE status = 'dead'"
            ).fetchone()["n"]
            return {"pending": int(pending or 0), "send_failed": int(failed or 0), "dead": int(dead or 0)}

    def finish_send(self, message_id: int, ok: bool, reason: str) -> dict:
        with self.lock:
            current = self.store.get_message(message_id)
            if current["status"] != "replying":
                raise VersionConflict(
                    f"消息 {message_id} 当前状态 {current['status']}，不在 replying"
                )
            target = "replied" if ok else "send_failed"
            message = self.store.update_status(
                message_id, "replying", target, current["version"], "worker", reason[:500]
            )
            if not ok and self.send_attempts(message_id) >= MAX_SEND_RETRIES:
                # PROD-07：重试耗尽，send_failed -> dead（状态机既有合法边），终态需人工介入。
                message = self.store.update_status(
                    message_id, "send_failed", "dead", message["version"], "worker",
                    f"重试耗尽（{MAX_SEND_RETRIES} 次发送失败），转人工处理",
                )
            return flatten(message)

    def merge_content_json(self, message_id: int, patch: dict) -> dict:
        """合并写入消息 payload_json.content（PROD-01 receipt_key 结构化留存）。

        运行时（SQLite / MySQL 同构）以 payload_json 承载统一消息体（无独立 content_json 列），
        本方法只合并 content 子对象，不改冻结契约表结构、不动状态与版本。
        """
        with self.lock:
            current = self.store.get_message(message_id)
            content = current.get("content") or {}
            content.update(patch)
            current["content"] = content
            current.pop("message_id", None)
            self.store.conn.execute(
                "UPDATE messages SET payload_json=? WHERE id=?",
                (json.dumps(current, ensure_ascii=False), message_id),
            )
            self.store.conn.commit()
            return flatten(self.store.get_message(message_id))

    def todos(self, limit: int = 50, platform: str | None = None, status: str | None = None,
              overdue: bool = False, now=None) -> dict:
        """跨平台待办聚合由核心 feedback 模块承担；items 对齐 /api/v1/todos 枚举。

        PROD-13：截止时间 / 负责人 / 内部备注存在 todo_extensions 侧表，聚合后合并进行视图；
        超期筛选在聚合层的 limit 之前生效，避免先截断再过滤导致漏项。
        """
        with self.lock:
            keep = None
            if overdue:
                ids = self.todo_ext.overdue_ids(now=now)
                keep = lambda message_id, mapped: mapped == "pending" and message_id in ids
            page = self.feedback.aggregate_todos(
                platform=platform, status=status, limit=limit, keep=keep
            )
            page["items"] = self.todo_ext.decorate(page["items"], now=now)
            return page


__all__ = ["RuntimeRepo", "flatten", "DuplicateReply", "VersionConflict"]
