"""PROD-01 平台回执主动查询通道（只读查询，不发送）。

``make_query(repo, adapters)`` 返回 ``FeedbackTracker.query`` 回调：
- 从出站消息 ``content_json`` 读取 ``receipt_key``（outbox 结构化留存：
  钉钉 processQueryKey / 飞书出站 message_id）；
- 钉钉 readStatus（24h 窗口）/ 飞书 read_users（7d 窗口）判定 READ；
- 成功返回回执（ok / client_request_id / platform_message_id / evidence），
  由 ``confirm_ack`` 推进 replied→confirmed 并留存平台证据字段；
- 缺键 / 缺通道 / 查询失败 / 无权限 / 未读一律返回 None（降级），
  补偿器登记 ``receipt_timeout`` 保持可见，不阻断主闭环、不伪造回执。

离线单测见 tests/test_receipt_query.py；真机实测须 Owner 另行批准真实发送，
可用性实测报告见 docs/design/receipt-query-availability.md。
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone

logger = logging.getLogger("runtime.receipt_query")


def _content(message: dict) -> dict:
    content = message.get("content")
    if isinstance(content, dict):
        return content
    for key in ("payload_json", "content_json"):
        raw = message.get(key)
        if isinstance(raw, str) and raw.strip():
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if isinstance(parsed, dict):
                inner = parsed.get("content")
                if isinstance(inner, dict):
                    return inner
                return parsed
        elif isinstance(raw, dict):
            inner = raw.get("content")
            return inner if isinstance(inner, dict) else raw
    return {}


def _is_read(platform: str, result: dict) -> bool:
    body = (result or {}).get("response") or {}
    if platform == "dingtalk":
        if body.get("sendStatus") not in (None, "SUCCESS"):
            return False
        return any(
            item.get("readStatus") == "READ"
            for item in body.get("messageReadInfoList") or []
        )
    if platform == "feishu":
        return bool((body.get("data") or {}).get("items"))
    return False


def _client_request_id(repo, message_id: int) -> str | None:
    """幂等键权威来源为 outbox_events.client_request_id 列（与回复登记同源）。"""
    conn = getattr(repo, "store", repo).conn
    row = conn.execute(
        "SELECT client_request_id FROM outbox_events WHERE message_id = ? ORDER BY id DESC LIMIT 1",
        (message_id,),
    ).fetchone()
    return row["client_request_id"] if row else None


def make_query(repo, adapters: dict):
    """构造回执查询回调；任何失败降级为 None，绝不抛断补偿循环。"""

    def query(message_id: int):
        try:
            message = repo.get_message(message_id)
        except KeyError:
            return None
        platform = message.get("platform")
        adapter = adapters.get(platform)
        receipt_key = _content(message).get("receipt_key")
        client_request_id = _client_request_id(repo, message_id)
        if adapter is None or not receipt_key or not client_request_id:
            return None  # 降级：缺通道/缺键/缺幂等键，由补偿器登记 receipt_timeout
        try:
            result = adapter.query_receipt(receipt_key)
        except Exception as exc:  # noqa: BLE001 - 查询失败按无回执降级，不阻断主闭环
            logger.warning("回执查询失败 message_id=%s: %s", message_id, exc)
            return None
        if not isinstance(result, dict) or not result.get("ok") or not _is_read(platform, result):
            return None
        return {
            "ok": True,
            "client_request_id": client_request_id,
            "platform_message_id": receipt_key,
            "evidence": {
                "platform": platform,
                "receipt_key": receipt_key,
                "probed_at": datetime.now(timezone.utc).isoformat(),
                "response": result.get("response"),
            },
        }

    return query