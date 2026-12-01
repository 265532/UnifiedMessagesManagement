"""QA-01 独立故障注入测试：重复事件、解析失败、版本冲突、发送失败与重试耗尽。

由 QA-Agent 依据 DoD 独立编写；故障通过代码注入，不依赖偶然现场或真实平台。
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.core import schema, state_machine, store, mapping, router, service  # noqa: E402,F401
from src.core.router import MessageRouter, UnknownRoute  # noqa: E402
from src.core.service import MAX_SEND_RETRIES, MessageService  # noqa: E402
from src.core.store import DuplicateReply, MessageStore, VersionConflict  # noqa: E402

RAW = {
    "event_id": "evt-fault-000",
    "conversation_id": "cid-fault-001",
    "conversation_type": "direct",
    "sender_id": "user-fault-001",
    "sender_name": "QA",
    "message_type": "text",
    "text": "请确认发货清单",
    "occurred_at": "2026-11-28T13:30:00+08:00",
}


class StubAdapter:
    """只做归一化，不发起任何平台调用。"""

    @staticmethod
    def normalize(raw_payload):
        return RAW


class ServiceFaultInjectionTests(unittest.TestCase):
    def setUp(self):
        self.store = MessageStore(":memory:")
        self.addCleanup(self.store.close)
        self.seen = []
        self.message_router = MessageRouter()
        self.message_router.register("dingtalk", "text", lambda item: self.seen.append(item["message_id"]))
        self.service = MessageService(self.store, self.message_router)

    def to_processed(self, event_id):
        received = self.service.receive("dingtalk", dict(RAW, event_id=event_id))
        message_id = received["message_id"]
        self.service.mark_displayed(message_id, 1)
        self.service.mark_processed(message_id, 2)
        return message_id

    def test_full_chain_to_confirmed(self):
        message_id = self.to_processed("evt-fault-1")
        reply = self.service.reply(message_id, 3, "已收到，正在跟进")
        self.assertEqual(reply["status"], "replying")
        self.assertTrue(reply["client_request_id"])
        self.assertEqual(self.service.mark_send_result(message_id, True)["status"], "replied")
        self.assertEqual(self.service.confirm(message_id)["status"], "confirmed")
        self.assertEqual(
            [row["to_status"] for row in self.store.history(message_id)],
            ["received", "stored", "displayed", "processed", "replying", "replied", "confirmed"],
        )

    def test_duplicate_event_injection(self):
        payload = dict(RAW, event_id="evt-fault-2")
        first = self.service.receive("dingtalk", payload)
        second = self.service.receive("dingtalk", payload)
        self.assertEqual(first["result"], "accepted")
        self.assertEqual(second["result"], "duplicate")
        self.assertEqual(second["status"], "ignored")
        self.assertEqual(second["rejected_duplicates"], 1)
        self.assertEqual(self.store.count_messages(), 1)

    def test_parse_failed_injection(self):
        for payload in (
            {"bad": "payload"},
            "not-a-dict",
            dict(RAW, conversation_type="channel"),
        ):
            with self.subTest(payload=payload):
                result = self.service.receive("dingtalk", payload)
                self.assertEqual(result["status"], "parse_failed")
                self.assertIn("error", result)
        self.assertEqual(self.store.count_messages(), 0)

    def test_unregistered_route_injection(self):
        result = self.service.receive("feishu", dict(RAW, event_id="evt-fault-3"))
        self.assertEqual(result["status"], "stored")
        self.assertFalse(result["routed"])
        with self.assertRaises(UnknownRoute):
            self.message_router.route({"platform": "feishu", "message_type": "text", "message_id": 1})

    def test_adapter_normalization_injection(self):
        result = self.service.receive("dingtalk", {"ignored": True}, adapter=StubAdapter())
        self.assertEqual(result["status"], "stored")
        self.assertTrue(result["routed"])
        self.assertEqual(self.seen, [result["message_id"]])

    def test_version_conflict_injection(self):
        received = self.service.receive("dingtalk", dict(RAW, event_id="evt-fault-4"))
        with self.assertRaises(VersionConflict):
            self.service.mark_displayed(received["message_id"], 99)

    def test_empty_reply_injection(self):
        message_id = self.to_processed("evt-fault-5")
        with self.assertRaises(ValueError):
            self.service.reply(message_id, 3, "   ")

    def test_send_failed_retry_dead_injection(self):
        message_id = self.to_processed("evt-fault-6")
        self.service.reply(message_id, 3, "回复")
        failed = self.service.mark_send_result(message_id, False, retries=0)
        self.assertEqual(failed["status"], "send_failed")
        self.assertEqual(self.service.retry_send(message_id)["status"], "replying")
        dead = self.service.mark_send_result(message_id, False, retries=MAX_SEND_RETRIES)
        self.assertEqual(dead["status"], "dead")
        self.assertEqual(self.store.get_message(message_id)["status"], "dead")

    def test_reply_explicit_request_id_and_duplicate(self):
        message_id = self.to_processed("evt-fault-7")
        reply = self.service.reply(message_id, 3, "回复", client_request_id="req-qa-fixed")
        self.assertEqual(reply["client_request_id"], "req-qa-fixed")
        self.assertGreater(reply["outbox_id"], 0)
        with self.assertRaises(DuplicateReply):
            self.store.add_outbox_event(message_id, "req-qa-fixed", {"text": "again"})

    def test_confirm_from_wrong_state(self):
        received = self.service.receive("dingtalk", dict(RAW, event_id="evt-fault-8"))
        with self.assertRaises(VersionConflict):
            self.service.confirm(received["message_id"])

    def test_reply_unknown_message(self):
        with self.assertRaises(VersionConflict):
            self.service.reply(999999, 0, "text")

    def test_mark_send_result_unknown_message(self):
        with self.assertRaises(KeyError):
            self.service.mark_send_result(999999, True)


if __name__ == "__main__":
    unittest.main()
