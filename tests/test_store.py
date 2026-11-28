"""持久化：幂等去重、乐观锁、状态历史与 outbox 单测。"""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.core import schema  # noqa: E402
from src.core.state_machine import TransitionError  # noqa: E402
from src.core.store import DuplicateReply, MessageStore, VersionConflict  # noqa: E402


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.store = MessageStore(":memory:")
        self.addCleanup(self.store.close)

    def test_idempotent_inbound_insert(self):
        first = self.store.insert_inbound(schema.sample_inbound("dingtalk", "evt-1"))
        second = self.store.insert_inbound(schema.sample_inbound("dingtalk", "evt-1"))
        self.assertTrue(first["inserted"])
        self.assertFalse(second["inserted"])
        self.assertTrue(second["duplicate"])
        self.assertEqual(self.store.count_messages(), 1)
        self.assertEqual(first["message_id"], second["message_id"])

    def test_different_events_create_separate_rows(self):
        self.store.insert_inbound(schema.sample_inbound("dingtalk", "evt-1"))
        self.store.insert_inbound(schema.sample_inbound("dingtalk", "evt-2"))
        self.assertEqual(self.store.count_messages(), 2)

    def test_missing_event_id_rejected(self):
        data = schema.sample_inbound()
        data["platform_event_id"] = None
        with self.assertRaises(ValueError):
            self.store.insert_inbound(data)

    def test_optimistic_lock_conflict(self):
        result = self.store.insert_inbound(schema.sample_inbound("dingtalk", "evt-1"))
        message_id = result["message_id"]
        with self.assertRaises(VersionConflict):
            self.store.update_status(message_id, "received", "stored", 99, "ingest", "wrong version")

    def test_illegal_transition_rejected(self):
        result = self.store.insert_inbound(schema.sample_inbound("dingtalk", "evt-1"))
        with self.assertRaises(TransitionError):
            self.store.update_status(result["message_id"], "received", "confirmed", 0, "x", "skip")

    def test_history_and_global_cursor(self):
        result = self.store.insert_inbound(schema.sample_inbound("dingtalk", "evt-1"))
        message_id = result["message_id"]
        updated = self.store.update_status(message_id, "received", "stored", 0, "ingest", "入库")
        self.assertEqual(updated["status"], "stored")
        self.assertEqual(updated["version"], 1)
        history = self.store.history(message_id)
        self.assertEqual([row["to_status"] for row in history], ["received", "stored"])
        self.assertEqual(self.store.cursor(), history[-1]["id"])

    def test_duplicate_reply_request(self):
        result = self.store.insert_inbound(schema.sample_inbound("dingtalk", "evt-1"))
        message_id = result["message_id"]
        self.store.add_outbox_event(message_id, "req-1", {"text": "ok"})
        with self.assertRaises(DuplicateReply):
            self.store.add_outbox_event(message_id, "req-1", {"text": "again"})

    def test_file_backed_store_is_reusable(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "umm.db")
            store = MessageStore(path)
            store.insert_inbound(schema.sample_inbound("dingtalk", "evt-file"))
            store.close()
            reopened = MessageStore(path)
            try:
                self.assertEqual(reopened.count_messages(), 1)
            finally:
                reopened.close()


if __name__ == "__main__":
    unittest.main()
