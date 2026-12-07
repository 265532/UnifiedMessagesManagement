"""IM-06 状态回流与待办聚合单测（先写会失败的测试，再实现）。

边界：全部为离线用例，平台回执用伪造字典模拟，不连接任何平台、不读取凭证；
Mock 单测通过不代表平台侧真实回执已验证（现场验收属 gate G3）。
"""

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.core.feedback import (  # noqa: E402
    FEEDBACK_TIMEOUT_SECONDS,
    FeedbackTracker,
    ReceiptError,
)
from src.core.service import MessageService  # noqa: E402
from src.core.state_machine import TransitionError  # noqa: E402
from src.core.store import MessageStore  # noqa: E402

RAW = {
    "event_id": "evt-fb-001",
    "conversation_id": "cid-fb-001",
    "conversation_type": "direct",
    "sender_id": "user-fb-001",
    "sender_name": "Tester",
    "message_type": "text",
    "text": "请确认发货清单",
    "occurred_at": "2026-12-07T11:20:00+08:00",
}


class FakeClock:
    def __init__(self, now: datetime):
        self.current = now

    def __call__(self):
        return self.current


class FeedbackTests(unittest.TestCase):
    def setUp(self):
        # 状态历史时间戳由 SQLite 的 'now' 写入，注入时钟必须以真实当前时间为基准再前移
        self.store = MessageStore(":memory:")
        self.addCleanup(self.store.close)
        self.service = MessageService(self.store)
        self.clock = FakeClock(datetime.now(timezone.utc))
        self.base = self.clock.current
        self.tracker = FeedbackTracker(self.store, now=self.clock)

    def reply(self, event_id="evt-fb-001", platform="dingtalk", message_type="text"):
        raw = dict(RAW, event_id=event_id, message_type=message_type)
        received = self.service.receive(platform, raw)
        message_id = received["message_id"]
        self.service.mark_displayed(message_id, 1)
        self.service.mark_processed(message_id, 2)
        self.service.reply(message_id, 3, "已收到", client_request_id=f"req-{event_id}")
        self.service.mark_send_result(message_id, True)
        return message_id

    def test_confirm_ack_moves_replied_to_confirmed(self):
        message_id = self.reply()
        self.assertEqual(self.store.get_message(message_id)["status"], "replied")
        result = self.tracker.confirm_ack(message_id, {
            "ok": True, "client_request_id": "req-evt-fb-001", "platform_message_id": "om-reply-1",
        })
        self.assertEqual(result["result"], "confirmed")
        self.assertEqual(result["event"]["type"], "message.status_changed")
        self.assertEqual(result["event"]["data"]["to_status"], "confirmed")
        message = self.store.get_message(message_id)
        self.assertEqual(message["status"], "confirmed")
        self.assertEqual(self.store.history(message_id)[-1]["to_status"], "confirmed")
        # 入口侧时间线含平台回执记录
        timeline = self.tracker.status_history(message_id)
        self.assertIn("feedback:receipt_confirmed", [row["reason"] for row in timeline])
        self.assertTrue(all(row["to_status"] in self.tracker.contract_statuses for row in timeline))

    def test_duplicate_ack_does_not_advance_again(self):
        message_id = self.reply()
        receipt = {"ok": True, "client_request_id": "req-evt-fb-001"}
        self.tracker.confirm_ack(message_id, receipt)
        history_len = len(self.store.history(message_id))
        second = self.tracker.confirm_ack(message_id, receipt)
        self.assertEqual(second["result"], "duplicate")
        self.assertEqual(len(self.store.history(message_id)), history_len)
        self.assertEqual(self.store.get_message(message_id)["status"], "confirmed")

    def test_receipt_missing_or_failed_is_rejected(self):
        message_id = self.reply()
        with self.assertRaises(ReceiptError):
            self.tracker.confirm_ack(message_id, None)
        with self.assertRaises(ReceiptError):
            self.tracker.confirm_ack(message_id, {"ok": False, "client_request_id": "req-evt-fb-001"})
        self.assertEqual(self.store.get_message(message_id)["status"], "replied")

    def test_receipt_for_another_reply_is_rejected(self):
        message_id = self.reply()
        with self.assertRaises(ReceiptError):
            self.tracker.confirm_ack(message_id, {"ok": True, "client_request_id": "req-other"})
        self.assertEqual(self.store.get_message(message_id)["status"], "replied")

    def test_ack_before_send_is_illegal_transition(self):
        received = self.service.receive("dingtalk", RAW)
        with self.assertRaises(TransitionError):
            self.tracker.confirm_ack(received["message_id"], {"ok": True, "client_request_id": "x"})

    def test_timeout_without_query_records_receipt_timeout_and_stays_visible(self):
        message_id = self.reply()
        self.clock.current = self.base + timedelta(seconds=FEEDBACK_TIMEOUT_SECONDS - 1)
        self.assertEqual(self.tracker.compensate_timeout()["receipt_timeouts"], [])
        self.clock.current = self.base + timedelta(seconds=FEEDBACK_TIMEOUT_SECONDS + 1)
        report = self.tracker.compensate_timeout()
        self.assertEqual(report["receipt_timeouts"], [message_id])
        # replied 只能到 confirmed；超时不得伪造失败状态，但必须可见
        self.assertEqual(self.store.get_message(message_id)["status"], "replied")
        failures = self.tracker.list_failures()
        self.assertEqual([item["kind"] for item in failures], ["receipt_timeout"])
        self.assertFalse(failures[0]["retryable"])
        self.assertEqual(failures[0]["message_id"], message_id)

    def test_timeout_with_query_compensates_to_confirmed(self):
        message_id = self.reply()
        queried = []
        tracker = FeedbackTracker(
            self.store, now=self.clock,
            query=lambda mid: queried.append(mid) or {"ok": True, "client_request_id": "req-evt-fb-001"},
        )
        self.clock.current = self.base + timedelta(seconds=FEEDBACK_TIMEOUT_SECONDS + 1)
        report = tracker.compensate_timeout()
        self.assertEqual(queried, [message_id])
        self.assertEqual(report["confirmed"], [message_id])
        self.assertEqual(report["receipt_timeouts"], [])
        self.assertEqual(self.store.get_message(message_id)["status"], "confirmed")
        self.assertEqual(tracker.list_failures(), [])

    def test_timeout_query_without_receipt_stays_replied(self):
        message_id = self.reply()
        tracker = FeedbackTracker(self.store, now=self.clock, query=lambda mid: {"ok": False})
        self.clock.current = self.base + timedelta(seconds=FEEDBACK_TIMEOUT_SECONDS + 1)
        report = tracker.compensate_timeout()
        self.assertEqual(report["receipt_timeouts"], [message_id])
        self.assertEqual(self.store.get_message(message_id)["status"], "replied")

    def test_replying_send_timeout_becomes_retryable_send_failed(self):
        raw = dict(RAW, event_id="evt-fb-stuck")
        received = self.service.receive("dingtalk", raw)
        message_id = received["message_id"]
        self.service.mark_displayed(message_id, 1)
        self.service.mark_processed(message_id, 2)
        self.service.reply(message_id, 3, "卡在发送中")
        self.clock.current = self.base + timedelta(seconds=FEEDBACK_TIMEOUT_SECONDS + 1)
        report = self.tracker.compensate_timeout()
        self.assertEqual(report["send_timeouts"], [message_id])
        self.assertEqual(self.store.get_message(message_id)["status"], "send_failed")
        failures = [item for item in self.tracker.list_failures() if item["message_id"] == message_id]
        self.assertTrue(failures[0]["retryable"])
        self.assertEqual(self.service.retry_send(message_id)["status"], "replying")

    def test_aggregate_todos_across_platforms_with_filters(self):
        self.reply(event_id="evt-fb-done", platform="feishu")
        self.service.receive("dingtalk", dict(RAW, event_id="evt-fb-todo", message_type="todo"))
        self.service.receive("feishu", dict(RAW, event_id="evt-fb-todo-2"))
        page = self.tracker.aggregate_todos()
        self.assertEqual([item["status"] for item in page["items"]], ["pending", "pending", "processed"])
        self.assertEqual(page["summary"]["by_status"]["replied"], 1)
        self.assertEqual(page["summary"]["by_message_type"], {"todo": 1, "text": 2})
        self.assertEqual(page["summary"]["by_platform"], {"feishu": 2, "dingtalk": 1})
        self.assertEqual(page["cursor"], self.store.cursor())
        pending = self.tracker.aggregate_todos(status="pending", platform="feishu")
        self.assertEqual([item["message_type"] for item in pending["items"]], ["text"])
        with self.assertRaises(ValueError):
            self.tracker.aggregate_todos(status="confirmed")

    def test_list_failures_shows_send_failures_and_dead(self):
        received = self.service.receive("dingtalk", RAW)
        message_id = received["message_id"]
        self.service.mark_displayed(message_id, 1)
        self.service.mark_processed(message_id, 2)
        self.service.reply(message_id, 3, "回复")
        self.service.mark_send_result(message_id, False, retries=0)
        items = self.tracker.list_failures()
        self.assertEqual(items[0]["kind"], "send_failed")
        self.assertTrue(items[0]["retryable"])
        self.service.retry_send(message_id)
        self.service.mark_send_result(message_id, False, retries=5)
        items = self.tracker.list_failures()
        self.assertEqual(items[0]["kind"], "dead")
        self.assertFalse(items[0]["retryable"])


if __name__ == "__main__":
    unittest.main()
