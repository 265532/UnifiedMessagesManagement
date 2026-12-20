"""PROD-23 规则自动化中心（无代码规则，ADR-0011）。

- 条件（全部可选、至少 1 项）：platform / keyword / sender / message_type / time_from / time_to（HH:MM，跨零点可用）；
- 动作（至少 1 项，**只做内部动作**）：tag 打标、todo 生成内部待办条目、notify 内部通知条目、star 星标；
- 预览只读（按当前消息实算，不写任何数据）；执行（run）写 rule_hits / rule_marks；启停改 rules.enabled；
  命中计数由 rule_hits 实算；规则创建/更新/执行写既有 audit_log（rule.create / rule.update / rule.run）。

红线：本模块只写 rules / rule_hits / rule_marks（与调用方写审计）；**不**回复、**不**确认、**不**推进消息状态、
不改消息 version、不写 outbox、不向平台发请求。规则由显式「预览 / 执行」触发（不接入入站同步路径）。
"""

from __future__ import annotations

import json
import re
import threading
from datetime import datetime, timezone

from ..core.state_machine import ALLOWED_TRANSITIONS  # noqa: F401  (保留运行时导入约定，不使用状态机)

RULE_CONDITION_KEYS = ("platform", "keyword", "sender", "message_type", "time_from", "time_to")
RULE_ACTION_KEYS = ("tag", "todo", "notify", "star")
RULE_PLATFORMS = ("dingtalk", "feishu")
MAX_NAME_LEN = 60
MAX_KEYWORD_LEN = 80
MAX_TAG_LEN = 20
PREVIEW_LIMIT = 50
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")

_SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS rules (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  enabled INTEGER NOT NULL DEFAULT 1,
  conditions_json TEXT NOT NULL,
  actions_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  created_by TEXT NOT NULL,
  updated_by TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS rule_hits (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  rule_id INTEGER NOT NULL,
  message_id INTEGER NOT NULL,
  actions_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE (rule_id, message_id)
);
CREATE TABLE IF NOT EXISTS rule_marks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  rule_id INTEGER NOT NULL,
  message_id INTEGER NOT NULL,
  tag TEXT,
  starred INTEGER NOT NULL DEFAULT 0,
  todo INTEGER NOT NULL DEFAULT 0,
  notify INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  UNIQUE (rule_id, message_id)
);
"""

_MYSQL_SCHEMA = """
CREATE TABLE IF NOT EXISTS rules (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  name VARCHAR(120) NOT NULL,
  enabled TINYINT(1) NOT NULL DEFAULT 1,
  conditions_json TEXT NOT NULL,
  actions_json TEXT NOT NULL,
  created_at VARCHAR(40) NOT NULL,
  updated_at VARCHAR(40) NOT NULL,
  created_by VARCHAR(64) NOT NULL,
  updated_by VARCHAR(64) NOT NULL,
  PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
CREATE TABLE IF NOT EXISTS rule_hits (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  rule_id BIGINT UNSIGNED NOT NULL,
  message_id BIGINT UNSIGNED NOT NULL,
  actions_json TEXT NOT NULL,
  created_at VARCHAR(40) NOT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_rule_message (rule_id, message_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
CREATE TABLE IF NOT EXISTS rule_marks (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  rule_id BIGINT UNSIGNED NOT NULL,
  message_id BIGINT UNSIGNED NOT NULL,
  tag VARCHAR(64) NULL,
  starred TINYINT(1) NOT NULL DEFAULT 0,
  todo TINYINT(1) NOT NULL DEFAULT 0,
  notify TINYINT(1) NOT NULL DEFAULT 0,
  created_at VARCHAR(40) NOT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_rule_marks_message (rule_id, message_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
"""


class RuleError(ValueError):
    """规则参数非法（API 映射 422）。"""


class RuleNotFound(KeyError):
    """规则不存在（API 映射 404）。"""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _clean_text(value, max_len: int, field: str) -> str:
    if not isinstance(value, str):
        raise RuleError(f"{field} 必须是字符串")
    text = value.strip()
    if len(text) > max_len:
        raise RuleError(f"{field} 不能超过 {max_len} 字")
    return text


def clean_conditions(raw) -> dict:
    """校验并归一化条件：允许 6 个键，至少 1 项非空；空值忽略。"""
    if not isinstance(raw, dict):
        raise RuleError("conditions 必须是 JSON 对象")
    unknown = sorted(set(raw) - set(RULE_CONDITION_KEYS))
    if unknown:
        raise RuleError(f"conditions 不支持字段: {', '.join(unknown)}")
    clean: dict = {}
    platform = raw.get("platform")
    if platform not in (None, ""):
        if platform not in RULE_PLATFORMS:
            raise RuleError(f"platform 只能是 {', '.join(RULE_PLATFORMS)}")
        clean["platform"] = platform
    keyword = raw.get("keyword")
    if keyword not in (None, ""):
        text = _clean_text(keyword, MAX_KEYWORD_LEN, "keyword")
        if text:
            clean["keyword"] = text
    sender = raw.get("sender")
    if sender not in (None, ""):
        text = _clean_text(sender, MAX_KEYWORD_LEN, "sender")
        if text:
            clean["sender"] = text
    message_type = raw.get("message_type")
    if message_type not in (None, ""):
        text = _clean_text(message_type, 32, "message_type")
        if text:
            clean["message_type"] = text
    for key in ("time_from", "time_to"):
        value = raw.get(key)
        if value in (None, ""):
            continue
        text = _clean_text(value, 5, key)
        if not _TIME_RE.fullmatch(text):
            raise RuleError(f"{key} 必须是 HH:MM（00:00–23:59）")
        clean[key] = text
    if not clean:
        raise RuleError("至少需要 1 个条件（平台/关键词/发送人/类型/时段）")
    return clean


def clean_actions(raw) -> dict:
    """校验并归一化动作：tag 打标 / todo 待办 / notify 通知 / star 星标；至少 1 个生效。"""
    if not isinstance(raw, dict):
        raise RuleError("actions 必须是 JSON 对象")
    unknown = sorted(set(raw) - set(RULE_ACTION_KEYS))
    if unknown:
        raise RuleError(f"actions 不支持字段: {', '.join(unknown)}")
    clean: dict = {}
    tag = raw.get("tag")
    if tag not in (None, ""):
        text = _clean_text(tag, MAX_TAG_LEN, "tag")
        if text:
            clean["tag"] = text
    for key in ("todo", "notify", "star"):
        value = raw.get(key)
        if value in (None, False):
            continue
        if not isinstance(value, bool):
            raise RuleError(f"{key} 必须是布尔值")
        clean[key] = True
    if not clean:
        raise RuleError("至少需要 1 个动作（打标/待办/通知/星标）")
    return clean


def _minutes(hhmm: str) -> int:
    hour, minute = hhmm.split(":")
    return int(hour) * 60 + int(minute)


def _occurred_local(value: str):
    """解析 occurred_at 并返回其自身时区的 (hour, minute)；无时区按 UTC。非法返回 None。"""
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return dt.hour, dt.minute


def message_matches(message: dict, conditions: dict) -> bool:
    """消息是否满足条件集（全部给出条件均满足才算命中）。"""
    if conditions.get("platform") and message.get("platform") != conditions["platform"]:
        return False
    text = ((message.get("content") or {}).get("text") or "")
    keyword = conditions.get("keyword")
    if keyword and keyword.lower() not in str(text).lower():
        return False
    sender = ((message.get("sender") or {}).get("display_name") or "")
    if conditions.get("sender") and conditions["sender"].lower() not in str(sender).lower():
        return False
    if conditions.get("message_type") and message.get("message_type") != conditions["message_type"]:
        return False
    time_from, time_to = conditions.get("time_from"), conditions.get("time_to")
    if time_from or time_to:
        local = _occurred_local(message.get("occurred_at"))
        if local is None:
            return False
        minutes = local[0] * 60 + local[1]
        start = _minutes(time_from) if time_from else None
        end = _minutes(time_to) if time_to else None
        if start is not None and end is not None and start > end:
            # 跨零点时段（如 22:00–06:00）：>= start 或 <= end
            if not (minutes >= start or minutes <= end):
                return False
        else:
            if start is not None and minutes < start:
                return False
            if end is not None and minutes > end:
                return False
    return True


def message_view(message: dict) -> dict:
    text = ((message.get("content") or {}).get("text") or "")
    return {
        "message_id": int(message["message_id"]),
        "platform": message.get("platform") or "",
        "sender_name": ((message.get("sender") or {}).get("display_name") or ""),
        "message_type": message.get("message_type") or "",
        "occurred_at": message.get("occurred_at") or "",
        "content_excerpt": text[:60],
    }


def clear_rules(conn, lock=None) -> int:
    """清空规则三表（演示库 reset 用）。返回清掉的规则数。"""
    guard = lock if lock is not None else threading.RLock()
    with guard:
        conn.executescript(_MYSQL_SCHEMA if conn.is_mysql else _SQLITE_SCHEMA)
        count = len(conn.execute("SELECT id FROM rules").fetchall())
        for table in ("rule_marks", "rule_hits", "rules"):
            conn.execute(f"DELETE FROM {table}")
        conn.commit()
    return count


class RuleStore:
    """规则定义、预览、执行、命中计数与内部标记（不改消息状态机）。"""

    def __init__(self, repo):
        self.repo = repo
        self.conn = repo.store.conn
        self.lock = getattr(repo, "lock", None) or threading.RLock()
        with self.lock:
            self.conn.executescript(_MYSQL_SCHEMA if self.conn.is_mysql else _SQLITE_SCHEMA)
            self.conn.commit()

    # --- 读取/序列化 ------------------------------------------------------
    def _row(self, rule_id: int):
        with self.lock:
            return self.conn.execute("SELECT * FROM rules WHERE id = ?", (int(rule_id),)).fetchone()

    def _hit_count(self, rule_id: int) -> int:
        row = self.conn.execute(
            "SELECT COUNT(*) AS n FROM rule_hits WHERE rule_id = ?", (int(rule_id),)
        ).fetchone()
        return int(row["n"] or 0)

    def _public(self, row) -> dict:
        return {
            "rule_id": int(row["id"]),
            "name": row["name"],
            "enabled": bool(row["enabled"]),
            "conditions": json.loads(row["conditions_json"] or "{}"),
            "actions": json.loads(row["actions_json"] or "{}"),
            "hit_count": self._hit_count(int(row["id"])),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "created_by": row["created_by"],
            "updated_by": row["updated_by"],
        }

    def list(self) -> dict:
        with self.lock:
            rows = self.conn.execute("SELECT * FROM rules ORDER BY id").fetchall()
            items = [self._public(row) for row in rows]
        return {"items": items, "total": len(items)}

    def get(self, rule_id: int) -> dict:
        row = self._row(rule_id)
        if row is None:
            raise RuleNotFound(f"规则不存在: {rule_id}")
        return self._public(row)

    # --- 写入 -------------------------------------------------------------
    def create(self, payload: dict, actor: str = "") -> dict:
        name = _clean_text(payload.get("name"), MAX_NAME_LEN, "name")
        if not name:
            raise RuleError("name 不能为空")
        conditions = clean_conditions(payload.get("conditions"))
        actions = clean_actions(payload.get("actions"))
        enabled = payload.get("enabled", True)
        if not isinstance(enabled, bool):
            raise RuleError("enabled 必须是布尔值")
        now = _now_iso()
        with self.lock:
            cursor = self.conn.execute(
                "INSERT INTO rules (name, enabled, conditions_json, actions_json, created_at, updated_at, "
                "created_by, updated_by) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (name, int(enabled), json.dumps(conditions, ensure_ascii=False),
                 json.dumps(actions, ensure_ascii=False), now, now,
                 str(actor or "")[:64], str(actor or "")[:64]),
            )
            self.conn.commit()
            rule_id = int(cursor.lastrowid)
        return self.get(rule_id)

    def update(self, rule_id: int, payload: dict, actor: str = "") -> dict:
        row = self._row(rule_id)
        if row is None:
            raise RuleNotFound(f"规则不存在: {rule_id}")
        unknown = sorted(set(payload) - {"name", "conditions", "actions", "enabled"})
        if unknown:
            raise RuleError(f"不支持字段: {', '.join(unknown)}")
        if not payload:
            raise RuleError("至少提供一个要更新的字段")
        name = row["name"]
        conditions_json = row["conditions_json"]
        actions_json = row["actions_json"]
        enabled = int(row["enabled"])
        if "name" in payload:
            name = _clean_text(payload["name"], MAX_NAME_LEN, "name")
            if not name:
                raise RuleError("name 不能为空")
        if "conditions" in payload:
            conditions_json = json.dumps(clean_conditions(payload["conditions"]), ensure_ascii=False)
        if "actions" in payload:
            actions_json = json.dumps(clean_actions(payload["actions"]), ensure_ascii=False)
        if "enabled" in payload:
            if not isinstance(payload["enabled"], bool):
                raise RuleError("enabled 必须是布尔值")
            enabled = int(payload["enabled"])
        with self.lock:
            self.conn.execute(
                "UPDATE rules SET name = ?, enabled = ?, conditions_json = ?, actions_json = ?, "
                "updated_at = ?, updated_by = ? WHERE id = ?",
                (name, enabled, conditions_json, actions_json, _now_iso(),
                 str(actor or "")[:64], int(rule_id)),
            )
            self.conn.commit()
        return self.get(rule_id)

    # --- 评估 -------------------------------------------------------------
    def _messages(self) -> list[dict]:
        with self.lock:
            rows = self.conn.execute("SELECT id FROM messages ORDER BY id").fetchall()
            return [self.repo.get_message(int(row["id"])) for row in rows]

    def _matches(self, rule: dict) -> list[dict]:
        messages = self._messages()
        return [message for message in messages if message_matches(message, rule["conditions"])]

    def preview(self, rule_id: int) -> dict:
        """只读预览：按当前消息实算命中；不写任何表。"""
        rule = self.get(rule_id)
        matched = self._matches(rule)
        return {
            "rule_id": rule["rule_id"],
            "rule_name": rule["name"],
            "enabled": rule["enabled"],
            "conditions": rule["conditions"],
            "actions": rule["actions"],
            "matched_count": len(matched),
            "matches": [message_view(message) for message in matched[:PREVIEW_LIMIT]],
        }

    def run(self, rule_id: int, actor: str = "") -> dict:
        """执行规则：对匹配消息写 rule_hits（幂等）+ rule_marks 内部标记；不改消息状态。"""
        rule = self.get(rule_id)
        matched = self._matches(rule)
        actions_json = json.dumps(rule["actions"], ensure_ascii=False)
        now = _now_iso()
        new_hits = 0
        with self.lock:
            for message in matched:
                message_id = int(message["message_id"])
                hit = self.conn.execute(
                    "SELECT id FROM rule_hits WHERE rule_id = ? AND message_id = ?",
                    (rule_id, message_id),
                ).fetchone()
                if hit is None:
                    self.conn.execute(
                        "INSERT INTO rule_hits (rule_id, message_id, actions_json, created_at) VALUES (?, ?, ?, ?)",
                        (rule_id, message_id, actions_json, now),
                    )
                    new_hits += 1
                mark = self.conn.execute(
                    "SELECT id FROM rule_marks WHERE rule_id = ? AND message_id = ?",
                    (rule_id, message_id),
                ).fetchone()
                if mark is None:
                    self.conn.execute(
                        "INSERT INTO rule_marks (rule_id, message_id, tag, starred, todo, notify, created_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (rule_id, message_id, rule["actions"].get("tag"),
                         int(bool(rule["actions"].get("star"))), int(bool(rule["actions"].get("todo"))),
                         int(bool(rule["actions"].get("notify"))), now),
                    )
                else:
                    self.conn.execute(
                        "UPDATE rule_marks SET tag = ?, starred = ?, todo = ?, notify = ?, created_at = ? WHERE id = ?",
                        (rule["actions"].get("tag"), int(bool(rule["actions"].get("star"))),
                         int(bool(rule["actions"].get("todo"))), int(bool(rule["actions"].get("notify"))), now,
                         int(mark["id"])),
                    )
            self.conn.commit()
            hit_count = self._hit_count(rule_id)
        return {
            "rule_id": rule_id,
            "rule_name": rule["name"],
            "matched": len(matched),
            "new_hits": new_hits,
            "hit_count": hit_count,
            "applied": len(matched),
        }

    # --- 内部标记 ---------------------------------------------------------
    def marks(self) -> dict:
        with self.lock:
            rows = self.conn.execute(
                "SELECT m.*, r.name AS rule_name FROM rule_marks m JOIN rules r ON r.id = m.rule_id "
                "ORDER BY m.id DESC"
            ).fetchall()
        items = [{
            "message_id": int(row["message_id"]),
            "rule_id": int(row["rule_id"]),
            "rule_name": row["rule_name"],
            "tag": row["tag"],
            "starred": bool(row["starred"]),
            "todo": bool(row["todo"]),
            "notify": bool(row["notify"]),
            "created_at": row["created_at"],
        } for row in rows]
        return {"items": items, "total": len(items)}


__all__ = [
    "PREVIEW_LIMIT", "RULE_ACTION_KEYS", "RULE_CONDITION_KEYS", "RuleError", "RuleNotFound",
    "RuleStore", "clean_actions", "clean_conditions", "clear_rules", "message_matches",
    "message_view",
]
