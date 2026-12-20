"""PROD-21 交班简报 / 值班日报（ADR-0009）。

按班次时间窗（消息 ``occurred_at`` 闭区间，UTC 归一比较）从真实 store 汇总：
新增 / 已办结 / 待处理 / 失败 / 回执超时 / 待回执 / 闭环完成率 / 首响与办结时长 / 高频分类；
附一段 AI 摘要（沿用 PROD-06 的注册表、模型通道、预算与四类降级，失败退回纯数据版）；
简报快照落库（冻结当时的计数与 links，之后可按 id 查看、复制 Markdown、导出 CSV）；
``links`` 给出各口径的 message_id 列表，供前端回链消息列表。

红线：只统计，不代替人工确认；``handover`` 只在人工显式确认时记录班次边界，
不改任何消息状态/version、不写 outbox、不调用回复或回执确认接口。
"""

from __future__ import annotations

import csv
import io
import json
import threading
import time
from datetime import datetime, timedelta, timezone

from ..core.feedback import todo_status
from .advisor import classify
from .ai.registry import MODELS

DEFAULT_WINDOW_HOURS = 8
MAX_WINDOW_DAYS = 31
MAX_LABEL_LEN = 60
MAX_HANDOVER_NOTE_LEN = 200
FAILED_STATUSES = ("send_failed", "dead", "parse_failed")
DISCLAIMER = "只统计，不代替人工确认；交班确认只记录班次边界，不改变消息状态"

_SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS briefings (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  created_at TEXT NOT NULL,
  window_start TEXT NOT NULL,
  window_end TEXT NOT NULL,
  window_label TEXT NOT NULL,
  generated_by TEXT NOT NULL,
  new_count INTEGER NOT NULL,
  closed_count INTEGER NOT NULL,
  completion_rate REAL NOT NULL,
  summary_source TEXT NOT NULL,
  degraded INTEGER NOT NULL,
  error_kind TEXT NOT NULL,
  summary_text TEXT NOT NULL,
  snapshot_json TEXT NOT NULL,
  handover_by TEXT,
  handover_at TEXT,
  handover_note TEXT
);
"""

_MYSQL_SCHEMA = """
CREATE TABLE IF NOT EXISTS briefings (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  created_at VARCHAR(40) NOT NULL,
  window_start VARCHAR(40) NOT NULL,
  window_end VARCHAR(40) NOT NULL,
  window_label VARCHAR(80) NOT NULL,
  generated_by VARCHAR(64) NOT NULL,
  new_count INT NOT NULL,
  closed_count INT NOT NULL,
  completion_rate DOUBLE NOT NULL,
  summary_source VARCHAR(16) NOT NULL,
  degraded TINYINT(1) NOT NULL,
  error_kind VARCHAR(32) NOT NULL,
  summary_text VARCHAR(1000) NOT NULL,
  snapshot_json LONGTEXT NOT NULL,
  handover_by VARCHAR(64) NULL,
  handover_at VARCHAR(40) NULL,
  handover_note VARCHAR(255) NULL,
  PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
"""


class BriefingError(ValueError):
    """简报参数非法（API 映射 422）。"""


class BriefingNotFound(KeyError):
    """简报不存在（API 映射 404）。"""


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _now_iso() -> str:
    return _iso(datetime.now(timezone.utc))


def parse_timestamp(value) -> datetime:
    """ISO-8601 → UTC aware datetime；无时区按 UTC。非法值抛 BriefingError。"""
    if isinstance(value, datetime):
        dt = value
    else:
        text = str(value or "").strip()
        if not text:
            raise BriefingError("时间不能为空")
        try:
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError as exc:
            raise BriefingError(f"时间不是合法 ISO-8601: {text[:40]}") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _try_parse(value):
    try:
        return parse_timestamp(value)
    except BriefingError:
        return None


def normalize_window(window_start=None, window_end=None, label=None, now=None):
    """校验并归一化时间窗：缺省=最近 8 小时；起止必须成对且 start < end、跨度 ≤ 31 天。"""
    current = now if now is not None else datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    has_start = window_start not in (None, "")
    has_end = window_end not in (None, "")
    if has_start != has_end:
        raise BriefingError("window_start 与 window_end 必须同时提供")
    if not has_start:
        end = current.astimezone(timezone.utc)
        start = end - timedelta(hours=DEFAULT_WINDOW_HOURS)
        default_label = f"最近 {DEFAULT_WINDOW_HOURS} 小时"
    else:
        start = parse_timestamp(window_start)
        end = parse_timestamp(window_end)
        default_label = "自定义时间窗"
    if start >= end:
        raise BriefingError("window_start 必须早于 window_end")
    if end - start > timedelta(days=MAX_WINDOW_DAYS):
        raise BriefingError(f"时间窗不能超过 {MAX_WINDOW_DAYS} 天")
    text = str(label or "").strip() or default_label
    if len(text) > MAX_LABEL_LEN:
        raise BriefingError(f"label 不能超过 {MAX_LABEL_LEN} 字")
    return start, end, text


def _first_transition(history: list[dict], target: str):
    times = [_try_parse(row.get("occurred_at")) for row in history if row.get("to_status") == target]
    times = [value for value in times if value is not None]
    return min(times) if times else None


def build_counts(repo, start: datetime, end: datetime, now=None) -> dict:
    """按时间窗实算统计（只读，不改任何状态）。

    - new = occurred_at 落在 [start, end] 的消息数；
    - closed = 其中 status=confirmed；pending = todo_status(status)=pending；
      failed = status ∈ {send_failed, dead, parse_failed}；awaiting_receipt = status=replied；
      timeout = 其中曾登记 receipt_timeout 反馈事件的消息数；
    - first_response_avg_seconds = 首次进入 replying 的时刻 − occurred_at（均值，仅对有记录者）；
    - closed_avg_seconds = 首次进入 confirmed 的时刻 − occurred_at（均值，仅对已确认者）；
    - top_categories = 复用 PROD-20 的规则分类，取前 5 个高频分类。
    """
    with repo.lock:
        rows = repo.store.conn.execute("SELECT id FROM messages ORDER BY id").fetchall()
        messages = [repo.store.get_message(int(row["id"])) for row in rows]
        timeout_rows = repo.store.conn.execute(
            "SELECT DISTINCT message_id FROM feedback_events WHERE kind = 'receipt_timeout'"
        ).fetchall()
        timeout_ids = {int(row["message_id"]) for row in timeout_rows}
        histories = {int(m["message_id"]): repo.store.history(int(m["message_id"])) for m in messages}
        cursor = repo.store.cursor()

    by_platform: dict = {}
    by_status: dict = {}
    categories: dict = {}
    links = {"new": [], "closed": [], "pending": [], "failed": [], "timeout": [], "awaiting_receipt": []}
    first_response: list[float] = []
    closed_durations: list[float] = []

    for message in messages:
        occurred = _try_parse(message.get("occurred_at"))
        if occurred is None or occurred < start or occurred > end:
            continue
        mid = int(message["message_id"])
        status = message.get("status") or ""
        platform = message.get("platform") or "unknown"
        by_platform[platform] = by_platform.get(platform, 0) + 1
        by_status[status] = by_status.get(status, 0) + 1
        text = ((message.get("content") or {}).get("text") or "")
        category = classify(text)
        categories[category] = categories.get(category, 0) + 1
        links["new"].append(mid)
        if status == "confirmed":
            links["closed"].append(mid)
        if todo_status(status) == "pending":
            links["pending"].append(mid)
        if status in FAILED_STATUSES:
            links["failed"].append(mid)
        if mid in timeout_ids:
            links["timeout"].append(mid)
        if status == "replied":
            links["awaiting_receipt"].append(mid)
        history = histories.get(mid, [])
        replied_at = _first_transition(history, "replying")
        if replied_at is not None:
            first_response.append(max(0.0, (replied_at - occurred).total_seconds()))
        confirmed_at = _first_transition(history, "confirmed")
        if confirmed_at is not None:
            closed_durations.append(max(0.0, (confirmed_at - occurred).total_seconds()))

    new_count = len(links["new"])
    closed_count = len(links["closed"])
    counts = {
        "new": new_count,
        "closed": closed_count,
        "pending": len(links["pending"]),
        "failed": len(links["failed"]),
        "timeout": len(links["timeout"]),
        "awaiting_receipt": len(links["awaiting_receipt"]),
        "completion_rate": round(closed_count / new_count, 4) if new_count else 0.0,
        "first_response_avg_seconds": round(sum(first_response) / len(first_response), 1) if first_response else None,
        "first_response_count": len(first_response),
        "closed_avg_seconds": round(sum(closed_durations) / len(closed_durations), 1) if closed_durations else None,
        "closed_duration_count": len(closed_durations),
    }
    top_categories = [
        {"category": name, "count": count}
        for name, count in sorted(categories.items(), key=lambda pair: (-pair[1], pair[0]))[:5]
    ]
    return {
        "counts": counts,
        "by_platform": by_platform,
        "by_status": by_status,
        "top_categories": top_categories,
        "links": {key: sorted(value) for key, value in links.items()},
        "cursor": cursor,
    }


def summary_prompt(counts: dict, top_categories: list, window_label: str) -> str:
    """交给模型做摘要的纯数据文本（不含任何凭据/正文内容；直接陈述数据，不加指令语）。"""
    names = "、".join(f"{item['category']}({item['count']})" for item in top_categories[:3]) or "无"
    percent = round((counts.get("completion_rate") or 0) * 100)
    first = counts.get("first_response_avg_seconds")
    closed = counts.get("closed_avg_seconds")
    return (
        f"本值班班次（{window_label}）简报：新增 {counts.get('new', 0)} 条，"
        f"已办结 {counts.get('closed', 0)} 条，待处理 {counts.get('pending', 0)} 条，失败 {counts.get('failed', 0)} 条，"
        f"回执超时 {counts.get('timeout', 0)} 条，待回执 {counts.get('awaiting_receipt', 0)} 条，闭环完成率 {percent}%，"
        f"首响均值 {'—' if first is None else first} 秒，办结均值 {'—' if closed is None else closed} 秒；"
        f"高频分类：{names}。"
    )


def render_markdown(snapshot: dict) -> str:
    """把快照渲染成可复制的 Markdown 简报（纯函数，输出稳定）。"""
    window = snapshot.get("window") or {}
    counts = snapshot.get("counts") or {}
    summary = snapshot.get("summary") or {}
    handover = snapshot.get("handover") or {}
    lines = [
        f"# 交班简报 · {window.get('label', '')}",
        "",
        f"- 简报编号：#{snapshot.get('briefing_id', '')}",
        f"- 生成时间：{snapshot.get('created_at', '')}",
        f"- 生成人：{snapshot.get('generated_by', '')}",
        f"- 时间窗：{window.get('start', '')} → {window.get('end', '')}",
        f"- 说明：{snapshot.get('disclaimer', DISCLAIMER)}",
        "",
        "## 核心指标",
        "",
        "| 指标 | 数值 |",
        "|---|---|",
        f"| 新增 | {counts.get('new', 0)} |",
        f"| 已办结 | {counts.get('closed', 0)} |",
        f"| 待处理 | {counts.get('pending', 0)} |",
        f"| 失败 | {counts.get('failed', 0)} |",
        f"| 回执超时 | {counts.get('timeout', 0)} |",
        f"| 待回执 | {counts.get('awaiting_receipt', 0)} |",
        f"| 闭环完成率 | {round((counts.get('completion_rate') or 0) * 100)}% |",
        f"| 首响均值 | {_duration_text(counts.get('first_response_avg_seconds'))}（{counts.get('first_response_count', 0)} 条） |",
        f"| 办结均值 | {_duration_text(counts.get('closed_avg_seconds'))}（{counts.get('closed_duration_count', 0)} 条） |",
        "",
        "## 平台分布",
        "",
    ]
    platforms = snapshot.get("by_platform") or {}
    if platforms:
        lines += [f"- {name}：{value}" for name, value in sorted(platforms.items(), key=lambda pair: (-pair[1], pair[0]))]
    else:
        lines.append("- 无")
    lines += ["", "## 高频分类", ""]
    categories = snapshot.get("top_categories") or []
    if categories:
        lines += [f"- {item['category']}：{item['count']}" for item in categories]
    else:
        lines.append("- 无")
    lines += ["", "## AI 摘要", ""]
    if summary.get("source") == "ai" and summary.get("text"):
        lines.append(summary["text"])
    else:
        reason = summary.get("error_kind") or "unavailable"
        lines.append(f"（AI 摘要不可用：{reason}；已退回纯数据版，见上方指标）")
    lines += ["", "## 回链消息", ""]
    links = snapshot.get("links") or {}
    labels = {"new": "新增", "closed": "已办结", "pending": "待处理", "failed": "失败",
              "timeout": "回执超时", "awaiting_receipt": "待回执"}
    for key, label in labels.items():
        ids = links.get(key) or []
        lines.append(f"- {label}（{len(ids)}）：" + ("、".join(f"#{mid}" for mid in ids) if ids else "无"))
    lines += ["", "## 交班确认", ""]
    if handover.get("at"):
        note = f"，备注：{handover['note']}" if handover.get("note") else ""
        lines.append(f"已由 {handover.get('by', '')} 于 {handover['at']} 确认交班{note}。")
    else:
        lines.append("尚未确认交班（需当班人员手动确认；确认只记录班次边界，不改变消息状态）。")
    lines.append("")
    return "\n".join(lines)


def _duration_text(seconds) -> str:
    if seconds is None:
        return "—"
    value = float(seconds)
    if value < 60:
        return f"{value:g} 秒"
    if value < 3600:
        return f"{value / 60:.1f} 分钟"
    return f"{value / 3600:.1f} 小时"


def render_csv(snapshot: dict) -> str:
    """把快照渲染成 CSV（带 UTF-8 BOM，三列 section,item,value；便于表格软件打开）。"""
    window = snapshot.get("window") or {}
    counts = snapshot.get("counts") or {}
    summary = snapshot.get("summary") or {}
    handover = snapshot.get("handover") or {}
    rows = [
        ["window", "label", window.get("label", "")],
        ["window", "start", window.get("start", "")],
        ["window", "end", window.get("end", "")],
        ["meta", "briefing_id", snapshot.get("briefing_id", "")],
        ["meta", "created_at", snapshot.get("created_at", "")],
        ["meta", "generated_by", snapshot.get("generated_by", "")],
    ]
    for key in ("new", "closed", "pending", "failed", "timeout", "awaiting_receipt",
                "completion_rate", "first_response_avg_seconds", "first_response_count",
                "closed_avg_seconds", "closed_duration_count"):
        rows.append(["count", key, "" if counts.get(key) is None else counts.get(key)])
    for name, value in sorted((snapshot.get("by_platform") or {}).items()):
        rows.append(["platform", name, value])
    for name, value in sorted((snapshot.get("by_status") or {}).items()):
        rows.append(["status", name, value])
    for item in snapshot.get("top_categories") or []:
        rows.append(["category", item["category"], item["count"]])
    for key, ids in (snapshot.get("links") or {}).items():
        rows.append(["links", key, ";".join(str(mid) for mid in ids)])
    rows.append(["summary", "source", summary.get("source", "")])
    rows.append(["summary", "text", summary.get("text", "")])
    rows.append(["summary", "error_kind", summary.get("error_kind", "")])
    rows.append(["handover", "by", handover.get("by") or ""])
    rows.append(["handover", "at", handover.get("at") or ""])
    rows.append(["handover", "note", handover.get("note") or ""])
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(["section", "item", "value"])
    writer.writerows(rows)
    return "\ufeff" + buffer.getvalue()


def export_briefing_file(snapshot: dict, fmt: str):
    """返回 (text, media_type, filename)；format 只支持 markdown / csv。"""
    if fmt == "markdown":
        return render_markdown(snapshot), "text/markdown; charset=utf-8", f"briefing-{snapshot.get('briefing_id')}.md"
    if fmt == "csv":
        return render_csv(snapshot), "text/csv; charset=utf-8", f"briefing-{snapshot.get('briefing_id')}.csv"
    raise BriefingError("format 只能是 markdown 或 csv")


def clear_briefings(conn, lock=None) -> int:
    """清空 briefings（演示库 reset 用：消息 id 会复用，旧快照不能让新消息回链错）。"""
    guard = lock if lock is not None else threading.RLock()
    with guard:
        conn.executescript(_MYSQL_SCHEMA if conn.is_mysql else _SQLITE_SCHEMA)
        count = len(conn.execute("SELECT id FROM briefings").fetchall())
        conn.execute("DELETE FROM briefings")
        conn.commit()
    return count


class BriefingService:
    """交班简报：实算 → AI 摘要（可降级）→ 快照落库 → 列表/详情/导出/人工交班确认。"""

    def __init__(self, repo, ai):
        self.repo = repo
        self.ai = ai
        with repo.lock:
            repo.store.conn.executescript(
                _MYSQL_SCHEMA if repo.store.conn.is_mysql else _SQLITE_SCHEMA
            )
            repo.store.conn.commit()

    # --- 生成 -------------------------------------------------------------
    def generate(self, actor: str = "", window_start=None, window_end=None, label=None, now=None) -> dict:
        start, end, window_label = normalize_window(window_start, window_end, label, now=now)
        data = build_counts(self.repo, start, end)
        summary = self._summarize(data["counts"], data["top_categories"], window_label)
        created_at = _now_iso() if now is None else _iso(now if now.tzinfo else now.replace(tzinfo=timezone.utc))
        snapshot = {
            "created_at": created_at,
            "generated_by": str(actor or "")[:64],
            "window": {"start": _iso(start), "end": _iso(end), "label": window_label},
            "counts": data["counts"],
            "by_platform": data["by_platform"],
            "by_status": data["by_status"],
            "top_categories": data["top_categories"],
            "links": data["links"],
            "summary": summary,
            "handover": {"by": None, "at": None, "note": None},
            "disclaimer": DISCLAIMER,
        }
        with self.repo.lock:
            cursor = self.repo.store.conn.execute(
                "INSERT INTO briefings (created_at, window_start, window_end, window_label, generated_by, "
                "new_count, closed_count, completion_rate, summary_source, degraded, error_kind, summary_text, "
                "snapshot_json, handover_by, handover_at, handover_note) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, NULL)",
                (created_at, _iso(start), _iso(end), window_label, snapshot["generated_by"],
                 data["counts"]["new"], data["counts"]["closed"], data["counts"]["completion_rate"],
                 summary["source"], int(summary["degraded"]), summary["error_kind"], summary["text"],
                 json.dumps(snapshot, ensure_ascii=False)),
            )
            self.repo.store.conn.commit()
            briefing_id = int(cursor.lastrowid)
        return self.get(briefing_id)

    def _summarize(self, counts: dict, top_categories: list, window_label: str) -> dict:
        """沿用 PROD-06 四类降级：成功 source=ai；任何降级 source=rule、text=''（纯数据版）。"""
        registry = self.ai.registry
        model_id = registry.resolve("summary")
        provider = MODELS[model_id]["provider"]
        started = time.monotonic()
        degraded, error_kind, text = False, "", ""
        if registry.budget_exceeded():
            degraded, error_kind = True, "budget_exceeded"
        elif not registry.key_present(provider):
            degraded, error_kind = True, "missing_key"
        else:
            try:
                text = str(
                    self.ai.client(model_id, {"content": {"text": summary_prompt(counts, top_categories, window_label)}})
                    or ""
                ).strip()
            except TimeoutError:
                degraded, error_kind = True, "timeout"
            except KeyError:
                degraded, error_kind = True, "missing_key"
            except Exception:  # noqa: BLE001 - 供应商异常降级为纯数据版，不阻断简报
                degraded, error_kind = True, "provider_error"
            if not degraded and not text:
                degraded, error_kind = True, "provider_error"
        latency_ms = int((time.monotonic() - started) * 1000)
        registry.consume()
        return {
            "text": "" if degraded else text[:500],
            "source": "rule" if degraded else "ai",
            "degraded": degraded,
            "error_kind": error_kind,
            "provider": provider,
            "model": model_id,
            "latency_ms": latency_ms,
        }

    # --- 读取 -------------------------------------------------------------
    def _row(self, briefing_id: int):
        with self.repo.lock:
            return self.repo.store.conn.execute(
                "SELECT * FROM briefings WHERE id = ?", (int(briefing_id),)
            ).fetchone()

    def _public(self, row) -> dict:
        snapshot = json.loads(row["snapshot_json"])
        snapshot["briefing_id"] = int(row["id"])
        snapshot["handover"] = {
            "by": row["handover_by"],
            "at": row["handover_at"],
            "note": row["handover_note"],
        }
        return snapshot

    def get(self, briefing_id: int) -> dict:
        row = self._row(briefing_id)
        if row is None:
            raise BriefingNotFound(f"简报不存在: {briefing_id}")
        return self._public(row)

    def list(self, limit: int = 20) -> dict:
        try:
            size = int(limit)
        except (TypeError, ValueError) as exc:
            raise BriefingError("limit 必须是整数") from exc
        if size < 1 or size > 100:
            raise BriefingError("limit 必须在 1..100 之间")
        with self.repo.lock:
            rows = self.repo.store.conn.execute(
                "SELECT * FROM briefings ORDER BY id DESC LIMIT ?", (size,)
            ).fetchall()
            total = int(self.repo.store.conn.execute("SELECT COUNT(*) AS n FROM briefings").fetchone()["n"])
        return {"items": [self._public(row) for row in rows], "total": total}

    # --- 人工确认交班 ------------------------------------------------------
    def handover(self, briefing_id: int, actor: str = "", note=None) -> dict:
        """只记录班次边界（handover{by,at,note}）；不改消息状态/version、不写 outbox。"""
        if self._row(briefing_id) is None:
            raise BriefingNotFound(f"简报不存在: {briefing_id}")
        if note is not None and not isinstance(note, str):
            raise BriefingError("note 必须是字符串")
        note_text = (note or "").strip()
        if len(note_text) > MAX_HANDOVER_NOTE_LEN:
            raise BriefingError(f"note 不能超过 {MAX_HANDOVER_NOTE_LEN} 字")
        with self.repo.lock:
            self.repo.store.conn.execute(
                "UPDATE briefings SET handover_by = ?, handover_at = ?, handover_note = ? WHERE id = ?",
                (str(actor or "")[:64], _now_iso(), note_text or None, int(briefing_id)),
            )
            self.repo.store.conn.commit()
        return self.get(briefing_id)

    # --- 导出 -------------------------------------------------------------
    def export_text(self, briefing_id: int, fmt: str = "markdown"):
        snapshot = self.get(briefing_id)
        return export_briefing_file(snapshot, fmt)


__all__ = [
    "BriefingError", "BriefingNotFound", "BriefingService", "DEFAULT_WINDOW_HOURS",
    "DISCLAIMER", "MAX_WINDOW_DAYS", "build_counts", "clear_briefings", "export_briefing_file",
    "normalize_window", "parse_timestamp", "render_csv", "render_markdown", "summary_prompt",
]
