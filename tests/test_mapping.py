"""双向转换与异常载荷单测。"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.core import mapping, schema  # noqa: E402


RAW = {
    "event_id": "evt-map-001",
    "conversation_id": "cid-map-001",
    "conversation_type": "direct",
    "conversation_title": None,
    "sender_id": "user-map-001",
    "sender_name": "Tester",
    "message_type": "text",
    "text": "请确认发货清单",
    "occurred_at": "2026-11-28T11:20:00+08:00",
}


class MappingTests(unittest.TestCase):
    def test_raw_payload_to_unified(self):
        message = mapping.to_unified("dingtalk", RAW)
        self.assertEqual(message["platform"], "dingtalk")
        self.assertEqual(message["platform_event_id"], "evt-map-001")
        self.assertEqual(message["content"]["text"], "请确认发货清单")
        schema.validate_message(message)

    def test_already_normalized_message_is_idempotent(self):
        sample = schema.sample_inbound("dingtalk", "evt-map-002")
        self.assertEqual(mapping.to_unified("dingtalk", sample), sample)

    def test_invalid_payload_raises_mapping_error(self):
        with self.assertRaises(mapping.MappingError):
            mapping.to_unified("dingtalk", {"bad": "payload"})
        with self.assertRaises(mapping.MappingError):
            mapping.to_unified("dingtalk", "not-a-dict")

    def test_platform_mismatch_raises(self):
        sample = schema.sample_inbound("dingtalk", "evt-map-003")
        with self.assertRaises(mapping.MappingError):
            mapping.to_unified("feishu", sample)

    def test_invalid_conversation_type_raises(self):
        raw = dict(RAW, conversation_type="channel")
        with self.assertRaises(mapping.MappingError):
            mapping.to_unified("dingtalk", raw)

    def test_outbound_round_trip_keeps_fields(self):
        message = mapping.to_unified("dingtalk", RAW)
        outbound = mapping.to_outbound(message)
        self.assertEqual(outbound["platform"], message["platform"])
        self.assertEqual(outbound["conversation_id"], "cid-map-001")
        self.assertTrue(outbound["client_request_id"])
        self.assertEqual(outbound["text"], "请确认发货清单")

    def test_explicit_client_request_id_is_preserved(self):
        message = mapping.to_unified("dingtalk", RAW)
        message["client_request_id"] = "req-fixed"
        self.assertEqual(mapping.to_outbound(message)["client_request_id"], "req-fixed")


if __name__ == "__main__":
    unittest.main()
