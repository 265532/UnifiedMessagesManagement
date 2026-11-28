"""统一消息 Schema 映射与异常分支单测。"""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.core import schema  # noqa: E402


class SchemaTests(unittest.TestCase):
    def test_sample_is_valid(self):
        message = schema.validate_message(schema.sample_inbound())
        self.assertEqual(message["platform"], "dingtalk")
        self.assertEqual(message["status"], "received")

    def test_missing_required_field(self):
        data = schema.sample_inbound()
        del data["sender"]
        with self.assertRaises(schema.ValidationError):
            schema.validate_message(data)

    def test_invalid_enum_value(self):
        data = schema.sample_inbound()
        data["message_type"] = "video"
        with self.assertRaises(schema.ValidationError):
            schema.validate_message(data)

    def test_unknown_top_level_field(self):
        data = schema.sample_inbound()
        data["unexpected"] = 1
        with self.assertRaises(schema.ValidationError):
            schema.validate_message(data)

    def test_non_object_payload(self):
        with self.assertRaises(schema.ValidationError):
            schema.validate_message(["not", "a", "dict"])

    def test_bad_conversation_and_sender(self):
        data = schema.sample_inbound()
        data["conversation"]["conversation_type"] = "channel"
        with self.assertRaises(schema.ValidationError):
            schema.validate_message(data)
        data = schema.sample_inbound()
        data["sender"] = {"display_name": "no id"}
        with self.assertRaises(schema.ValidationError):
            schema.validate_message(data)

    def test_wrapper_round_trip(self):
        wrapped = schema.UnifiedMessage(schema.sample_inbound())
        self.assertEqual(wrapped["platform"], wrapped.to_dict()["platform"])

    def test_enums_match_frozen_contract(self):
        contract = json.loads(
            (Path(__file__).resolve().parents[1] / "contracts" / "message.schema.json").read_text(
                encoding="utf-8"
            )
        )
        for key in ("platform", "message_type", "direction", "status"):
            self.assertEqual(
                set(schema.SCHEMA_ENUMS[key]), set(contract["properties"][key]["enum"])
            )


if __name__ == "__main__":
    unittest.main()
