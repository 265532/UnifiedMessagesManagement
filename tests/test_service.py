"""核心业务编排：完整链路、去重、异常分支与状态回流单测。"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.core.router import MessageRouter, UnknownRoute  # noqa: E402
from src.core.service import MessageService  # noqa: E402
from src.core.store import DuplicateReply, MessageStore, VersionConflict  # noqa: E402

RAW = {
    "event_id": "evt-svc-001",
    "conversation_id": "cid-svc-001",
    "conversation_type": "direct",
    "sender_id": "user-svc-001",
    "sender_name": "Tester",
    "message_type": "text",
    "text": "请确认发货清单",
    "occurred_at": "2026-11-28T11:20:00+08:00",
}


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.store = MessageStore(":memory:")
        self.addCleanup(self.store.close)
        self.seen = []
        self.router = MessageRouter()
        self.router.register("dingtalk", "text", lambda m: self.seen.append(m["message_id"]))
        self.service = MessageService(self.store, self.router)

    def test_full_chain_to_confirmed(self):
        received = self.service.receive("dingtalk", RAW)
        self.assertEqual(received["status"], "stored")
        self.assertTrue(received["routed"])
        self.assertEqual(self.seen, [received["message_id"]])
        message_id = received["message_id"]
        self.assertEqual(self.service.mark_displayed(message_id, 1)["status"], "displayed")
        self.assertEqual(self.service.mark_processed(message_id, 2)["status"], "processed")
        reply = self.service.reply(message_id, 3, "已收到，正在跟进")
        self.assertEqual(reply["status"], "replying")
        self.assertTrue(reply["client_request_id"])
        self.assertEqual(self.service.mark_send_result(message_id, True)["status"], "replied")
        self.assertEqual(self.service.confirm(message_id)["status"], "confirmed")
        self.assertEqual(
            [row["to_status"] for row in self.store.history(message_id)],
            ["received", "stored", "displayed", "processed", "replying", "replied", "confirmed"],
        )

    def test_duplicate_event_is_ignored(self):
        first = self.service.receive("dingtalk", RAW)
        second = self.service.receive("dingtalk", RAW)
        self.assertEqual(first["result"], "accepted")
        self.assertEqual(second["result"], "duplicate")
        self.assertEqual(second["status"], "ignored")
        self.assertEqual(self.store.count_messages(), 1)

    def test_parse_failed_branch(self):
        result = self.service.receive("dingtalk", {"bad": "payload"})
        self.assertEqual(result["status"], "parse_failed")
        self.assertIn("error", result)
        self.assertEqual(self.store.count_messages(), 0)

    def test_version_conflict_branch(self):
        received = self.service.receive("dingtalk", RAW)
        with self.assertRaises(VersionConflict):
            self.service.mark_displayed(received["message_id"], 99)

    def test_unregistered_route_is_explicit(self):
        with self.assertRaises(UnknownRoute):
            self.router.route({"platform": "feishu", "message_type": "text", "message_id": 1})
        result = self.service.receive("feishu", RAW)
        self.assertEqual(result["status"], "stored")
        self.assertFalse(result["routed"])

    def test_send_failure_retry_and_dead(self):
        received = self.service.receive("dingtalk", RAW)
        message_id = received["message_id"]
        self.service.mark_displayed(message_id, 1)
        self.service.mark_processed(message_id, 2)
        self.service.reply(message_id, 3, "回复")
        failed = self.service.mark_send_result(message_id, False, retries=0)
        self.assertEqual(failed["status"], "send_failed")
        self.assertEqual(self.service.retry_send(message_id)["status"], "replying")
        dead = self.service.mark_send_result(message_id, False, retries=5)
        self.assertEqual(dead["status"], "dead")

    def test_duplicate_reply_request(self):
        received = self.service.receive("dingtalk", RAW)
        message_id = received["message_id"]
        self.service.mark_displayed(message_id, 1)
        self.service.mark_processed(message_id, 2)
        self.service.reply(message_id, 3, "回复", client_request_id="req-fixed")
        with self.assertRaises(DuplicateReply):
            self.store.add_outbox_event(message_id, "req-fixed", {"text": "b"})

    def test_empty_reply_rejected(self):
        received = self.service.receive("dingtalk", RAW)
        message_id = received["message_id"]
        self.service.mark_displayed(message_id, 1)
        self.service.mark_processed(message_id, 2)
        with self.assertRaises(ValueError):
            self.service.reply(message_id, 3, "   ")


if __name__ == "__main__":
    unittest.main()
