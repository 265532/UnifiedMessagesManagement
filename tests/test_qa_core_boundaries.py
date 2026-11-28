"""QA-01 独立边界测试：Schema / 状态机 / 双向映射 / 路由 / 持久化。

由 QA-Agent 依据 DoD 独立编写；不复用 Dev 的实现用例，不修改产品代码。
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.core import schema, state_machine, store, mapping, router, service  # noqa: E402,F401
from src.core.schema import SCHEMA_ENUMS, UnifiedMessage, ValidationError, sample_inbound  # noqa: E402
from src.core.state_machine import ALLOWED_TRANSITIONS, TransitionError, can_transition, transition  # noqa: E402
from src.core.mapping import MappingError, to_outbound, to_unified  # noqa: E402
from src.core.router import MessageRouter, UnknownRoute  # noqa: E402
from src.core.store import DuplicateReply, MessageStore, VersionConflict  # noqa: E402

RAW = {
    "event_id": "evt-qa-001",
    "conversation_id": "cid-qa-001",
    "conversation_type": "direct",
    "sender_id": "user-qa-001",
    "sender_name": "QA",
    "message_type": "text",
    "text": "请确认发货清单",
    "occurred_at": "2026-11-28T13:30:00+08:00",
}

LEGAL = (
    ("received", "stored"), ("received", "parse_failed"), ("received", "ignored"),
    ("parse_failed", "stored"), ("parse_failed", "dead"),
    ("stored", "displayed"), ("displayed", "processed"), ("processed", "replying"),
    ("replying", "replied"), ("replying", "send_failed"),
    ("send_failed", "replying"), ("send_failed", "dead"), ("replied", "confirmed"),
)


class SchemaBoundaryTests(unittest.TestCase):
    def test_sample_and_wrapper(self):
        data = sample_inbound()
        self.assertEqual(schema.validate_message(data)["status"], "received")
        wrapped = UnifiedMessage(data)
        self.assertEqual(wrapped["platform"], wrapped.to_dict()["platform"])

    def test_missing_required_field(self):
        data = sample_inbound()
        del data["content"]
        with self.assertRaises(ValidationError):
            schema.validate_message(data)

    def test_unknown_field(self):
        data = sample_inbound()
        data["extra"] = 1
        with self.assertRaises(ValidationError):
            schema.validate_message(data)

    def test_invalid_enums(self):
        for key, bad in (
            ("platform", "wecom"), ("message_type", "video"),
            ("direction", "sideways"), ("status", "bogus"),
        ):
            data = sample_inbound()
            data[key] = bad
            with self.subTest(key=key), self.assertRaises(ValidationError):
                schema.validate_message(data)

    def test_invalid_conversation(self):
        cases = [
            "not-a-dict",
            {"platform_conversation_id": "", "conversation_type": "direct"},
            {"platform_conversation_id": "cid", "conversation_type": "channel"},
        ]
        for conversation in cases:
            data = sample_inbound()
            data["conversation"] = conversation
            with self.subTest(conversation=conversation), self.assertRaises(ValidationError):
                schema.validate_message(data)

    def test_invalid_sender(self):
        for sender in ({}, "not-a-dict", {"display_name": "no-id"}):
            data = sample_inbound()
            data["sender"] = sender
            with self.subTest(sender=sender), self.assertRaises(ValidationError):
                schema.validate_message(data)

    def test_invalid_content_and_version(self):
        variants = [
            ("content", {"attachments": []}),
            ("content", {"text": 123}),
            ("content", "not-a-dict"),
            ("version", -1),
            ("version", "1"),
        ]
        for key, value in variants:
            data = sample_inbound()
            data[key] = value
            with self.subTest(key=key, value=value), self.assertRaises(ValidationError):
                schema.validate_message(data)

    def test_non_object_payload(self):
        for payload in (None, [1, 2], "text"):
            with self.subTest(payload=payload), self.assertRaises(ValidationError):
                schema.validate_message(payload)

    def test_enums_match_frozen_contract(self):
        contract = json.loads(
            (ROOT / "contracts" / "message.schema.json").read_text(encoding="utf-8")
        )
        for key in ("platform", "message_type", "direction", "status"):
            self.assertEqual(set(SCHEMA_ENUMS[key]), set(contract["properties"][key]["enum"]))


class StateMachineBoundaryTests(unittest.TestCase):
    def test_all_legal_transitions(self):
        for source, target in LEGAL:
            with self.subTest(source=source, target=target):
                self.assertTrue(can_transition(source, target))
                self.assertEqual(transition(source, target), target)

    def test_illegal_and_unknown_transitions(self):
        for source, target in (
            ("received", "replied"), ("stored", "processed"), ("confirmed", "stored"),
            ("bogus", "stored"), ("received", "bogus"),
        ):
            with self.subTest(source=source, target=target), self.assertRaises(TransitionError):
                transition(source, target)

    def test_terminal_states(self):
        for name in ("confirmed", "ignored", "dead"):
            self.assertEqual(ALLOWED_TRANSITIONS[name], ())
        self.assertFalse(can_transition("unknown", "stored"))


class MappingBoundaryTests(unittest.TestCase):
    def test_raw_payload_to_unified(self):
        message = to_unified("dingtalk", RAW)
        self.assertEqual(message["platform_event_id"], "evt-qa-001")
        self.assertEqual(message["content"]["text"], "请确认发货清单")
        schema.validate_message(message)

    def test_normalized_message_passthrough(self):
        sample = sample_inbound("dingtalk", "evt-qa-002")
        self.assertEqual(to_unified("dingtalk", sample), sample)

    def test_platform_mismatch(self):
        with self.assertRaises(MappingError):
            to_unified("feishu", sample_inbound("dingtalk", "evt-qa-003"))

    def test_invalid_payloads(self):
        bad_payloads = (
            "not-a-dict",
            {"bad": "payload"},
            {"event_id": "e", "conversation_id": "c"},
            dict(RAW, conversation_type="channel"),
            dict(RAW, message_type="video"),
            dict(RAW, schema_version="1.0.0", conversation="bad"),
        )
        for payload in bad_payloads:
            with self.subTest(payload=payload), self.assertRaises(MappingError):
                to_unified("dingtalk", payload)

    def test_outbound_generates_and_preserves_request_id(self):
        message = to_unified("dingtalk", RAW)
        outbound = to_outbound(message)
        self.assertTrue(outbound["client_request_id"])
        self.assertEqual(outbound["text"], "请确认发货清单")
        message["client_request_id"] = "req-qa-fixed"
        self.assertEqual(to_outbound(message)["client_request_id"], "req-qa-fixed")

    def test_outbound_recipient_fallback(self):
        message = to_unified("dingtalk", RAW)
        message["recipient"] = {"platform_user_id": "recipient-qa", "display_name": None}
        self.assertEqual(to_outbound(message)["recipient"], "recipient-qa")


class RouterBoundaryTests(unittest.TestCase):
    def test_register_and_route(self):
        seen = []
        router_instance = MessageRouter()
        router_instance.register("dingtalk", "text", lambda item: seen.append(item["message_id"]))
        router_instance.route({"platform": "dingtalk", "message_type": "text", "message_id": 7})
        self.assertEqual(seen, [7])
        self.assertEqual(router_instance.registered_routes(), [("dingtalk", "text")])

    def test_unknown_route(self):
        router_instance = MessageRouter()
        with self.assertRaises(UnknownRoute):
            router_instance.route({"platform": "feishu", "message_type": "text", "message_id": 1})


class StoreBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.store = MessageStore(":memory:")
        self.addCleanup(self.store.close)

    def test_insert_count_and_message(self):
        result = self.store.insert_inbound(sample_inbound("dingtalk", "evt-store-1"))
        self.assertTrue(result["inserted"])
        self.assertEqual(self.store.count_messages(), 1)
        self.assertEqual(self.store.get_message(result["message_id"])["status"], "received")

    def test_duplicate_insert_is_idempotent(self):
        first = self.store.insert_inbound(sample_inbound("dingtalk", "evt-store-2"))
        second = self.store.insert_inbound(sample_inbound("dingtalk", "evt-store-2"))
        self.assertFalse(second["inserted"])
        self.assertTrue(second["duplicate"])
        self.assertEqual(first["message_id"], second["message_id"])
        self.assertEqual(self.store.count_messages(), 1)

    def test_missing_event_id(self):
        data = sample_inbound()
        data["platform_event_id"] = None
        with self.assertRaises(ValueError):
            self.store.insert_inbound(data)

    def test_update_status_and_history(self):
        result = self.store.insert_inbound(sample_inbound("dingtalk", "evt-store-3"))
        message_id = result["message_id"]
        updated = self.store.update_status(message_id, "received", "stored", 0, "qa", "入库")
        self.assertEqual(updated["version"], 1)
        self.assertEqual([row["to_status"] for row in self.store.history(message_id)], ["received", "stored"])
        self.assertEqual(self.store.cursor(), self.store.history(message_id)[-1]["id"])

    def test_illegal_transition(self):
        result = self.store.insert_inbound(sample_inbound("dingtalk", "evt-store-4"))
        with self.assertRaises(TransitionError):
            self.store.update_status(result["message_id"], "received", "confirmed", 0, "qa", "skip")

    def test_version_conflict(self):
        result = self.store.insert_inbound(sample_inbound("dingtalk", "evt-store-5"))
        with self.assertRaises(VersionConflict):
            self.store.update_status(result["message_id"], "received", "stored", 99, "qa", "wrong")

    def test_missing_message(self):
        with self.assertRaises(KeyError):
            self.store.get_message(999999)

    def test_outbox_and_duplicate_reply(self):
        result = self.store.insert_inbound(sample_inbound("dingtalk", "evt-store-6"))
        message_id = result["message_id"]
        self.assertGreater(self.store.add_outbox_event(message_id, "req-1", {"text": "a"}), 0)
        with self.assertRaises(DuplicateReply):
            self.store.add_outbox_event(message_id, "req-1", {"text": "b"})

    def test_file_backed_reopen(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "qa.db")
            first = MessageStore(path)
            first.insert_inbound(sample_inbound("dingtalk", "evt-store-file"))
            first.close()
            reopened = MessageStore(path)
            try:
                self.assertEqual(reopened.count_messages(), 1)
            finally:
                reopened.close()


if __name__ == "__main__":
    unittest.main()
