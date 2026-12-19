"""PROD-14 批量操作：``message_ignores`` 忽略标记表 + 按条幂等的批量执行器。

- 契约面只有 ADR-0007 已批准的 ``POST /api/v1/messages/batch``。前端读取忽略标记也走这个
  端点的只读 ``status`` 动作，因此不新增只读路由、不改 ``UnifiedMessage`` / ``MessagePage``。
- 「忽略」是**服务端视图标记**，不是状态流转：冻结状态机里的 ``ignored`` 只由 ``received``
  到达，语义是「重复或非法事件被忽略」（见 docs/design/state-machine.md），不能承载用户动作。
  批量忽略只写 ``message_ignores``，消息 ``status`` / ``version`` 一律不变；``unignore`` 是其
  逆动作，让已忽略且已终态的消息也能回到活跃列表。
- 按条隔离：单条不存在 / 非法态 / 版本冲突只让该条失败，其余照常执行；重复 id 去重，
  重复提交同一批次得到 ``already``，不产生第二次流转。
- 标记与动作的关系：对已忽略消息执行 process / retry 视为重新接手，顺带清除标记。
- 边界：本模块不发送消息、不广播、不写审计；副作用由 app.py 通过 ``on_change`` 接线。
"""

from __future__ import annotations

import threading
from datetime import datetime, timezone

BATCH_ACTIONS = ("process", "retry", "ignore", "unignore", "status")
WRITE_ACTIONS = ("process", "retry", "ignore", "unignore")
MAX_BATCH_SIZE = 100

# 可推进到 processed 的入口态；其后继态视为「已处理」，重复提交返回 already。
PROCESSABLE_STATUSES = ("stored", "displayed")
PROCESSED_STATUSES = ("processed", "replying", "replied", "confirmed", "send_failed")

OK_RESULTS = ("processed", "retrying", "ignored", "unignored", "already", "ok")

_SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS message_ignores (
  message_id INTEGER PRIMARY KEY,
  actor TEXT NOT NULL,
  ignored_at TEXT NOT NULL
);
"""

_MYSQL_SCHEMA = """
CREATE TABLE IF NOT EXISTS message_ignores (
  message_id BIGINT UNSIGNED NOT NULL,
  actor VARCHAR(64) NOT NULL,
  ignored_at VARCHAR(40) NOT NULL,
  PRIMARY KEY (message_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
"""


class BatchError(ValueError):
    """批量请求参数校验失败（API 映射为 422）。"""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class IgnoreStore:
    """``message_ignores`` 访问层：只存标记，不碰 messages 表。"""

    def __init__(self, conn, lock=None):
        self.conn = conn
        self.lock = lock if lock is not None else threading.RLock()
        with self.lock:
            self.conn.executescript(_MYSQL_SCHEMA if self.conn.is_mysql else _SQLITE_SCHEMA)
            self.conn.commit()

    def is_ignored(self, message_id: int) -> bool:
        with self.lock:
            row = self.conn.execute(
                "SELECT message_id FROM message_ignores WHERE message_id = ?", (int(message_id),)
            ).fetchone()
            return row is not None

    def ignored_ids(self) -> set[int]:
        with self.lock:
            rows = self.conn.execute("SELECT message_id FROM message_ignores").fetchall()
            return {int(row["message_id"]) for row in rows}

    def mark(self, message_id: int, actor: str) -> bool:
        """打标记；已存在返回 False（幂等）。"""
        with self.lock:
            if self.is_ignored(message_id):
                return False
            self.conn.execute(
                "INSERT INTO message_ignores (message_id, actor, ignored_at) VALUES (?, ?, ?)",
                (int(message_id), str(actor), _now_iso()),
            )
            self.conn.commit()
            return True

    def clear(self, message_id: int) -> bool:
        """清除标记；本来没有返回 False（幂等）。"""
        with self.lock:
            if not self.is_ignored(message_id):
                return False
            self.conn.execute(
                "DELETE FROM message_ignores WHERE message_id = ?", (int(message_id),)
            )
            self.conn.commit()
            return True

    def clear_all(self) -> int:
        """清空全部标记（演示库 reset 用：id 会复用，旧标记不能挂到新消息上）。"""
        with self.lock:
            count = len(self.ignored_ids())
            self.conn.execute("DELETE FROM message_ignores")
            self.conn.commit()
            return count


def clean_request(action, message_ids, note=None) -> tuple[str, list[int], str | None]:
    """校验并归一化批量请求：动作合法、id 为正整数、去重保序、条数上限。"""
    if action not in BATCH_ACTIONS:
        raise BatchError(f"action 必须是 {'/'.join(BATCH_ACTIONS)} 之一")
    if not isinstance(message_ids, list) or not message_ids:
        raise BatchError("message_ids 必须是非空数组")
    if len(message_ids) > MAX_BATCH_SIZE:
        raise BatchError(f"单次批量最多 {MAX_BATCH_SIZE} 条")
    ids: list[int] = []
    for value in message_ids:
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise BatchError("message_ids 每一项必须是正整数")
        if value not in ids:
            ids.append(value)
    if note is not None and not isinstance(note, str):
        raise BatchError("note 必须是字符串")
    text = (note or "").strip()
    return action, ids, text or None


def _item(message_id, result, status=None, version=None, ignored=False, reason=None) -> dict:
    return {
        "message_id": message_id,
        "result": result,
        "status": status,
        "version": version,
        "ignored": ignored,
        "reason": reason,
    }


def _run_one(repo, ignores, action, message_id, actor, note) -> tuple[dict, dict | None]:
    """执行单条；返回 (结果, 变更后的消息)。未变更时消息为 None。"""
    try:
        current = repo.get_message(message_id)
    except KeyError:
        return _item(message_id, "not_found", reason="消息不存在"), None
    status, version = current["status"], current["version"]
    ignored = ignores.is_ignored(message_id)

    if action == "status":
        return _item(message_id, "ok", status, version, ignored), None

    if action == "ignore":
        if ignored:
            return _item(message_id, "already", status, version, True), None
        ignores.mark(message_id, actor)
        return _item(message_id, "ignored", status, version, True), None

    if action == "unignore":
        if not ignored:
            return _item(message_id, "already", status, version, False), None
        ignores.clear(message_id)
        return _item(message_id, "unignored", status, version, False), None

    if action == "process":
        if status in PROCESSED_STATUSES:
            return _item(message_id, "already", status, version, ignored), None
        if status not in PROCESSABLE_STATUSES:
            return _item(message_id, "rejected", status, version, ignored,
                         f"当前状态 {status} 不支持标记已处理"), None
        updated = repo.process(message_id, version, note)
        ignores.clear(message_id)
        return _item(message_id, "processed", updated["status"], updated["version"], False), updated

    if status == "replying":
        return _item(message_id, "already", status, version, ignored), None
    if status != "send_failed":
        return _item(message_id, "rejected", status, version, ignored,
                     f"当前状态 {status} 不支持重试"), None
    updated = repo.mark_retrying(message_id)
    ignores.clear(message_id)
    return _item(message_id, "retrying", updated["status"], updated["version"], False), updated


def run_batch(repo, ignores, action, message_ids, actor, note=None, on_change=None) -> dict:
    """逐条执行批量动作，单条异常被隔离为该条的 rejected，不中断其余条目。"""
    action, ids, note = clean_request(action, message_ids, note)
    results = []
    for message_id in ids:
        try:
            item, updated = _run_one(repo, ignores, action, message_id, actor, note)
        except (KeyError, ValueError, RuntimeError) as exc:
            item, updated = _item(message_id, "rejected", reason=str(exc) or exc.__class__.__name__), None
        results.append(item)
        if updated is not None and on_change is not None:
            on_change(action, item, updated)
    succeeded = sum(1 for item in results if item["result"] in OK_RESULTS)
    return {
        "action": action,
        "total": len(results),
        "succeeded": succeeded,
        "failed": len(results) - succeeded,
        "results": results,
    }