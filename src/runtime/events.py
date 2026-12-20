"""PROD-25 跨平台同事件合并（ADR-0013）。

同一份通知常同时发到飞书群与钉钉群 → 按「内容归一化 + 时间窗 + 相似度」识别跨平台近似重复，
聚合为一条「统一事件」并保留来源（平台/消息回链）；支持：
- 自动扫描（scan）：跨平台、时间窗内、相似度 ≥ 0.8 的未归组消息聚成 auto 事件；
- 手动合并（merge）：把 ≥2 条未归组消息合并为 manual 事件；
- 拆分（split）：移出指定消息；剩余 <2 条则事件解散，成员回到未归组；
- 联动处理（process）：对成员中 stored/displayed 的消息走**既有合法流转**到 processed，其余跳过；
- 撤销（undo）：回退最近一次结构操作（scan/merge/split，LIFO）——用 event_ops 的 before/after 快照恢复。

红线：只新增 event_groups / event_members / event_ops 三张侧表；不吃掉/不改冻结的 UnifiedMessage；不改状态机合法边；
联动处理只调用既有 ``repo.process``（stored→displayed→processed）；**不自动回复、不自动确认、不发平台请求**。
"""

from __future__ import annotations

import difflib
import json
import threading
from datetime import datetime, timedelta, timezone

DEFAULT_WINDOW_HOURS = 24
MIN_WINDOW_HOURS = 1
MAX_WINDOW_HOURS = 168
SIMILARITY_THRESHOLD = 0.8
TITLE_LEN = 40
MAX_TITLE_LEN = 60
PROCESSABLE_STATUSES = ("stored", "displayed")
SOURCE_AUTO = "auto"
SOURCE_MANUAL = "manual"

_SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS event_groups (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL,
  source TEXT NOT NULL,
  created_at TEXT NOT NULL,
  created_by TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS event_members (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  event_id INTEGER NOT NULL,
  message_id INTEGER NOT NULL,
  added_at TEXT NOT NULL,
  added_by TEXT NOT NULL,
  link_source TEXT NOT NULL,
  UNIQUE (message_id)
);
CREATE TABLE IF NOT EXISTS event_ops (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  op TEXT NOT NULL,
  before_json TEXT NOT NULL,
  after_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  actor TEXT NOT NULL,
  undone INTEGER NOT NULL DEFAULT 0
);
"""

_MYSQL_SCHEMA = """
CREATE TABLE IF NOT EXISTS event_groups (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  title VARCHAR(120) NOT NULL,
  source VARCHAR(16) NOT NULL,
  created_at VARCHAR(40) NOT NULL,
  created_by VARCHAR(64) NOT NULL,
  PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
CREATE TABLE IF NOT EXISTS event_members (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  event_id BIGINT UNSIGNED NOT NULL,
  message_id BIGINT UNSIGNED NOT NULL,
  added_at VARCHAR(40) NOT NULL,
  added_by VARCHAR(64) NOT NULL,
  link_source VARCHAR(16) NOT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_event_message (message_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
CREATE TABLE IF NOT EXISTS event_ops (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  op VARCHAR(16) NOT NULL,
  before_json LONGTEXT NOT NULL,
  after_json LONGTEXT NOT NULL,
  created_at VARCHAR(40) NOT NULL,
  actor VARCHAR(64) NOT NULL,
  undone TINYINT(1) NOT NULL DEFAULT 0,
  PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
"""


class EventError(ValueError):
    """参数/状态非法（API 映射 422）。"""


class EventNotFound(KeyError):
    """统一事件不存在（API 映射 404）。"""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _parse_ts(value):
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def normalize_content(text) -> str:
    """内容归一化：去「【演示】」前缀 → 小写 → 只保留字母/数字/汉字（去空白和标点）。"""
    raw = str(text or "").replace("【演示】", "")
    return "".join(ch.lower() for ch in raw if ch.isalnum())


def similarity(a: str, b: str) -> float:
    """归一化文本相似度：相等或互相包含 → 1.0；否则 SequenceMatcher ratio。"""
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    if a in b or b in a:
        return 1.0
    return difflib.SequenceMatcher(None, a, b).ratio()


def find_clusters(messages: list[dict], window_hours: int = DEFAULT_WINDOW_HOURS,
                  threshold: float = SIMILARITY_THRESHOLD) -> list[list[dict]]:
    """按时间窗 + 跨平台 + 相似度聚类；返回 ≥2 条且 ≥2 个平台的簇（每项 [{message_id, platform}]）。"""
    items = []
    for message in messages:
        ts = _parse_ts(message.get("occurred_at"))
        if ts is None:
            continue
        norm = normalize_content(((message.get("content") or {}).get("text") or ""))
        if not norm:
            continue
        items.append({
            "message_id": int(message["message_id"]),
            "platform": message.get("platform") or "",
            "ts": ts,
            "norm": norm,
        })
    items.sort(key=lambda item: (item["ts"], item["message_id"]))
    parent = list(range(len(items)))

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    window = timedelta(hours=window_hours)
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            if items[j]["ts"] - items[i]["ts"] > window:
                break
            if items[i]["platform"] == items[j]["platform"]:
                continue
            if similarity(items[i]["norm"], items[j]["norm"]) >= threshold:
                union(i, j)

    groups: dict[int, list[dict]] = {}
    for index, item in enumerate(items):
        groups.setdefault(find(index), []).append(item)
    clusters = [
        [{"message_id": item["message_id"], "platform": item["platform"]} for item in group]
        for group in groups.values()
        if len(group) >= 2 and len({item["platform"] for item in group}) >= 2
    ]
    clusters.sort(key=lambda cluster: cluster[0]["message_id"])
    return clusters


def _clean_ids(raw, field: str = "message_ids") -> list[int]:
    if not isinstance(raw, list) or not raw:
        raise EventError(f"{field} 必须是非空数组")
    ids: list[int] = []
    for value in raw:
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise EventError(f"{field} 必须是正整数数组")
        if value not in ids:
            ids.append(value)
    return ids


def clear_events(conn, lock=None) -> int:
    """清空统一事件三表（演示库 reset 用）。返回清掉的事件数。"""
    guard = lock if lock is not None else threading.RLock()
    with guard:
        conn.executescript(_MYSQL_SCHEMA if conn.is_mysql else _SQLITE_SCHEMA)
        count = len(conn.execute("SELECT id FROM event_groups").fetchall())
        for table in ("event_members", "event_ops", "event_groups"):
            conn.execute(f"DELETE FROM {table}")
        conn.commit()
    return count


class EventStore:
    """跨平台同事件合并：统一事件、成员、结构操作日志与撤销。"""

    def __init__(self, repo):
        self.repo = repo
        self.conn = repo.store.conn
        self.lock = getattr(repo, "lock", None) or threading.RLock()
        with self.lock:
            self.conn.executescript(_MYSQL_SCHEMA if self.conn.is_mysql else _SQLITE_SCHEMA)
            self.conn.commit()

    # --- 读取/序列化 ------------------------------------------------------
    def _member_rows(self, event_id: int):
        return self.conn.execute(
            "SELECT * FROM event_members WHERE event_id = ? ORDER BY id", (int(event_id),)
        ).fetchall()

    def _member_public(self, row) -> dict:
        message = self.repo.get_message(int(row["message_id"]))
        text = ((message.get("content") or {}).get("text") or "")
        sender = ((message.get("sender") or {}).get("display_name") or "")
        return {
            "message_id": int(row["message_id"]),
            "platform": message.get("platform") or "",
            "sender_name": sender,
            "status": message.get("status") or "",
            "occurred_at": message.get("occurred_at") or "",
            "content_excerpt": text[:60],
            "link_source": row["link_source"],
        }

    def _public(self, row) -> dict:
        members = [self._member_public(member) for member in self._member_rows(int(row["id"]))]
        return {
            "event_id": int(row["id"]),
            "title": row["title"],
            "source": row["source"],
            "created_at": row["created_at"],
            "created_by": row["created_by"],
            "member_count": len(members),
            "platforms": sorted({member["platform"] for member in members}),
            "members": members,
        }

    def _group_row(self, event_id: int):
        return self.conn.execute("SELECT * FROM event_groups WHERE id = ?", (int(event_id),)).fetchone()

    def get_event(self, event_id: int) -> dict:
        with self.lock:
            row = self._group_row(event_id)
        if row is None:
            raise EventNotFound(f"统一事件不存在: {event_id}")
        return self._public(row)

    def list_events(self) -> dict:
        with self.lock:
            rows = self.conn.execute("SELECT * FROM event_groups ORDER BY id DESC").fetchall()
            items = [self._public(row) for row in rows]
        return {"items": items, "total": len(items)}

    def _snapshot(self, event_ids) -> list[dict]:
        """内部快照（可恢复）：含 source/created_at 与成员来源信息。"""
        snapshots = []
        for event_id in event_ids:
            row = self._group_row(event_id)
            if row is None:
                continue
            members = self._member_rows(event_id)
            snapshots.append({
                "event_id": int(row["id"]),
                "title": row["title"],
                "source": row["source"],
                "created_at": row["created_at"],
                "created_by": row["created_by"],
                "members": [{
                    "message_id": int(member["message_id"]),
                    "added_at": member["added_at"],
                    "added_by": member["added_by"],
                    "link_source": member["link_source"],
                } for member in members],
            })
        return snapshots

    def _restore(self, snapshots: list[dict], clear_ids) -> None:
        for event_id in clear_ids:
            self.conn.execute("DELETE FROM event_members WHERE event_id = ?", (int(event_id),))
            self.conn.execute("DELETE FROM event_groups WHERE id = ?", (int(event_id),))
        for snapshot in snapshots:
            self.conn.execute(
                "INSERT INTO event_groups (id, title, source, created_at, created_by) VALUES (?, ?, ?, ?, ?)",
                (int(snapshot["event_id"]), snapshot["title"], snapshot["source"],
                 snapshot["created_at"], snapshot["created_by"]),
            )
            for member in snapshot.get("members", []):
                self.conn.execute(
                    "INSERT INTO event_members (event_id, message_id, added_at, added_by, link_source) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (int(snapshot["event_id"]), int(member["message_id"]), member["added_at"],
                     member["added_by"], member.get("link_source", SOURCE_MANUAL)),
                )

    def _record_op(self, op: str, before: list, after: list, actor: str) -> int:
        cursor = self.conn.execute(
            "INSERT INTO event_ops (op, before_json, after_json, created_at, actor, undone) "
            "VALUES (?, ?, ?, ?, ?, 0)",
            (op, json.dumps(before, ensure_ascii=False), json.dumps(after, ensure_ascii=False),
             _now_iso(), str(actor or "")[:64]),
        )
        return int(cursor.lastrowid)

    # --- 自动扫描 ---------------------------------------------------------
    def scan(self, window_hours=DEFAULT_WINDOW_HOURS, actor: str = "") -> dict:
        if isinstance(window_hours, bool) or not isinstance(window_hours, int):
            raise EventError("window_hours 必须是整数")
        if window_hours < MIN_WINDOW_HOURS or window_hours > MAX_WINDOW_HOURS:
            raise EventError(f"window_hours 必须在 {MIN_WINDOW_HOURS}..{MAX_WINDOW_HOURS} 之间")
        with self.lock:
            grouped = {int(row["message_id"]) for row in self.conn.execute("SELECT message_id FROM event_members").fetchall()}
            rows = self.conn.execute("SELECT id FROM messages ORDER BY id").fetchall()
        considered = [self.repo.get_message(int(row["id"])) for row in rows
                      if int(row["id"]) not in grouped]
        clusters = find_clusters(considered, window_hours=window_hours)
        created_ids: list[int] = []
        with self.lock:
            for cluster in clusters:
                first = self.repo.get_message(cluster[0]["message_id"])
                text = ((first.get("content") or {}).get("text") or "").strip()
                title = text[:TITLE_LEN] or f"统一事件 #{len(created_ids) + 1}"
                cursor = self.conn.execute(
                    "INSERT INTO event_groups (title, source, created_at, created_by) VALUES (?, ?, ?, ?)",
                    (title, SOURCE_AUTO, _now_iso(), str(actor or "")[:64]),
                )
                event_id = int(cursor.lastrowid)
                for item in cluster:
                    self.conn.execute(
                        "INSERT INTO event_members (event_id, message_id, added_at, added_by, link_source) "
                        "VALUES (?, ?, ?, ?, ?)",
                        (event_id, int(item["message_id"]), _now_iso(), str(actor or "")[:64], SOURCE_AUTO),
                    )
                created_ids.append(event_id)
            if created_ids:
                after = self._snapshot(created_ids)
                self._record_op("scan", [], after, actor)
            self.conn.commit()
            groups = [self._public(self._group_row(event_id)) for event_id in created_ids]
        return {"scanned": len(considered), "groups_created": len(created_ids), "groups": groups}

    # --- 手动合并 ---------------------------------------------------------
    def merge(self, message_ids, title=None, actor: str = "") -> dict:
        ids = _clean_ids(message_ids)
        if len(ids) < 2:
            raise EventError("至少需要 2 条消息才能合并为统一事件")
        messages = []
        for message_id in ids:
            try:
                messages.append(self.repo.get_message(message_id))
            except KeyError as exc:
                raise EventError(f"消息不存在: #{message_id}") from exc
        with self.lock:
            existing = self.conn.execute(
                "SELECT message_id, event_id FROM event_members WHERE message_id IN (%s)"
                % ",".join("?" for _ in ids), ids,
            ).fetchall()
            if existing:
                first = existing[0]
                raise EventError(f"消息 #{int(first['message_id'])} 已在统一事件 #{int(first['event_id'])} 中，请先拆分或撤销")
        if title is not None and not isinstance(title, str):
            raise EventError("title 必须是字符串")
        clean_title = (title or "").strip()
        if len(clean_title) > MAX_TITLE_LEN:
            raise EventError(f"title 不能超过 {MAX_TITLE_LEN} 字")
        if not clean_title:
            clean_title = (((messages[0].get("content") or {}).get("text") or "").strip()[:TITLE_LEN]) or "统一事件"
        now = _now_iso()
        with self.lock:
            cursor = self.conn.execute(
                "INSERT INTO event_groups (title, source, created_at, created_by) VALUES (?, ?, ?, ?)",
                (clean_title, SOURCE_MANUAL, now, str(actor or "")[:64]),
            )
            event_id = int(cursor.lastrowid)
            for message_id in ids:
                self.conn.execute(
                    "INSERT INTO event_members (event_id, message_id, added_at, added_by, link_source) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (event_id, int(message_id), now, str(actor or "")[:64], SOURCE_MANUAL),
                )
            self._record_op("merge", [], self._snapshot([event_id]), actor)
            self.conn.commit()
        return self.get_event(event_id)

    # --- 拆分 -------------------------------------------------------------
    def split(self, event_id: int, message_ids, actor: str = "") -> dict:
        ids = _clean_ids(message_ids)
        with self.lock:
            group = self._group_row(event_id)
            if group is None:
                raise EventNotFound(f"统一事件不存在: {event_id}")
            member_ids = {int(row["message_id"]) for row in self._member_rows(event_id)}
            missing = [message_id for message_id in ids if message_id not in member_ids]
            if missing:
                raise EventError(f"这些消息不在统一事件 #{event_id} 中: {missing}")
            before = self._snapshot([event_id])
            self.conn.execute(
                "DELETE FROM event_members WHERE event_id = ? AND message_id IN (%s)"
                % ",".join("?" for _ in ids), [int(event_id)] + ids,
            )
            remaining = [int(row["message_id"]) for row in self._member_rows(event_id)]
            dissolved = len(remaining) < 2
            if dissolved:
                self.conn.execute("DELETE FROM event_members WHERE event_id = ?", (int(event_id),))
                self.conn.execute("DELETE FROM event_groups WHERE id = ?", (int(event_id),))
                after: list = []
            else:
                after = self._snapshot([event_id])
            self._record_op("split", before, after, actor)
            self.conn.commit()
            result = {
                "event_id": int(event_id),
                "removed": ids,
                "dissolved": dissolved,
                "event": None if dissolved else self._public(self._group_row(event_id)),
            }
        return result

    # --- 联动处理 ---------------------------------------------------------
    def process(self, event_id: int, actor: str = "") -> dict:
        with self.lock:
            group = self._group_row(event_id)
            if group is None:
                raise EventNotFound(f"统一事件不存在: {event_id}")
            members = self._member_rows(event_id)
        processed: list[int] = []
        skipped: list[dict] = []
        for member in members:
            message_id = int(member["message_id"])
            message = self.repo.get_message(message_id)
            status = message.get("status") or ""
            if status not in PROCESSABLE_STATUSES:
                skipped.append({"message_id": message_id, "status": status})
                continue
            try:
                self.repo.process(message_id, message["version"])
                processed.append(message_id)
            except Exception:  # noqa: BLE001 - 状态已变化（并发）时如实归入跳过，不伪造成功
                skipped.append({"message_id": message_id, "status": self.repo.get_message(message_id).get("status", status)})
        return {
            "event_id": int(event_id),
            "processed": processed,
            "skipped": skipped,
            "event": self.get_event(event_id),
        }

    # --- 撤销（LIFO） -----------------------------------------------------
    def undo(self, actor: str = "") -> dict:
        with self.lock:
            row = self.conn.execute(
                "SELECT * FROM event_ops WHERE undone = 0 ORDER BY id DESC LIMIT 1"
            ).fetchone()
            if row is None:
                return {"undone": False, "op": None, "event_ids": [], "events": []}
            before = json.loads(row["before_json"] or "[]")
            after = json.loads(row["after_json"] or "[]")
            affected = sorted({int(item["event_id"]) for item in before} | {int(item["event_id"]) for item in after})
            self._restore(before, affected)
            self.conn.execute("UPDATE event_ops SET undone = 1 WHERE id = ?", (int(row["id"]),))
            self.conn.commit()
            events = [self._public(self._group_row(event_id)) for event_id in affected
                      if self._group_row(event_id) is not None]
        return {"undone": True, "op": row["op"], "event_ids": affected, "events": events}


__all__ = [
    "DEFAULT_WINDOW_HOURS", "EventError", "EventNotFound", "EventStore", "MAX_WINDOW_HOURS",
    "MIN_WINDOW_HOURS", "PROCESSABLE_STATUSES", "SIMILARITY_THRESHOLD", "clear_events",
    "find_clusters", "normalize_content", "similarity",
]
