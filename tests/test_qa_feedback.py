"""QA 独立用例：IM-06 状态回流与待办聚合的边界与故障注入。

由 QA 视角编写，不复用 Dev 用例的夹具；只做代码内故障注入，不连接平台、不改产品代码。
新增原因：``src/core/feedback.py`` 进入 ``check_qa_core.py`` 的覆盖率分母（src/core/*.py），
需由 ``test_qa_*.py`` 覆盖，阈值 80% 不变。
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
    todo_status,
)
from src.core.service import MessageService  # noqa: E402
from src.core.state_machine import TransitionError  # noqa: E402
from src.core.store import MessageStore  # noqa: E402


def event(suffix, message_type="text"):
    return {
        "event_id": f"qa-fb-{suffix}", "conversation_id": f"qa-cid-{suffix}",
        "conversation_type": "direct", "sender_id": "qa-user",
        "message_type": message_type, "text": f"qa {suffix}",
    }


class QaFeedbackBoundaries(unittest.TestCase):
    def setUp(self):
        self.store = MessageStore(":memory:")
        self.addCleanup(self.store.close)
        self.service = MessageService(self.store)
        self.clock = datetime.now(timezone.utc)
        self.tracker = FeedbackTracker(self.store, now=lambda: self.clock)

    def to_replied(self, suffix, request_id):
        received = self.service.receive("feishu", event(suffix))
        mid = received["message_id"]
        self.service.mark_displayed(mid, 1)
        self.service.mark_processed(mid, 2)
        self.service.reply(mid, 3, "qa 回复", client_request_id=request_id)
        return self.service.mark_send_result(mid, True)["message_id"]

    def test_todo_status_mapping_matches_contract_enum(self):
        self.assertEqual(todo_status("stored"), "pending")
        self.assertEqual(todo_status("displayed"), "pending")
        self.assertEqual(todo_status("confirmed"), "processed")
        self.assertIsNone(todo_status("parse_failed"))
        self.assertIsNone(todo_status("ignored"))

    def test_tracker_table_is_idempotent_on_reinit(self):
        FeedbackTracker(self.store)
        rows = self.store.conn.execute("SELECT COUNT(*) FROM feedback_events").fetchone()[0]
        self.assertEqual(rows, 0)

    def test_confirm_requires_matching_client_request_id(self):
        mid = self.to_replied("match", "qa-req-match")
        with self.assertRaises(ReceiptError):
            self.tracker.confirm_ack(mid, {"ok": True, "client_request_id": "qa-req-other"})
        with self.assertRaises(ReceiptError):
            self.tracker.confirm_ack(mid, {"ok": True})
        self.assertEqual(self.store.get_message(mid)["status"], "replied")

    def test_confirm_rejects_message_without_outbox(self):
        received = self.service.receive("feishu", event("nooutbox"))
        with self.assertRaises(TransitionError):
            self.tracker.confirm_ack(received["message_id"], {"ok": True, "client_request_id": "x"})

    def test_duplicate_confirm_returns_event_none(self):
        mid = self.to_replied("dup", "qa-req-dup")
        self.tracker.confirm_ack(mid, {"ok": True, "client_request_id": "qa-req-dup"})
        again = self.tracker.confirm_ack(mid, {"ok": True, "client_request_id": "qa-req-dup"})
        self.assertEqual(again["result"], "duplicate")
        self.assertIsNone(again["event"])
        self.assertEqual(len(self.store.history(mid)), 7)

    def test_compensation_before_timeout_is_noop(self):
        mid = self.to_replied("early", "qa-req-early")
        self.clock += timedelta(seconds=1)
        report = self.tracker.compensate_timeout()
        self.assertEqual(report, {"send_timeouts": [], "receipt_timeouts": [], "confirmed": [], "events": []})
        self.assertEqual(self.tracker.status_history(mid)[-1]["to_status"], "replied")

    def test_compensation_accepts_iso_string_now(self):
        self.to_replied("iso", "qa-req-iso")
        future = (datetime.now(timezone.utc) + timedelta(seconds=FEEDBACK_TIMEOUT_SECONDS + 5)).isoformat()
        report = self.tracker.compensate_timeout(now=future)
        self.assertEqual(len(report["receipt_timeouts"]), 1)

    def test_aggregate_filters_and_limit(self):
        self.service.receive("dingtalk", event("agg-1"))
        self.service.receive("feishu", event("agg-2", "todo"))
        page = self.tracker.aggregate_todos(platform="feishu")
        self.assertEqual([item["platform"] for item in page["items"]], ["feishu"])
        self.assertEqual(len(self.tracker.aggregate_todos(limit=1)["items"]), 1)
        self.assertEqual(self.tracker.aggregate_todos()["summary"]["total"], 2)
        with self.assertRaises(ValueError):
            self.tracker.aggregate_todos(status="bogus")

    def test_contract_statuses_come_from_schema_enum(self):
        self.assertIn("confirmed", self.tracker.contract_statuses)
        self.assertNotIn("pending", self.tracker.contract_statuses)


class QaFeedbackFaults(unittest.TestCase):
    def setUp(self):
        self.store = MessageStore(":memory:")
        self.addCleanup(self.store.close)
        self.service = MessageService(self.store)
        self.clock = datetime.now(timezone.utc)
        self.tracker = FeedbackTracker(self.store, now=lambda: self.clock)

    def reply(self, suffix, request_id):
        received = self.service.receive("dingtalk", event(suffix))
        mid = received["message_id"]
        self.service.mark_displayed(mid, 1)
        self.service.mark_processed(mid, 2)
        self.service.reply(mid, 3, "qa", client_request_id=request_id)
        return mid

    def test_query_exception_is_treated_as_missing_receipt(self):
        mid = self.reply("qexc", "qa-req-qexc")
        self.service.mark_send_result(mid, True)
        self.clock += timedelta(seconds=FEEDBACK_TIMEOUT_SECONDS + 1)

        def boom(_mid):
            raise RuntimeError("platform query unavailable")

        report = FeedbackTracker(self.store, now=lambda: self.clock, query=boom).compensate_timeout()
        self.assertEqual(report["receipt_timeouts"], [mid])
        self.assertEqual(report["events"], [])

    def test_query_returning_mismatched_receipt_is_timeout(self):
        mid = self.reply("qmismatch", "qa-req-qmismatch")
        self.service.mark_send_result(mid, True)
        self.clock += timedelta(seconds=FEEDBACK_TIMEOUT_SECONDS + 1)
        report = FeedbackTracker(
            self.store, now=lambda: self.clock,
            query=lambda _mid: {"ok": True, "client_request_id": "someone-else"},
        ).compensate_timeout()
        self.assertEqual(report["receipt_timeouts"], [mid])
        self.assertEqual(self.store.get_message(mid)["status"], "replied")

    def test_parse_failed_and_dead_are_listed_not_retryable(self):
        self.service.receive("dingtalk", {"bad": "payload"})
        mid = self.reply("dead", "qa-req-dead")
        self.service.mark_send_result(mid, False, retries=5)
        items = self.tracker.list_failures()
        # parse_failed 的载荷在入库前被拒绝，不产生消息行；dead 必须可见且不可重试
        self.assertEqual([item["kind"] for item in items], ["dead"])
        self.assertFalse(items[0]["retryable"])
        self.assertTrue(items[0]["reason"])

    def test_receipt_timeout_clears_after_confirm(self):
        mid = self.reply("clear", "qa-req-clear")
        self.service.mark_send_result(mid, True)
        self.clock += timedelta(seconds=FEEDBACK_TIMEOUT_SECONDS + 1)
        self.tracker.compensate_timeout()
        self.assertEqual(self.tracker.list_failures()[0]["kind"], "receipt_timeout")
        self.tracker.confirm_ack(mid, {"ok": True, "client_request_id": "qa-req-clear"})
        self.assertEqual(self.tracker.list_failures(), [])


if __name__ == "__main__":
    unittest.main()
