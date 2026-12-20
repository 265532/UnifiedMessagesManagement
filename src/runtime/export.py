"""PROD-16 导出：消息 / 待办 / 统计三类 CSV（纯标准库，只读）。

口径与红线：
- 数据一律走既有服务端查询（``repo.list_messages`` / ``repo.feedback.aggregate_todos`` /
  ``build_stats``），不另造一套统计，也不改消息 status / version；
- 单元格做**公式注入中和**（以 = + - @ 制表符/回车开头时前置单引号），CSV 用 LF 行尾、
  不写 BOM，避免 Excel 打开时把正文当公式执行或污染表头；
- ``note``（PROD-13 内部备注）不进导出文件：它只存侧表、只回待办视图，绝不因导出扩大外发面；
- ``MAX_EXPORT_ROWS`` 是显式上限，超出抛错而不是静默截断（诚实优先）。
- 契约增量按 ADR-0007「导出路由与留存配置」；HTTP 鉴权、响应头与审计由 ``app.py`` 接线。
"""

from __future__ import annotations

import csv
import io
from datetime import datetime, timezone

from .stats import build_stats

EXPORT_KINDS = ("messages", "todos", "stats")
MAX_EXPORT_ROWS = 20000
PAGE_SIZE = 100

MESSAGE_COLUMNS = (
    "message_id", "platform", "conversation_title", "sender_name", "message_type",
    "content_text", "direction", "status", "occurred_at", "version",
)
TODO_COLUMNS = (
    "message_id", "platform", "title", "status", "message_type", "occurred_at",
    "due_at", "assignee", "overdue",
)
STATS_COLUMNS = ("section", "key", "value")
SUMMARY_KEYS = ("total", "completion_rate", "pending_todos", "awaiting_receipt", "failure_count")

_RISKY_PREFIXES = "=+-@\t\r"


class ExportError(ValueError):
    """导出参数非法或超出上限（API 映射为 422）。"""


def csv_safe(value) -> str:
    """把任意值转成 CSV 单元格文本，并中和电子表格公式注入。"""
    if value is None:
        return ""
    text = str(value)
    if text and text[0] in _RISKY_PREFIXES:
        return "'" + text
    return text


def render_csv(columns, rows) -> str:
    """按给定列顺序渲染 CSV；``rows`` 为 dict 列表，缺列按空值处理。"""
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(list(columns))
    for row in rows:
        writer.writerow([csv_safe(row.get(column)) for column in columns])
    return buffer.getvalue()


def export_file_name(kind: str, now=None) -> str:
    if kind not in EXPORT_KINDS:
        raise ExportError(f"不支持的导出类型: {kind}")
    current = now or datetime.now(timezone.utc)
    return f"umm-{kind}-{current.strftime('%Y%m%d')}.csv"


def message_rows(repo, max_rows: int = MAX_EXPORT_ROWS) -> list[dict]:
    """复用 PROD-08 的服务端分页查询读全量消息，返回扁平导出行。"""
    offset = 0
    rows: list[dict] = []
    while True:
        page = repo.list_messages(limit=PAGE_SIZE, offset=offset)
        for item in page["items"]:
            if len(rows) >= max_rows:
                raise ExportError(f"导出超过上限 {max_rows} 行，请缩小范围后重试")
            rows.append({
                "message_id": item.get("message_id"),
                "platform": item.get("platform"),
                "conversation_title": (item.get("conversation") or {}).get("title"),
                "sender_name": item.get("sender_name"),
                "message_type": item.get("message_type"),
                "content_text": item.get("content_text"),
                "direction": item.get("direction"),
                "status": item.get("status"),
                "occurred_at": item.get("occurred_at"),
                "version": item.get("version"),
            })
        offset += len(page["items"])
        if not page["items"] or offset >= int(page.get("total") or 0):
            break
    return rows


def todo_rows(repo) -> list[dict]:
    """待办导出与 ``GET /api/v1/todos`` 同源（聚合 + 侧表装饰），但不受接口 limit=100 限制。

    ``note`` 被刻意排除：内部备注只在系统内可见，不随 CSV 外带。
    """
    page = repo.feedback.aggregate_todos(limit=MAX_EXPORT_ROWS)
    items = repo.todo_ext.decorate(page["items"])
    return [{
        "message_id": item.get("message_id"),
        "platform": item.get("platform"),
        "title": item.get("title"),
        "status": item.get("status"),
        "message_type": item.get("message_type"),
        "occurred_at": item.get("occurred_at"),
        "due_at": item.get("due_at"),
        "assignee": item.get("assignee"),
        "overdue": "true" if item.get("overdue") else "false",
    } for item in items]


def stats_rows(repo) -> list[dict]:
    """把 ``build_stats`` 的结果摊成 section/key/value 三列，维度按 key 排序保证可复核。"""
    stats = build_stats(repo)
    rows = [{"section": "summary", "key": key, "value": str(stats.get(key))}
            for key in SUMMARY_KEYS]
    for section in ("by_platform", "by_status"):
        for key, value in sorted((stats.get(section) or {}).items()):
            rows.append({"section": section, "key": str(key), "value": str(value)})
    suggestions: dict[str, int] = {}
    for item in stats.get("suggestions") or []:
        kind = str(item.get("kind"))
        suggestions[kind] = suggestions.get(kind, 0) + 1
    for kind in sorted(suggestions):
        rows.append({"section": "suggestions", "key": kind, "value": str(suggestions[kind])})
    return rows


def export_csv(kind: str, repo) -> str:
    if kind == "messages":
        return render_csv(MESSAGE_COLUMNS, message_rows(repo))
    if kind == "todos":
        return render_csv(TODO_COLUMNS, todo_rows(repo))
    if kind == "stats":
        return render_csv(STATS_COLUMNS, stats_rows(repo))
    raise ExportError(f"不支持的导出类型: {kind}")


def export_catalog() -> dict:
    """``GET /api/v1/export`` 的只读清单：种类、列与上限，便于前端不硬编码列定义。"""
    columns = {"messages": MESSAGE_COLUMNS, "todos": TODO_COLUMNS, "stats": STATS_COLUMNS}
    return {
        "items": [{"kind": kind, "columns": list(columns[kind]),
                   "url": f"/api/v1/export/{kind}"} for kind in EXPORT_KINDS],
        "max_rows": MAX_EXPORT_ROWS,
        "note": "CSV 用 LF 行尾、无 BOM；公式类文本前置单引号中和；内部备注不导出",
    }


__all__ = [
    "EXPORT_KINDS", "MAX_EXPORT_ROWS", "MESSAGE_COLUMNS", "STATS_COLUMNS", "TODO_COLUMNS",
    "ExportError", "csv_safe", "export_catalog", "export_csv", "export_file_name",
    "message_rows", "render_csv", "stats_rows", "todo_rows",
]
