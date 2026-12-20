"""PROD-24 问消息：自然语言检索问答（ADR-0012）。

- 自然语言问题 → 结构化筛选（platform / status / date_from / date_to / keyword），复用既有 F-01 服务端搜索
  （``RuntimeRepo.list_messages`` 的 platform/status/q/date_from/date_to），不新增检索路由与数据表；
- 对命中结果做**只读**摘要回答：复用 PROD-06 的注册表/模型通道/预算与四类降级；
  成功 ``answer.source="ai"``；任何降级 → ``source="rule"``、``search_mode="keyword_fallback"``：
  丢弃平台/状态/日期条件，改用**关键词检索**（仅 q=keyword）并给出规则式回答；
- 每条结论附 ``message_id``（``conclusions[].message_id``）并可跳回原文（``references[].message_id``）；
- 只读：不写消息/outbox/审计/ai_calls，不改 status/version；沿用既有会话权限（/api/v1 下自动 401 未登录）。
"""

from __future__ import annotations

import re
import time
from datetime import datetime, timedelta, timezone

from .ai.registry import MODELS

MAX_QUESTION_LEN = 200
MAX_REFERENCES = 10
MAX_CONCLUSIONS = 5
MAX_EXCERPT = 60

PLATFORM_TERMS = (("飞书", "feishu"), ("feishu", "feishu"), ("钉钉", "dingtalk"), ("dingtalk", "dingtalk"))
# 顺序：长词在前，避免「已回复」被「回复」抢先命中。
STATUS_TERMS = (
    ("发送失败", "send_failed"), ("已回复", "replied"), ("待回执", "replied"), ("已确认", "confirmed"),
    ("已办结", "confirmed"), ("已处理", "processed"), ("回复中", "replying"), ("待处理", "stored"),
    ("未处理", "stored"), ("已入库", "stored"), ("已忽略", "ignored"), ("解析失败", "parse_failed"),
    ("死信", "dead"), ("失败", "send_failed"), ("忽略", "ignored"),
)
STATUS_LABELS = {
    "received": "已接收", "stored": "待处理", "displayed": "待处理", "processed": "已处理",
    "replying": "回复中", "replied": "已回复", "confirmed": "已确认", "send_failed": "发送失败",
    "dead": "死信", "parse_failed": "解析失败", "ignored": "已忽略",
}
_STOP_PHRASES = sorted({
    "请问", "帮我", "查一下", "查一查", "找一下", "找一找", "想知道", "有没有", "有哪些", "哪些消息", "哪些",
    "关于", "有关", "相关", "以及", "一下", "所有", "全部", "列出", "清单", "列表", "消息", "记录", "内容",
    "情况", "需要", "可以", "能不能", "请帮", "给我", "告诉", "什么", "怎么", "如何", "多少", "几条", "哪些",
    "请", "我", "想看", "想", "看", "查", "找", "的", "了", "吗", "呢", "吧", "里", "中", "和", "与", "及", "或",
}, key=len, reverse=True)
_TIME_SPECIFIC = ("今天", "今日", "昨天", "昨日", "最近一周", "最近 7 天", "最近7天", "最近七天", "本周", "这周")
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
_RANGE_RE = re.compile(r"(\d{4}-\d{2}-\d{2})\s*(?:到|至|~|—|-{2})\s*(\d{4}-\d{2}-\d{2})")
_RECENT_DAYS_RE = re.compile(r"最近\s*(\d+)\s*天")


class AskError(ValueError):
    """提问参数非法（API 映射 422）。"""


def _now(now=None) -> datetime:
    base = now if now is not None else datetime.now(timezone.utc)
    if base.tzinfo is None:
        base = base.replace(tzinfo=timezone.utc)
    return base.astimezone(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _parse_date(text: str):
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return None


def detect_platform(question: str):
    lower = question.lower()
    for term, platform in PLATFORM_TERMS:
        if term.lower() in lower:
            return platform
    return None


def detect_status(question: str):
    for term, status in STATUS_TERMS:
        if term in question:
            return status
    return None


def detect_dates(question: str, today):
    """返回 (date_from, date_to, 被识别的时间短语列表)。日期为 YYYY-MM-DD 字符串（与 occurred_at 前 10 位比较）。"""
    phrases: list[str] = []
    match = _RANGE_RE.search(question)
    if match:
        start, end = _parse_date(match.group(1)), _parse_date(match.group(2))
        if start and end:
            phrases.append(match.group(0))
            return start.isoformat(), end.isoformat(), phrases
    match = _DATE_RE.search(question)
    if match:
        day = _parse_date(match.group(0))
        if day:
            phrases.append(match.group(0))
            return day.isoformat(), day.isoformat(), phrases
    match = _RECENT_DAYS_RE.search(question)
    if match:
        days = max(1, min(365, int(match.group(1))))
        phrases.append(match.group(0))
        start = today - timedelta(days=days - 1)
        return start.isoformat(), today.isoformat(), phrases
    if "最近一周" in question or "最近7天" in question or "最近七天" in question or "最近 7 天" in question:
        for word in ("最近一周", "最近 7 天", "最近7天", "最近七天"):
            if word in question:
                phrases.append(word)
                break
        return (today - timedelta(days=6)).isoformat(), today.isoformat(), phrases
    if "今天" in question or "今日" in question:
        phrases.append("今天" if "今天" in question else "今日")
        return today.isoformat(), today.isoformat(), phrases
    if "昨天" in question or "昨日" in question:
        phrases.append("昨天" if "昨天" in question else "昨日")
        day = today - timedelta(days=1)
        return day.isoformat(), day.isoformat(), phrases
    if "本周" in question or "这周" in question:
        phrases.append("本周" if "本周" in question else "这周")
        return (today - timedelta(days=today.weekday())).isoformat(), today.isoformat(), phrases
    return None, None, phrases


def extract_keywords(question: str, removed: list[str]) -> list[str]:
    """去除时间/平台/状态/疑问停用词后的剩余片段（长度 ≥2），按出现顺序去重。"""
    cleaned = question
    for phrase in sorted(set(removed), key=len, reverse=True):
        if phrase:
            cleaned = cleaned.replace(phrase, " ")
    for phrase in _STOP_PHRASES:
        cleaned = cleaned.replace(phrase, " ")
    tokens = re.split(r"[\s,，。？?！!、;；:：\"'“”‘’（）()\[\]【】<>《》]+", cleaned)
    seen: list[str] = []
    for token in tokens:
        token = token.strip()
        if len(token) >= 2 and token not in seen:
            seen.append(token)
    return seen


def parse_question(question: str, today=None) -> dict:
    """自然语言 → 结构化筛选（规则式、确定性）：platform/status/date_from/date_to/keyword/keywords。"""
    text = str(question or "").strip()
    day = today or _now().date()
    platform = detect_platform(text)
    status = detect_status(text)
    date_from, date_to, date_phrases = detect_dates(text, day)
    removed = list(date_phrases)
    if platform:
        removed += [term for term, value in PLATFORM_TERMS if value == platform and term.lower() in text.lower()]
    if status:
        removed += [term for term, value in STATUS_TERMS if value == status and term in text]
    keywords = extract_keywords(text, removed)
    keyword = sorted(keywords, key=len, reverse=True)[0] if keywords else None
    return {
        "platform": platform,
        "status": status,
        "date_from": date_from,
        "date_to": date_to,
        "keyword": keyword,
        "keywords": keywords,
    }


def _like_terms(filters: dict) -> dict:
    return {
        "platform": filters.get("platform") or None,
        "status": filters.get("status") or None,
        "date_from": filters.get("date_from") or None,
        "date_to": filters.get("date_to") or None,
        "q": filters.get("keyword") or None,
    }


def search_messages(repo, filters: dict, limit: int = MAX_REFERENCES) -> dict:
    """复用 F-01 服务端搜索（repo.list_messages）——只读。"""
    return repo.list_messages(limit=limit, **_like_terms(filters))


def describe_filters(filters: dict) -> str:
    parts = []
    if filters.get("platform"):
        parts.append("平台=" + ("飞书" if filters["platform"] == "feishu" else "钉钉"))
    if filters.get("status"):
        parts.append("状态=" + STATUS_LABELS.get(filters["status"], filters["status"]))
    if filters.get("date_from") or filters.get("date_to"):
        parts.append(f"日期 {filters.get('date_from') or '…'}~{filters.get('date_to') or '…'}")
    if filters.get("keyword"):
        parts.append(f"关键词「{filters['keyword']}」")
    return "、".join(parts) or "无条件"


def rule_answer(filters: dict, matched: int, items: list[dict], degraded: bool = False) -> str:
    prefix = "模型不可用，已退化为关键词搜索。" if degraded else ""
    if matched == 0:
        return prefix + "没有找到符合条件的消息。可以换一个关键词，或去掉平台 / 状态 / 时间条件再试。"
    top = "；".join(
        f"#{item['message_id']} {(item.get('content_text') or '')[:24]}"
        for item in items[:MAX_CONCLUSIONS]
    )
    return f"{prefix}按{describe_filters(filters)}检索到 {matched} 条消息，前 {min(len(items), MAX_CONCLUSIONS)} 条要点：{top}。"


def answer_prompt(question: str, filters: dict, matched: int, items: list[dict]) -> str:
    lines = [
        f"问：{question}",
        f"条件：{describe_filters(filters)}；命中 {matched} 条",
    ]
    for item in items[:5]:
        lines.append(
            f"#{item['message_id']} [{item.get('platform')}/{item.get('status')}] "
            f"{(item.get('sender_name') or '未知')}: {(item.get('content_text') or '')[:60]}"
        )
    lines.append("请依据以上命中消息用不超过 120 字回答，引用时写 #message_id。")
    return "\n".join(lines)


def _reference(item: dict) -> dict:
    return {
        "message_id": int(item["message_id"]),
        "platform": item.get("platform") or "",
        "sender_name": item.get("sender_name") or "",
        "status": item.get("status") or "",
        "occurred_at": item.get("occurred_at") or "",
        "content_excerpt": (item.get("content_text") or "")[:MAX_EXCERPT],
    }


class AskService:
    """问消息：解析 → 检索 → 摘要（AI/降级关键词）→ conclusions + references（每条带 message_id）。"""

    def __init__(self, repo, ai):
        self.repo = repo
        self.ai = ai

    def _answer(self, question: str, filters: dict, matched: int, items: list[dict]) -> dict:
        registry = self.ai.registry
        model_id = registry.resolve("summary")
        provider = MODELS[model_id]["provider"]
        if matched == 0:
            # 没有命中可摘要的内容：直接给规则式引导，不调用模型、不消耗预算（不算降级）。
            return {
                "text": rule_answer(filters, 0, [], degraded=False),
                "source": "rule", "degraded": False, "error_kind": "",
                "provider": provider, "model": model_id, "latency_ms": 0,
            }
        started = time.monotonic()
        degraded, error_kind, text = False, "", ""
        if registry.budget_exceeded():
            degraded, error_kind = True, "budget_exceeded"
        elif not registry.key_present(provider):
            degraded, error_kind = True, "missing_key"
        else:
            try:
                text = str(self.ai.client(
                    model_id, {"content": {"text": answer_prompt(question, filters, matched, items)}}
                ) or "").strip()
            except TimeoutError:
                degraded, error_kind = True, "timeout"
            except KeyError:
                degraded, error_kind = True, "missing_key"
            except Exception:  # noqa: BLE001 - 供应商异常降级为规则式 + 关键词搜索，不阻断
                degraded, error_kind = True, "provider_error"
            if not degraded and not text:
                degraded, error_kind = True, "provider_error"
        latency_ms = int((time.monotonic() - started) * 1000)
        registry.consume()
        if degraded:
            text = rule_answer(filters, matched, items, degraded=True)
        return {
            "text": text[:800],
            "source": "rule" if degraded else "ai",
            "degraded": degraded,
            "error_kind": error_kind,
            "provider": provider,
            "model": model_id,
            "latency_ms": latency_ms,
        }

    def ask(self, question, now=None) -> dict:
        if not isinstance(question, str):
            raise AskError("question 必须是字符串")
        text = question.strip()
        if not text:
            raise AskError("question 不能为空")
        if len(text) > MAX_QUESTION_LEN:
            raise AskError(f"question 不能超过 {MAX_QUESTION_LEN} 字")
        today = _now(now).date()
        parsed = parse_question(text, today=today)
        filters = {key: parsed.get(key) for key in ("platform", "status", "date_from", "date_to", "keyword")}
        structured = any(filters[key] for key in ("platform", "status", "date_from", "date_to"))
        mode = "structured" if structured else "keyword"
        page = search_messages(self.repo, filters)
        matched = int(page.get("total") or 0)
        items = list(page.get("items") or [])
        answer = self._answer(text, filters, matched, items)
        filters_used = dict(filters)
        if answer["degraded"]:
            # 模型不可用：退化为关键词搜索——丢弃平台/状态/日期条件，只用关键词重新检索。
            mode = "keyword_fallback"
            filters_used = {"platform": None, "status": None, "date_from": None, "date_to": None,
                            "keyword": filters["keyword"]}
            page = search_messages(self.repo, filters_used)
            matched = int(page.get("total") or 0)
            items = list(page.get("items") or [])
            answer["text"] = rule_answer(filters_used, matched, items, degraded=True)
        references = [_reference(item) for item in items[:MAX_REFERENCES]]
        conclusions = [
            {"message_id": ref["message_id"], "text": ref["content_excerpt"]}
            for ref in references[:MAX_CONCLUSIONS]
        ]
        return {
            "question": text,
            "filters": filters,
            "filters_used": filters_used,
            "search_mode": mode,
            "matched": matched,
            "answer": answer,
            "conclusions": conclusions,
            "references": references,
            "created_at": _iso(_now(now)),
        }


__all__ = [
    "AskError", "AskService", "MAX_CONCLUSIONS", "MAX_QUESTION_LEN", "MAX_REFERENCES",
    "answer_prompt", "describe_filters", "detect_dates", "detect_platform", "detect_status",
    "extract_keywords", "parse_question", "rule_answer", "search_messages",
]
