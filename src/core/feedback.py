"""IM-06 状态回流与待办聚合（平台无关，对齐 docs/design/state-machine.md）。

职责：
- ``confirm_ack``：平台回执到达后把 ``replied`` 推进到 ``confirmed``，并校验回执属于本次回复；
- ``compensate_timeout``：回执超时补偿——``replying`` 超时转 ``send_failed``（可重试）；
  ``replied`` 超时先尝试主动查询，查不到则登记 ``receipt_timeout`` 保持可见，不伪造状态；
  独立工作进程（``src/runtime/worker.py``）只扫描 ``replied``，不碰 API 进程内仍在发送的消息；
- ``aggregate_todos``：跨平台待办按 ``status`` / ``message_type`` 聚合，对外状态枚举对齐
  ``contracts/openapi.json`` 的 ``/api/v1/todos``（``pending`` | ``processed``）；
- ``list_failures`` / ``status_history``：失败可见与入口侧时间线。

边界：本模块不做任何平台调用；回执由 Adapter 归一化后传入，主动查询通过可注入的
``query`` 回调完成。状态流转全部复用 ``MessageStore.update_status`` 与状态机，
离线单测 / 离线演示通过不代表平台侧真实回执已验证。
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

from .schema import SCHEMA_ENUMS
from .state_machine import TransitionError

FEEDBACK_TIMEOUT_SECONDS = 30
RETRYABLE_STATUSES = ("send_failed",)
FAILURE_STATUSES = ("send_failed", "dead", "parse_failed")
TODO_PENDING_STATUSES = ("stored", "displayed")
TODO_PROCESSED_STATUSES = ("processed", "replying", "replied", "confirmed", "send_failed", "dead")
TODO_STATUS_FILTERS = ("pending", "processed")


class ReceiptError(ValueError):
    """回执缺失、平台未确认，或回执不属于本次回复。"""


def todo_status(status: str) -> str | None:
    """把消息状态映射为契约待办枚举；非待办消息返回 None。"""
    if status in TODO_PENDING_STATUSES:
        return "pending"
    if status in TODO_PROCESSED_STATUSES:
        return "processed"
    return None


def _as_datetime(value) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


class FeedbackTracker:
    def __init__(self, store, timeout_seconds: int = FEEDBACK_TIMEOUT_SECONDS, query=None, now=None):
        self.store = store
        self.timeout_seconds = timeout_seconds
        self.query = query
        self.now = now or (lambda: datetime.now(timezone.utc))
        self.contract_statuses = tuple(SCHEMA_ENUMS["status"])
        if store.conn.is_mysql:
            store.conn.execute(
                "CREATE TABLE IF NOT EXISTS feedback_events ("
                "id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY, "
                "message_id BIGINT UNSIGNED NOT NULL, kind VARCHAR(32) NOT NULL, "
                "status VARCHAR(24) NOT NULL, payload_json LONGTEXT NOT NULL, "
                "created_at VARCHAR(40) NOT NULL, "
                "KEY idx_feedback_message (message_id)"
                ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"
            )
        else:
            store.conn.execute(
                "CREATE TABLE IF NOT EXISTS feedback_events ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, "
                "message_id INTEGER NOT NULL, kind TEXT NOT NULL, "
                "status TEXT NOT NULL, payload_json TEXT NOT NULL, created_at TEXT NOT NULL)"
            )
        store.conn.commit()

    # --- 内部 -----------------------------------------------------------
    def _record(self, message_id: int, kind: str, payload: dict) -> dict:
        status = self.store.get_message(message_id)["status"]
        created_at = _as_datetime(self.now()).isoformat()
        cursor = self.store.conn.execute(
            "INSERT INTO feedback_events (message_id, kind, status, payload_json, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (message_id, kind, status, json.dumps(payload, ensure_ascii=False), created_at),
        )
        self.store.conn.commit()
        return {
            "from_status": status, "to_status": status, "reason": f"feedback:{kind}",
            "actor": "feedback", "occurred_at": created_at,
        }

    def _last_transition_at(self, message_id: int, status: str) -> datetime | None:
        row = self.store.conn.execute(
            "SELECT occurred_at FROM message_status_history "
            "WHERE message_id = ? AND to_status = ? ORDER BY id DESC LIMIT 1",
            (message_id, status),
        ).fetchone()
        return _as_datetime(row["occurred_at"]) if row else None

    def _client_request_id(self, message_id: int) -> str | None:
        row = self.store.conn.execute(
            "SELECT payload_json FROM outbox_events WHERE message_id = ? ORDER BY id DESC LIMIT 1",
            (message_id,),
        ).fetchone()
        return json.loads(row["payload_json"]).get("client_request_id") if row else None

    def _event(self, message_id: int, source: str, target: str, version: int) -> dict:
        return {
            "type": "message.status_changed",
            "cursor": self.store.cursor(),
            "data": {
                "message_id": message_id, "from_status": source,
                "to_status": target, "version": version,
            },
        }

    # --- 状态回流 ---------------------------------------------------------
    def confirm_ack(self, message_id: int, receipt: dict | None) -> dict:
        """平台回执确认：replied -> confirmed。重复回执返回 duplicate，不改状态。"""
        message = self.store.get_message(message_id)
        if message["status"] == "confirmed":
            return {"result": "duplicate", "status": "confirmed", "message_id": message_id, "event": None}
        if message["status"] != "replied":
            # 复用状态机：非 replied 的消息收到回执属非法流转，先于回执内容校验
            raise TransitionError(f"非法状态流转: {message['status']} -> confirmed")
        if not isinstance(receipt, dict) or not receipt.get("ok"):
            raise ReceiptError("回执缺失或平台未确认送达")
        expected = self._client_request_id(message_id)
        if not expected or receipt.get("client_request_id") != expected:
            raise ReceiptError("回执不属于本次回复（client_request_id 不匹配）")
        confirmed = self.store.update_status(
            message_id, "replied", "confirmed", message["version"], "platform",
            f"平台回执确认 platform_message_id={receipt.get('platform_message_id')}",
        )
        self._record(message_id, "receipt_confirmed", {"receipt": receipt})
        return {
            "result": "confirmed", "status": "confirmed", "message_id": message_id,
            "version": confirmed["version"],
            "event": self._event(message_id, "replied", "confirmed", confirmed["version"]),
        }

    def compensate_timeout(self, now=None, statuses=("replying", "replied")) -> dict:
        """回执超时补偿；返回 send_timeouts / receipt_timeouts / confirmed / events。

        ``statuses`` 限定本轮扫描的状态子集。独立的工作进程只传 ``("replied",)``：
        发送线程在 API 进程内运行，跨进程没有共享锁，工作进程此时若把仍在发送的
        ``replying`` 改成 ``send_failed``，会与稍后返回的发送结果冲突。
        """
        current = _as_datetime(now or self.now())
        report = {"send_timeouts": [], "receipt_timeouts": [], "confirmed": [], "events": []}
        selected = tuple(statuses) or ("replying", "replied")
        placeholders = ",".join("?" for _ in selected)
        rows = self.store.conn.execute(
            f"SELECT id FROM messages WHERE status IN ({placeholders}) ORDER BY id", selected
        ).fetchall()
        for row in rows:
            message_id = int(row["id"])
            message = self.store.get_message(message_id)
            entered = self._last_transition_at(message_id, message["status"])
            elapsed = (current - entered).total_seconds() if entered else 0.0
            if elapsed <= self.timeout_seconds:
                continue
            if message["status"] == "replying":
                failed = self.store.update_status(
                    message_id, "replying", "send_failed", message["version"], "compensator",
                    f"回执超时：发送结果 {int(elapsed)} 秒未返回，转为可重试",
                )
                self._record(message_id, "send_timeout", {"elapsed_seconds": int(elapsed)})
                report["send_timeouts"].append(message_id)
                report["events"].append(self._event(message_id, "replying", "send_failed", failed["version"]))
                continue
            receipt = None
            if self.query is not None:
                try:
                    receipt = self.query(message_id)
                except Exception:  # noqa: BLE001 - 查询失败按无回执处理，不中断补偿
                    receipt = None
            try:
                result = self.confirm_ack(message_id, receipt)
            except ReceiptError:
                result = None
            if result:
                report["confirmed"].append(message_id)
                report["events"].append(result["event"])
            else:
                self._record(message_id, "receipt_timeout", {"elapsed_seconds": int(elapsed)})
                report["receipt_timeouts"].append(message_id)
        return report

    # --- 失败可见 ---------------------------------------------------------
    def list_failures(self, limit: int = 100) -> list[dict]:
        """列出 send_failed / dead / parse_failed 与回执超时项；只有 send_failed 可重试。"""
        placeholders = ",".join("?" for _ in FAILURE_STATUSES)
        items = []
        rows = self.store.conn.execute(
            f"SELECT id FROM messages WHERE status IN ({placeholders}) ORDER BY id DESC LIMIT ?",
            (*FAILURE_STATUSES, limit),
        ).fetchall()
        for row in rows:
            message = self.store.get_message(int(row["id"]))
            history = self.store.history(int(row["id"]))
            items.append({
                "message_id": int(row["id"]), "platform": message["platform"],
                "status": message["status"], "kind": message["status"],
                "reason": history[-1]["reason"] if history else None,
                "retryable": message["status"] in RETRYABLE_STATUSES,
            })
        rows = self.store.conn.execute(
            "SELECT f.message_id, f.created_at FROM feedback_events f "
            "JOIN messages m ON m.id = f.message_id "
            "WHERE f.kind = 'receipt_timeout' AND m.status = 'replied' ORDER BY f.id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        for row in rows:
            items.append({
                "message_id": int(row["message_id"]),
                "platform": self.store.get_message(int(row["message_id"]))["platform"],
                "status": "replied", "kind": "receipt_timeout",
                "reason": "回执超时未确认，平台侧送达状态未知", "retryable": False,
            })
        return sorted(items, key=lambda item: item["message_id"], reverse=True)

    def status_history(self, message_id: int) -> list[dict]:
        """状态机历史与回执事件合并成入口侧时间线。"""
        rows = self.store.conn.execute(
            "SELECT kind, status, created_at FROM feedback_events WHERE message_id = ? ORDER BY id",
            (message_id,),
        ).fetchall()
        events = [
            {
                "from_status": row["status"], "to_status": row["status"],
                "reason": f"feedback:{row['kind']}", "actor": "feedback",
                "occurred_at": row["created_at"],
            }
            for row in rows
        ]
        return sorted(
            [*self.store.history(message_id), *events],
            key=lambda item: item["occurred_at"],
        )

    # --- 待办聚合 ---------------------------------------------------------
    def aggregate_todos(self, platform: str | None = None, status: str | None = None,
                        limit: int = 100, keep=None) -> dict:
        """跨平台待办聚合：items 对齐 /api/v1/todos，summary 按 status / message_type / platform 计数。

        ``keep(message_id, mapped_status)`` 是可选的行级筛选，在 limit 截断之前生效
        （PROD-13 超期筛选用），与 status 一样只影响 items、不影响 summary 口径。
        """
        if status is not None and status not in TODO_STATUS_FILTERS:
            raise ValueError(f"待办 status 只能是 {TODO_STATUS_FILTERS}，收到 {status!r}")
        sql, params = "SELECT id FROM messages", []
        if platform:
            sql += " WHERE platform = ?"
            params.append(platform)
        items, by_status, by_message_type, by_platform = [], {}, {}, {}
        for row in self.store.conn.execute(sql + " ORDER BY id DESC", params).fetchall():
            message = self.store.get_message(int(row["id"]))
            by_status[message["status"]] = by_status.get(message["status"], 0) + 1
            mapped = todo_status(message["status"])
            if mapped is None:
                continue
            by_message_type[message["message_type"]] = by_message_type.get(message["message_type"], 0) + 1
            by_platform[message["platform"]] = by_platform.get(message["platform"], 0) + 1
            if (status is None or status == mapped) and len(items) < limit and (
                keep is None or keep(message["message_id"], mapped)
            ):
                items.append({
                    "message_id": message["message_id"], "platform": message["platform"],
                    "title": message["content"]["text"] or "（无文本）", "status": mapped,
                    "message_type": message["message_type"], "occurred_at": message["occurred_at"],
                })
        return {
            "items": items,
            "summary": {
                "total": sum(by_platform.values()),
                "by_status": by_status, "by_message_type": by_message_type, "by_platform": by_platform,
            },
            "cursor": self.store.cursor(),
        }


__all__ = [
    "FEEDBACK_TIMEOUT_SECONDS", "FeedbackTracker", "ReceiptError", "todo_status",
]
