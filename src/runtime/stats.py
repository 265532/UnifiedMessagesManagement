"""CL-01 处理统计与分类建议（纯标准库，顶层不导入 FastAPI/uvicorn）。

从真实 store 聚合：
- by_platform / by_status 维度计数；
- 闭环完成率（confirmed / 总消息数）、待处理待办、待回执、异常计数；
- suggestions 规则式分类建议：逐条带 message_id 与理由，可追踪到具体消息。

本模块不做任何平台调用；统计口径与 ``src/core/feedback.py`` 的待办/失败枚举一致。
"""

from __future__ import annotations

from ..core.feedback import todo_status
from .todo_ext import TODO_DUE_SUGGESTION_KIND

__all__ = ["build_stats"]


def build_stats(repo) -> dict:
    """聚合当前库的处理统计与分类建议；只读，不改任何状态。"""
    with repo.lock:
        rows = repo.store.conn.execute("SELECT id FROM messages ORDER BY id").fetchall()
        messages = [repo.store.get_message(int(row["id"])) for row in rows]
        failures = repo.feedback.list_failures()
        overdue_ids = repo.todo_ext.overdue_ids()
        cursor = repo.store.cursor()

    by_platform: dict = {}
    by_status: dict = {}
    for message in messages:
        by_platform[message["platform"]] = by_platform.get(message["platform"], 0) + 1
        by_status[message["status"]] = by_status.get(message["status"], 0) + 1

    total = len(messages)
    confirmed = by_status.get("confirmed", 0)
    pending_todos = sum(1 for m in messages if todo_status(m["status"]) == "pending")
    timeout_ids = {item["message_id"] for item in failures if item["kind"] == "receipt_timeout"}

    suggestions = []
    for message in messages:
        status = message["status"]
        message_id = message["message_id"]
        if status in ("stored", "displayed"):
            kind, reason = "pending_process", "已入库尚未处理，建议尽快处理并回复"
        elif status == "send_failed":
            kind, reason = "retry", "发送失败可重试，建议在异常中心重试"
        elif status == "dead":
            kind, reason = "manual", "重试耗尽，需人工介入处理"
        elif status == "replied" and message_id in timeout_ids:
            kind, reason = "receipt_follow_up", "回执超时未确认，建议跟进平台送达状态"
        else:
            continue
        suggestions.append({
            "message_id": message_id,
            "platform": message["platform"],
            "status": status,
            "kind": kind,
            "reason": reason,
        })
        # PROD-13：到期待办另出一条 todo_due，供站内与桌面提醒共用；不顶掉 pending_process。
        if todo_status(status) == "pending" and message_id in overdue_ids:
            suggestions.append({
                "message_id": message_id,
                "platform": message["platform"],
                "status": status,
                "kind": TODO_DUE_SUGGESTION_KIND,
                "reason": "待办已过截止时间仍未处理，建议尽快跟进",
            })

    return {
        "total": total,
        "by_platform": by_platform,
        "by_status": by_status,
        "completion_rate": round(confirmed / total, 4) if total else 0.0,
        "pending_todos": pending_todos,
        "awaiting_receipt": by_status.get("replied", 0),
        "failure_count": len(failures),
        "suggestions": suggestions,
        "cursor": cursor,
    }