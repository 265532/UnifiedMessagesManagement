"""PROD-01 回执主动查询单测：成功/失败/无权限三分支 + 降级不阻断 + receipt_key 留存。

离线单测以假 Adapter/假响应驱动，不依赖真机；真机实测证据另行归档（须 Owner 批准真实发送）。
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.core.feedback import FeedbackTracker  # noqa: E402
from src.core.store import MessageStore  # noqa: E402
from src.runtime.repo import RuntimeRepo  # noqa: E402

UNIFIED = {
    "schema_version": "1.0",
    "platform": "dingtalk",
    "platform_event_id": "evt-prod01-1",
    "conversation": {"platform_conversation_id": "cid-prod01", "conversation_type": "direct", "title": "测试"},
    "sender": {"platform_user_id": "staff-prod01", "name": "测试用户"},
    "message_type": "text",
    "content": {"text": "回执查询测试"},
    "direction": "inbound",
    "status": "received",
    "version": 0,
    "occurred_at": "2026-12-14T10:00:00+00:00",
}


def seed_replied(store: MessageStore, client_request_id: str = "req-prod01-0001") -> int:
    received = store.insert_inbound(dict(UNIFIED))
    mid = received["message_id"]
    store.add_outbox_event(mid, client_request_id, {"text": "回执查询测试", "client_request_id": client_request_id})
    for source, target in (
        ("received", "stored"), ("stored", "displayed"), ("displayed", "processed"),
        ("processed", "replying"), ("replying", "replied"),
    ):
        current = store.get_message(mid)
        store.update_status(mid, source, target, current["version"], "test", "单测推进")
    return mid


def set_receipt_key(store: MessageStore, mid: int, key: str | None) -> None:
    payload = store.get_message(mid)
    content = payload.get("content") or {}
    if key is None:
        content.pop("receipt_key", None)
    else:
        content["receipt_key"] = key
    payload["content"] = content
    payload.pop("message_id", None)
    store.conn.execute(
        "UPDATE messages SET payload_json=? WHERE id=?",
        (json.dumps(payload, ensure_ascii=False), mid),
    )
    store.conn.commit()


class FakeAdapter:
    def __init__(self, response=None, error=None):
        self.response = response or {}
        self.error = error
        self.calls = []

    def query_receipt(self, receipt_key, **kwargs):
        self.calls.append(receipt_key)
        if self.error:
            raise self.error
        return self.response


READ_RESPONSE = {
    "ok": True,
    "response": {
        "sendStatus": "SUCCESS",
        "messageReadInfoList": [{"userId": "staff-prod01", "readStatus": "READ"}],
        "http_status": 200,
    },
}
UNREAD_RESPONSE = {
    "ok": True,
    "response": {
        "sendStatus": "SUCCESS",
        "messageReadInfoList": [{"userId": "staff-prod01", "readStatus": "UNREAD"}],
        "http_status": 200,
    },
}
PERMISSION_RESPONSE = {"ok": False, "response": {"code": "Forbidden.AccessDenied", "http_status": 403}}
FAIL_RESPONSE = {"ok": False, "response": {"code": "InternalError", "http_status": 500}}


class TestReceiptQueryBranches(unittest.TestCase):
    def setUp(self):
        self.store = MessageStore(":memory:")
        self.mid = seed_replied(self.store)
        set_receipt_key(self.store, self.mid, "pqk-prod01")

    def tearDown(self):
        self.store.close()

    def test_success_returns_receipt_with_client_request_id(self):
        from src.runtime.receipt_query import make_query
        adapter = FakeAdapter(response=READ_RESPONSE)
        query = make_query(self.store, {"dingtalk": adapter})
        receipt = query(self.mid)
        self.assertIsNotNone(receipt)
        self.assertTrue(receipt["ok"])
        self.assertEqual(receipt["client_request_id"], "req-prod01-0001")
        self.assertEqual(receipt["platform_message_id"], "pqk-prod01")
        self.assertIn("evidence", receipt)
        self.assertEqual(adapter.calls, ["pqk-prod01"])

    def test_success_drives_confirmed_with_platform_evidence(self):
        from src.runtime.receipt_query import make_query
        adapter = FakeAdapter(response=READ_RESPONSE)
        future = datetime.now(timezone.utc) + timedelta(hours=2)
        tracker = FeedbackTracker(self.store, timeout_seconds=60,
                                  query=make_query(self.store, {"dingtalk": adapter}),
                                  now=lambda: future)
        report = tracker.compensate_timeout(statuses=("replied",))
        self.assertIn(self.mid, report["confirmed"])
        self.assertEqual(self.store.get_message(self.mid)["status"], "confirmed")
        kinds = [r["kind"] for r in self.store.conn.execute(
            "SELECT kind FROM feedback_events WHERE message_id=?", (self.mid,))]
        self.assertIn("receipt_confirmed", kinds)

    def test_fail_degrade_keeps_replied_and_visible(self):
        from src.runtime.receipt_query import make_query
        adapter = FakeAdapter(response=FAIL_RESPONSE)
        future = datetime.now(timezone.utc) + timedelta(hours=2)
        tracker = FeedbackTracker(self.store, timeout_seconds=60,
                                  query=make_query(self.store, {"dingtalk": adapter}),
                                  now=lambda: future)
        report = tracker.compensate_timeout(statuses=("replied",))
        self.assertNotIn(self.mid, report["confirmed"])
        self.assertIn(self.mid, report["receipt_timeouts"])
        # 降级不阻断：状态保持 replied，超时登记可见，不伪造 confirmed
        self.assertEqual(self.store.get_message(self.mid)["status"], "replied")

    def test_permission_denied_degrade_keeps_replied(self):
        from src.runtime.receipt_query import make_query
        adapter = FakeAdapter(response=PERMISSION_RESPONSE)
        query = make_query(self.store, {"dingtalk": adapter})
        self.assertIsNone(query(self.mid))
        self.assertEqual(self.store.get_message(self.mid)["status"], "replied")

    def test_unread_is_not_confirmation(self):
        from src.runtime.receipt_query import make_query
        adapter = FakeAdapter(response=UNREAD_RESPONSE)
        query = make_query(self.store, {"dingtalk": adapter})
        self.assertIsNone(query(self.mid))

    def test_missing_receipt_key_degrades_without_call(self):
        from src.runtime.receipt_query import make_query
        set_receipt_key(self.store, self.mid, None)
        adapter = FakeAdapter(response=READ_RESPONSE)
        query = make_query(self.store, {"dingtalk": adapter})
        self.assertIsNone(query(self.mid))
        self.assertEqual(adapter.calls, [])

    def test_adapter_exception_degrades_not_raises(self):
        from src.runtime.receipt_query import make_query
        adapter = FakeAdapter(error=RuntimeError("network down"))
        query = make_query(self.store, {"dingtalk": adapter})
        self.assertIsNone(query(self.mid))
        self.assertEqual(self.store.get_message(self.mid)["status"], "replied")


class TestReceiptKeyPersistence(unittest.TestCase):
    def test_merge_content_json_keeps_existing_fields(self):
        with tempfile.TemporaryDirectory() as td:
            repo = RuntimeRepo(str(Path(td) / "t.sqlite3"))
            try:
                received = repo.store.insert_inbound(dict(UNIFIED))
                mid = received["message_id"]
                repo.merge_content_json(mid, {"receipt_key": "pqk-1"})
                repo.merge_content_json(mid, {"other": 1})
                content = repo.get_message(mid)["content"]
                self.assertEqual(content["receipt_key"], "pqk-1")
                self.assertEqual(content["other"], 1)
                self.assertEqual(content["text"], "回执查询测试")
            finally:
                repo.store.close()

    def test_outbox_extracts_receipt_key_per_platform(self):
        from src.runtime.outbox import receipt_key_from_result
        ding = {"ok": True, "response": {"processQueryKey": "pqk-9", "errcode": 0}}
        feishu = {"ok": True, "response": {"code": 0, "data": {"message_id": "om-9"}}}
        self.assertEqual(receipt_key_from_result("dingtalk", ding), "pqk-9")
        self.assertEqual(receipt_key_from_result("feishu", feishu), "om-9")
        self.assertIsNone(receipt_key_from_result("dingtalk", {"ok": False, "response": {}}))
        self.assertIsNone(receipt_key_from_result("feishu", {"ok": True, "response": {"code": 0}}))


if __name__ == "__main__":
    unittest.main()