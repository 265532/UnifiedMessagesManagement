"""IM-03 飞书 Adapter 离线单测。

所有用例使用 Mock transport 与本地注入配置，不连接任何平台网关、不读取
真实凭证、不向真人发消息。**Mock 通过不等于 M1/M2 通过**，也不等于
真实测试企业收发成功或 IM-03 已验收；真实证据须另行归档。
"""

import hashlib
import hmac
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from connectors.feishu_adapter import (  # noqa: E402
    AdapterError,
    CredentialsMissing,
    FeishuAdapter,
    PlatformRejected,
    TokenCache,
    sign_webhook,
)
from src.core.mapping import MappingError, to_outbound, to_unified  # noqa: E402

FIXED_CLOCK = 1764478800.0
FIXED_MS = str(int(FIXED_CLOCK * 1000))
TEST_SIGN_KEY = "unit-test-only"
CREDENTIALS = {
    "app_id": "unit-app-id",
    "callback_token": "unit-callback-token",
    "webhook_sign_key": TEST_SIGN_KEY,
}
MESSAGE_KEYS = {"message_id", "chat_id", "chat_type", "content", "create_time"}


def make_event(**overrides):
    event = {
        "event": {
            "message": {
                "message_id": "om-unit-001",
                "chat_id": "oc-unit-001",
                "chat_type": "p2p",
                "message_type": "text",
                "content": json.dumps({"text": "你好"}),
                "create_time": FIXED_MS,
            },
            "sender": {"sender_id": {"user_id": "ou-unit-001"}},
        },
        "sender_name": "测试账号",
    }
    for key, value in overrides.items():
        if key in MESSAGE_KEYS:
            event["event"]["message"][key] = value
        elif key == "sender_id":
            event["event"]["sender"]["sender_id"]["user_id"] = value
        else:
            event[key] = value
    return event


def make_outbound(**overrides):
    outbound = {
        "platform": "feishu",
        "conversation_id": "oc-unit-001",
        "recipient": "ou-unit-001",
        "message_type": "text",
        "text": "你好呀，我是多平台智能连接机器人",
        "client_request_id": "req-unit-001",
        "platform_event_id": "om-unit-001",
        "reply_to": "om-unit-001",
        "channel": "reply",
    }
    outbound.update(overrides)
    return outbound


class NormalizeTests(unittest.TestCase):
    def test_normalize_extracts_message_id_text_and_direct_conversation(self):
        normalized = FeishuAdapter(credentials=CREDENTIALS).normalize(make_event())
        self.assertEqual(normalized["event_id"], "om-unit-001")
        self.assertEqual(normalized["text"], "你好")
        self.assertEqual(normalized["conversation_type"], "direct")
        self.assertEqual(normalized["platform_message_id"], "om-unit-001")
        self.assertEqual(normalized["reply_to"], "om-unit-001")

    def test_normalize_maps_group_chat_type(self):
        normalized = FeishuAdapter(credentials=CREDENTIALS).normalize(
            make_event(chat_type="group")
        )
        self.assertEqual(normalized["conversation_type"], "group")

    def test_normalize_rejects_missing_ids_and_empty_content(self):
        adapter = FeishuAdapter(credentials=CREDENTIALS)
        with self.assertRaises(AdapterError):
            adapter.normalize(make_event(message_id=""))
        with self.assertRaises(AdapterError):
            adapter.normalize(make_event(chat_id=""))
        with self.assertRaises(AdapterError):
            adapter.normalize(make_event(sender_id=""))
        with self.assertRaises(AdapterError):
            adapter.normalize(make_event(content=json.dumps({"text": "   "})))
        with self.assertRaises(AdapterError):
            adapter.normalize("not-an-object")

    def test_normalize_rejects_fabricated_timestamp(self):
        adapter = FeishuAdapter(credentials=CREDENTIALS)
        with self.assertRaises(AdapterError):
            adapter.normalize(make_event(create_time=None))
        with self.assertRaises(AdapterError):
            adapter.normalize(make_event(create_time="not-a-number"))

    def test_duplicate_message_id_is_idempotent_for_same_payload(self):
        adapter = FeishuAdapter(credentials=CREDENTIALS)
        first = adapter.normalize(make_event())
        second = adapter.normalize(make_event())
        self.assertEqual(first["event_id"], second["event_id"])
        self.assertEqual(first, second)
        other = adapter.normalize(make_event(message_id="om-unit-002"))
        self.assertNotEqual(first["event_id"], other["event_id"])

    def test_normalize_feeds_frozen_message_contract(self):
        adapter = FeishuAdapter(credentials=CREDENTIALS)
        unified = to_unified("feishu", adapter.normalize(make_event()))
        self.assertEqual(unified["platform"], "feishu")
        self.assertEqual(unified["platform_event_id"], "om-unit-001")
        self.assertEqual(unified["content"]["text"], "你好")
        self.assertEqual(unified["conversation"]["conversation_type"], "direct")
        with self.assertRaises(MappingError):
            to_unified("feishu", {"event_id": "x"})


class SendPayloadTests(unittest.TestCase):
    def test_build_send_payload_reply_uses_original_message_id(self):
        adapter = FeishuAdapter(credentials=CREDENTIALS, clock=lambda: FIXED_CLOCK)
        payload = adapter.build_send_payload(make_outbound())
        self.assertEqual(payload["channel"], "reply")
        self.assertEqual(payload["url"], "im/v1/messages/om-unit-001/reply")
        self.assertIn("你好呀", payload["body"]["content"])

    def test_build_send_payload_im_send_requires_open_id(self):
        adapter = FeishuAdapter(credentials=CREDENTIALS, clock=lambda: FIXED_CLOCK)
        payload = adapter.build_send_payload(make_outbound(channel="im_send"))
        self.assertEqual(payload["receive_id"], "ou-unit-001")
        self.assertIn("receive_id_type=open_id", payload["url"])
        with self.assertRaises(AdapterError):
            adapter.build_send_payload(make_outbound(channel="im_send", recipient=""))

    def test_build_send_payload_webhook_adds_hmac_signature(self):
        adapter = FeishuAdapter(credentials=CREDENTIALS, clock=lambda: FIXED_CLOCK)
        payload = adapter.build_send_payload(make_outbound(channel="webhook"))
        timestamp = str(int(FIXED_CLOCK))
        self.assertEqual(payload["timestamp"], timestamp)
        self.assertEqual(payload["sign"], sign_webhook(TEST_SIGN_KEY, timestamp))
        self.assertEqual(payload["body"]["sign"], payload["sign"])

    def test_build_send_payload_fails_closed_without_signing_key(self):
        adapter = FeishuAdapter(credentials={}, clock=lambda: FIXED_CLOCK)
        with self.assertRaises(CredentialsMissing):
            adapter.build_send_payload(make_outbound(channel="webhook"))

    def test_build_send_payload_rejects_empty_text_and_missing_request_id(self):
        adapter = FeishuAdapter(credentials=CREDENTIALS, clock=lambda: FIXED_CLOCK)
        with self.assertRaises(AdapterError):
            adapter.build_send_payload(make_outbound(text=""))
        with self.assertRaises(AdapterError):
            adapter.build_send_payload(make_outbound(client_request_id=""))
        with self.assertRaises(AdapterError):
            adapter.build_send_payload(make_outbound(channel="unknown"))

    def test_round_trip_from_normalize_to_unified_to_outbound_to_send(self):
        adapter = FeishuAdapter(credentials=CREDENTIALS, clock=lambda: FIXED_CLOCK)
        normalized = adapter.normalize(make_event())
        unified = to_unified("feishu", normalized)
        outbound = to_outbound(unified)
        outbound["channel"] = "reply"
        outbound["reply_to"] = normalized["reply_to"]
        outbound["text"] = "收到"
        payload = adapter.build_send_payload(outbound)
        self.assertEqual(payload["client_request_id"], outbound["client_request_id"])
        self.assertEqual(payload["message_id"], "om-unit-001")
        self.assertIn("收到", payload["body"]["content"])


class SignatureTests(unittest.TestCase):
    def test_verify_signature_accepts_valid_token_and_signature(self):
        adapter = FeishuAdapter(credentials=CREDENTIALS, clock=lambda: FIXED_CLOCK)
        body = b'{"event":"x"}'
        timestamp = str(int(FIXED_CLOCK))
        expected = hmac.new(
            f"{timestamp}\n{CREDENTIALS['callback_token']}".encode("utf-8"),
            body, hashlib.sha256,
        ).hexdigest()
        headers = {
            "x-lark-request-token": CREDENTIALS["callback_token"],
            "x-lark-request-timestamp": timestamp,
            "x-lark-signature": expected,
        }
        self.assertTrue(adapter.verify_signature(headers, body))
        self.assertTrue(adapter.verify_signature(
            {"x-lark-request-token": CREDENTIALS["callback_token"]}, body))

    def test_verify_signature_rejects_wrong_token_missing_and_stale_timestamp(self):
        adapter = FeishuAdapter(credentials=CREDENTIALS, clock=lambda: FIXED_CLOCK)
        body = b'{"event":"x"}'
        self.assertFalse(adapter.verify_signature(
            {"x-lark-request-token": "wrong"}, body))
        self.assertFalse(adapter.verify_signature({}, body))
        no_config = FeishuAdapter(credentials={}, clock=lambda: FIXED_CLOCK)
        self.assertFalse(no_config.verify_signature(
            {"x-lark-request-token": CREDENTIALS["callback_token"]}, body))
        stale = str(int(FIXED_CLOCK) - 400)
        self.assertFalse(adapter.verify_signature({
            "x-lark-request-token": CREDENTIALS["callback_token"],
            "x-lark-request-timestamp": stale,
            "x-lark-signature": "whatever",
        }, body))


class TokenTests(unittest.TestCase):
    def test_token_cache_refreshes_before_expiry_and_rejects_bad_response(self):
        clock = {"now": FIXED_CLOCK}
        calls = []

        def provider():
            calls.append(clock["now"])
            return {"token": "mock-token-value", "expires_in": 7200}

        cache = TokenCache(provider, clock=lambda: clock["now"])
        self.assertEqual(cache.get(), "mock-token-value")
        clock["now"] += 100
        self.assertEqual(cache.get(), "mock-token-value")
        self.assertEqual(len(calls), 1)
        clock["now"] += 7200
        self.assertEqual(cache.get(), "mock-token-value")
        self.assertEqual(len(calls), 2)
        with self.assertRaises(PlatformRejected):
            TokenCache(lambda: {"token": ""}, clock=lambda: clock["now"]).get()

    def test_access_token_fails_closed_without_provider(self):
        adapter = FeishuAdapter(credentials=CREDENTIALS, clock=lambda: FIXED_CLOCK)
        with self.assertRaises(CredentialsMissing):
            adapter.get_access_token()


class SendTests(unittest.TestCase):
    def test_send_returns_ok_on_code_zero_with_mock_transport(self):
        seen = []

        def mock_transport(payload):
            seen.append(payload)
            return {"code": 0, "msg": "success"}

        adapter = FeishuAdapter(
            credentials=CREDENTIALS, transport=mock_transport, clock=lambda: FIXED_CLOCK
        )
        result = adapter.send(adapter.build_send_payload(make_outbound()))
        self.assertTrue(result["ok"])
        self.assertEqual(result["code"], 0)
        self.assertEqual(result["attempts"], 1)
        self.assertEqual(len(seen), 1)

    def test_send_retries_and_reports_failure_with_mock_transport(self):
        calls = []

        def mock_transport(payload):
            calls.append(payload["client_request_id"])
            return {"code": 230001, "msg": "rate limited"}

        adapter = FeishuAdapter(
            credentials=CREDENTIALS, transport=mock_transport,
            clock=lambda: FIXED_CLOCK, max_attempts=2,
        )
        result = adapter.send(adapter.build_send_payload(make_outbound()))
        self.assertFalse(result["ok"])
        self.assertEqual(result["attempts"], 2)
        self.assertEqual(len(calls), 2)
        self.assertEqual(len(result["failures"]), 2)

    def test_send_fails_closed_without_transport_and_without_request_id(self):
        adapter = FeishuAdapter(credentials=CREDENTIALS, clock=lambda: FIXED_CLOCK)
        with self.assertRaises(CredentialsMissing):
            adapter.send(adapter.build_send_payload(make_outbound()))
        with self.assertRaises(AdapterError):
            adapter.send({"body": {}})
        with self.assertRaises(AdapterError):
            adapter.send("not-a-dict")

    def test_send_rejects_non_object_platform_response(self):
        adapter = FeishuAdapter(
            credentials=CREDENTIALS, transport=lambda payload: "boom",
            clock=lambda: FIXED_CLOCK,
        )
        with self.assertRaises(PlatformRejected):
            adapter.send(adapter.build_send_payload(make_outbound()))


if __name__ == "__main__":
    unittest.main()
