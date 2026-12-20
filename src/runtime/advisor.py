"""PROD-20 AI 值班参谋（处置建议卡，ADR-0008）。

选中一条消息 → 生成一张「处置建议卡」：

- 规则侧（source=rule）：分类 category、紧急度 urgency、建议动作 suggested_actions、
  可一键填入回复框的 reply_draft、可转为待办备注的 todo_items；每条都带 ``message_id`` 回链。
- 模型侧（source=ai）：研判 analysis 尝试走 PROD-06 的模型通道；沿用 PROD-06 的四类降级
  （budget_exceeded / missing_key / timeout / provider_error），降级时退回规则式研判。

红线：只读消息，不改 status / version，不发送、不确认、不写 outbox；「采纳」只记录
``adopted_draft`` / ``adopted_todo``，发送仍由用户手动走既有 ``/reply`` 幂等与状态机。
采纳率 = 至少采纳过一项（draft/todo）的建议卡数 ÷ 生成总数，由 ``advice_cards`` 表实算。
"""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timezone

from .ai.registry import MODELS

URGENCY_LABELS = {"high": "高", "medium": "中", "low": "低"}
ADOPT_KINDS = ("draft", "todo")

CATEGORY_RULES = (
    ("财务报销", ("报销", "发票", "付款", "费用", "打款", "对账", "开票")),
    ("账号权限", ("账号", "权限", "登录", "密码", "开通", "角色", "冻结")),
    ("故障报修", ("故障", "报错", "异常", "无法", "报修", "坏了", "断网", "崩溃", "错误码", "过期")),
    ("客户咨询", ("咨询", "客户", "回访", "合同", "报价", "演示", "方案", "确认")),
)
DEFAULT_CATEGORY = "其他"
URGENT_WORDS = ("紧急", "立刻", "马上", "立即", "今天", "尽快", "严重", "中断", "投诉", "过期", "下班前", "必须", "!")
SOON_WORDS = ("明天", "本周", "这几天", "需要", "麻烦", "稍后", "下午")

CATEGORY_ACTIONS = {
    "财务报销": "按报销流程核对单据与金额，必要时转财务复核",
    "账号权限": "核对账号与角色清单，按最小权限原则开通或调整",
    "故障报修": "复现故障并记录错误码，联系对应负责人排查",
    "客户咨询": "确认客户问题与期望回复时间，整理答复要点",
    "其他": "确认消息诉求并转交对应负责人",
}
URGENCY_ACTIONS = {
    "high": "立即跟进：30 分钟内给出首次回应并同步进展",
    "medium": "今日内跟进并把预计处理时间告诉对方",
    "low": "按常规节奏跟进，处理后标记已处理",
}
URGENCY_DEADLINE = {"high": "30 分钟内", "medium": "今天内", "low": "稍后"}

_SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS advice_cards (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  message_id INTEGER NOT NULL,
  created_at TEXT NOT NULL,
  source TEXT NOT NULL,
  degraded INTEGER NOT NULL,
  error_kind TEXT NOT NULL,
  provider TEXT NOT NULL,
  model TEXT NOT NULL,
  latency_ms INTEGER NOT NULL,
  category TEXT NOT NULL,
  urgency TEXT NOT NULL,
  analysis_text TEXT NOT NULL,
  actions_json TEXT NOT NULL,
  reply_draft TEXT NOT NULL,
  todo_json TEXT NOT NULL,
  adopted_draft INTEGER NOT NULL DEFAULT 0,
  adopted_todo INTEGER NOT NULL DEFAULT 0,
  adopted_at TEXT,
  adopted_by TEXT
);
CREATE INDEX IF NOT EXISTS idx_advice_message ON advice_cards (message_id, id);
"""

_MYSQL_SCHEMA = """
CREATE TABLE IF NOT EXISTS advice_cards (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  message_id BIGINT UNSIGNED NOT NULL,
  created_at VARCHAR(40) NOT NULL,
  source VARCHAR(16) NOT NULL,
  degraded TINYINT(1) NOT NULL,
  error_kind VARCHAR(32) NOT NULL,
  provider VARCHAR(64) NOT NULL,
  model VARCHAR(128) NOT NULL,
  latency_ms INT NOT NULL,
  category VARCHAR(32) NOT NULL,
  urgency VARCHAR(16) NOT NULL,
  analysis_text VARCHAR(1000) NOT NULL,
  actions_json TEXT NOT NULL,
  reply_draft VARCHAR(1000) NOT NULL,
  todo_json TEXT NOT NULL,
  adopted_draft TINYINT(1) NOT NULL DEFAULT 0,
  adopted_todo TINYINT(1) NOT NULL DEFAULT 0,
  adopted_at VARCHAR(40) NULL,
  adopted_by VARCHAR(64) NULL,
  PRIMARY KEY (id),
  KEY idx_advice_message (message_id, id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
"""


class AdviceError(ValueError):
    """建议请求参数非法（API 映射 422）。"""


class AdviceNotFound(KeyError):
    """建议不存在（API 映射 404）。"""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _excerpt(text: str, limit: int = 24) -> str:
    clean = " ".join(str(text or "").split())
    if len(clean) <= limit:
        return clean or "该消息"
    return clean[:limit] + "…"


def classify(text: str) -> str:
    """规则式分类：按关键词命中数取最高分（并列取先定义者），未命中归「其他」。"""
    content = str(text or "")
    best_category, best_score = DEFAULT_CATEGORY, 0
    for category, keywords in CATEGORY_RULES:
        score = sum(1 for word in keywords if word in content)
        if score > best_score:
            best_category, best_score = category, score
    return best_category


def urgency_of(text: str) -> tuple[str, str]:
    """规则式紧急度：紧急词 → high；时间词 → medium；否则 low。"""
    content = str(text or "")
    if any(word in content for word in URGENT_WORDS):
        return "high", URGENCY_LABELS["high"]
    if any(word in content for word in SOON_WORDS):
        return "medium", URGENCY_LABELS["medium"]
    return "low", URGENCY_LABELS["low"]


def build_rule_actions(category: str, urgency: str) -> list[str]:
    return [
        "先核对原文与附件，确认诉求、时限与影响范围",
        CATEGORY_ACTIONS.get(category, CATEGORY_ACTIONS[DEFAULT_CATEGORY]),
        URGENCY_ACTIONS.get(urgency, URGENCY_ACTIONS["low"]),
    ]


def build_rule_draft(message: dict, urgency: str) -> str:
    text = ((message.get("content") or {}).get("text") or "")
    excerpt = _excerpt(text, 24)
    deadline = URGENCY_DEADLINE.get(urgency, "稍后")
    return f"您好，已收到您关于「{excerpt}」的反馈，我们正在核实处理，会在{deadline}回复您。"


def build_rule_todo(message: dict, category: str, urgency: str) -> list[dict]:
    text = ((message.get("content") or {}).get("text") or "")
    return [{
        "message_id": int(message["message_id"]),
        "title": f"跟进（{category}·{URGENCY_LABELS.get(urgency, '低')}）：{_excerpt(text, 40)}",
        "source": "rule",
    }]


def rule_analysis(category: str, urgency: str) -> str:
    return (
        f"【规则式研判】按关键词归为「{category}」，紧急度「{URGENCY_LABELS.get(urgency, '低')}」；"
        "建议先回应对方，再按流程跟进并留痕。"
    )


def clear_advice_cards(conn, lock=None) -> int:
    """清空 advice_cards（演示库 reset 用：消息 id 会复用，旧建议不能挂到新消息上）。"""
    guard = lock if lock is not None else threading.RLock()
    with guard:
        conn.executescript(_MYSQL_SCHEMA if conn.is_mysql else _SQLITE_SCHEMA)
        count = len(conn.execute("SELECT id FROM advice_cards").fetchall())
        conn.execute("DELETE FROM advice_cards")
        conn.commit()
    return count


class AdvisorService:
    """AI 值班参谋：规则建议 + 研判模型调用 + 采纳记录/采纳率（不触碰消息状态机）。"""

    def __init__(self, repo, ai):
        self.repo = repo
        self.ai = ai
        with repo.lock:
            repo.store.conn.executescript(
                _MYSQL_SCHEMA if repo.store.conn.is_mysql else _SQLITE_SCHEMA
            )
            repo.store.conn.commit()

    # --- 生成 -------------------------------------------------------------
    def generate(self, message_id: int) -> dict:
        message = self.repo.get_message(message_id)  # KeyError -> 调用方映射 404
        text = ((message.get("content") or {}).get("text") or "")
        category = classify(text)
        urgency, urgency_label = urgency_of(text)
        registry = self.ai.registry
        model_id = registry.resolve("summary")
        provider = MODELS[model_id]["provider"]
        started = time.monotonic()
        degraded, error_kind, analysis_text = False, "", ""
        if registry.budget_exceeded():
            degraded, error_kind = True, "budget_exceeded"
        elif not registry.key_present(provider):
            degraded, error_kind = True, "missing_key"
        else:
            try:
                analysis_text = str(self.ai.client(model_id, message) or "").strip()
            except TimeoutError:
                degraded, error_kind = True, "timeout"
            except KeyError:
                degraded, error_kind = True, "missing_key"
            except Exception:  # noqa: BLE001 - 供应商异常一律降级，不阻断主闭环
                degraded, error_kind = True, "provider_error"
            if not degraded and not analysis_text:
                degraded, error_kind = True, "provider_error"
        if degraded:
            analysis_text = rule_analysis(category, urgency)
        latency_ms = int((time.monotonic() - started) * 1000)
        registry.consume()
        source = "rule" if degraded else "ai"
        mid = int(message["message_id"])
        actions = [
            {"message_id": mid, "text": item, "source": "rule"}
            for item in build_rule_actions(category, urgency)
        ]
        draft = build_rule_draft(message, urgency)
        todos = build_rule_todo(message, category, urgency)
        created_at = _now_iso()
        with self.repo.lock:
            cursor = self.repo.store.conn.execute(
                "INSERT INTO advice_cards (message_id, created_at, source, degraded, error_kind, "
                "provider, model, latency_ms, category, urgency, analysis_text, actions_json, "
                "reply_draft, todo_json, adopted_draft, adopted_todo, adopted_at, adopted_by) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, NULL, NULL)",
                (mid, created_at, source, int(degraded), error_kind, provider, model_id,
                 latency_ms, category, urgency, analysis_text,
                 json.dumps(actions, ensure_ascii=False), draft,
                 json.dumps(todos, ensure_ascii=False)),
            )
            self.repo.store.conn.commit()
            advice_id = int(cursor.lastrowid)
        card = self.get(advice_id)
        return card

    # --- 查询 -------------------------------------------------------------
    def _row(self, advice_id: int):
        with self.repo.lock:
            return self.repo.store.conn.execute(
                "SELECT * FROM advice_cards WHERE id = ?", (int(advice_id),)
            ).fetchone()

    def _public(self, row) -> dict:
        mid = int(row["message_id"])
        return {
            "advice_id": int(row["id"]),
            "message_id": mid,
            "created_at": row["created_at"],
            "source": row["source"],
            "degraded": bool(row["degraded"]),
            "error_kind": row["error_kind"],
            "provider": row["provider"],
            "model": row["model"],
            "latency_ms": int(row["latency_ms"]),
            "category": row["category"],
            "urgency": row["urgency"],
            "urgency_label": URGENCY_LABELS.get(row["urgency"], row["urgency"]),
            "analysis": {"message_id": mid, "text": row["analysis_text"], "source": row["source"]},
            "suggested_actions": json.loads(row["actions_json"] or "[]"),
            "reply_draft": {"message_id": mid, "text": row["reply_draft"], "source": "rule"},
            "todo_items": json.loads(row["todo_json"] or "[]"),
            "adopted_draft": bool(row["adopted_draft"]),
            "adopted_todo": bool(row["adopted_todo"]),
            "adopted_at": row["adopted_at"],
        }

    def get(self, advice_id: int) -> dict:
        row = self._row(advice_id)
        if row is None:
            raise AdviceNotFound(f"建议不存在: {advice_id}")
        return self._public(row)

    # --- 采纳 -------------------------------------------------------------
    def adopt(self, advice_id: int, kind, actor: str = "") -> dict:
        """记录人工采纳（draft=采纳草稿进入回复框 / todo=转为待办备注）；不改消息状态。"""
        kind = str(kind or "")
        if kind not in ADOPT_KINDS:
            raise AdviceError(f"kind 只能是 {', '.join(ADOPT_KINDS)}")
        if self._row(advice_id) is None:
            raise AdviceNotFound(f"建议不存在: {advice_id}")
        column = "adopted_draft" if kind == "draft" else "adopted_todo"
        with self.repo.lock:
            self.repo.store.conn.execute(
                f"UPDATE advice_cards SET {column} = 1, adopted_at = ?, adopted_by = ? WHERE id = ?",
                (_now_iso(), str(actor or "")[:64], int(advice_id)),
            )
            self.repo.store.conn.commit()
        return self.get(advice_id)

    # --- 采纳率 -----------------------------------------------------------
    def metrics(self) -> dict:
        with self.repo.lock:
            row = self.repo.store.conn.execute(
                "SELECT COUNT(*) AS generated, "
                "COALESCE(SUM(CASE WHEN adopted_draft = 1 OR adopted_todo = 1 THEN 1 ELSE 0 END), 0) AS adopted, "
                "COALESCE(SUM(adopted_draft), 0) AS draft_adopted, "
                "COALESCE(SUM(adopted_todo), 0) AS todo_adopted, "
                "COALESCE(SUM(CASE WHEN source = 'ai' THEN 1 ELSE 0 END), 0) AS ai_generated, "
                "COALESCE(SUM(CASE WHEN source = 'rule' THEN 1 ELSE 0 END), 0) AS rule_generated, "
                "COALESCE(SUM(CASE WHEN degraded = 1 THEN 1 ELSE 0 END), 0) AS degraded_generated "
                "FROM advice_cards"
            ).fetchone()
        generated = int(row["generated"])
        adopted = int(row["adopted"])
        return {
            "generated": generated,
            "adopted": adopted,
            "draft_adopted": int(row["draft_adopted"]),
            "todo_adopted": int(row["todo_adopted"]),
            "adoption_rate": (adopted / generated) if generated else 0.0,
            "ai_generated": int(row["ai_generated"]),
            "rule_generated": int(row["rule_generated"]),
            "degraded_generated": int(row["degraded_generated"]),
        }


__all__ = [
    "ADOPT_KINDS", "AdviceError", "AdviceNotFound", "AdvisorService", "URGENCY_LABELS",
    "build_rule_actions", "build_rule_draft", "build_rule_todo", "classify",
    "clear_advice_cards", "rule_analysis", "urgency_of",
]
