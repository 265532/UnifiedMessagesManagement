"""IM-04 钉钉 Adapter 离线单测。

所有用例使用 Mock transport 与本地注入配置，不连接任何平台网关、不读取
真实凭证、不向真人发消息。**Mock 通过不等于 M1/M2 通过**，也不等于
真实测试企业收发成功或 IM-04 已验收；真实证据须另行归档。
"""

import sys
import unittest
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from connectors.dingtalk_adapter import (  # noqa: E402
    AdapterError,
    CredentialsMissing,
    DingTalkAdapter,
    PlatformRejected,
    TokenCache,
    sign_webhook,
)
from src.core.mapping import MappingError, to_outbound, to_unified  # noqa: E402

FIXED_CLOCK = 1764475200.0
FIXED_MS = str(int(FIXED_CLOCK * 1000))
TEST_SIGNING_KEY = "unit-test-only"
CREDENTIALS = {"signing_key": TEST_SIGNING_KEY, "client_id": "unit-robot-code"}
SESSION_URL = "https://example.invalid/session/unit"


def make_event(**overrides):
    event = {
        "msgId": "msg-unit-001",
        "conversationType": "1",
        "conversationId": "cid-unit-001",
        "senderId": "encrypted-sender-001",
        "senderNick": "测试账号",
        "text": {"content": "你好"},
        "createAt": FIXED_MS,
        "sessionWebhook": SESSION_URL,
    }
    event.update(overrides)
    return event


def make_outbound(**overrides):
    outbound = {
        "platform": "dingtalk",
        "conversation_id": "cid-unit-001",
        "recipient": "real-user-id-001",
        "message_type": "text",
        "text": "你好呀，我是多平台智能连接机器人",
        "client_request_id": "req-unit-001",
        "platform_event_id": "msg-unit-001",
        "reply_to": None,
        "channel": "session_webhook",
        "session_webhook": SESSION_URL,
    }
    outbound.update(overrides)
    return outbound


class NormalizeTests(unittest.TestCase):
    def test_normalize_extracts_event_id_text_and_direct_conversation(self):
        normalized = DingTalkAdapter(credentials=CREDENTIALS).normalize(make_event())
        self.assertEqual(normalized["event_id"], "msg-unit-001")
        self.assertEqual(normalized["text"], "你好")
        self.assertEqual(normalized["conversation_type"], "direct")
        self.assertEqual(normalized["platform_message_id"], "msg-unit-001")
        self.assertEqual(normalized["sender_name"], "测试账号")

    def test_normalize_maps_group_conversation_type(self):
        normalized = DingTalkAdapter(credentials=CREDENTIALS).normalize(
            make_event(conversationType="2")
        )
        self.assertEqual(normalized["conversation_type"], "group")

    def test_normalize_rejects_missing_msgid_and_empty_text(self):
        adapter = DingTalkAdapter(credentials=CREDENTIALS)
        with self.assertRaises(AdapterError):
            adapter.normalize(make_event(msgId=""))
        with self.assertRaises(AdapterError):
            adapter.normalize(make_event(text={"content": "   "}))
        with self.assertRaises(AdapterError):
            adapter.normalize("not-an-object")

    def test_normalize_rejects_missing_sender_and_fabricated_timestamp(self):
        adapter = DingTalkAdapter(credentials=CREDENTIALS)
        with self.assertRaises(AdapterError):
            adapter.normalize(make_event(senderId=""))
        with self.assertRaises(AdapterError):
            adapter.normalize(make_event(createAt=None))
        with self.assertRaises(AdapterError):
            adapter.normalize(make_event(createAt="not-a-number"))

    def test_duplicate_event_id_is_idempotent_for_same_payload(self):
        adapter = DingTalkAdapter(credentials=CREDENTIALS)
        first = adapter.normalize(make_event())
        second = adapter.normalize(make_event())
        self.assertEqual(first["event_id"], second["event_id"])
        self.assertEqual(first, second)
        other = adapter.normalize(make_event(msgId="msg-unit-002"))
        self.assertNotEqual(first["event_id"], other["event_id"])

    def test_normalize_feeds_frozen_message_contract(self):
        adapter = DingTalkAdapter(credentials=CREDENTIALS)
        unified = to_unified("dingtalk", adapter.normalize(make_event()))
        self.assertEqual(unified["platform"], "dingtalk")
        self.assertEqual(unified["platform_event_id"], "msg-unit-001")
        self.assertEqual(unified["content"]["text"], "你好")
        self.assertEqual(unified["conversation"]["conversation_type"], "direct")
        with self.assertRaises(MappingError):
            to_unified("dingtalk", {"event_id": "x"})


class SendPayloadTests(unittest.TestCase):
    def test_build_send_payload_session_webhook_uses_original_route(self):
        adapter = DingTalkAdapter(credentials=CREDENTIALS, clock=lambda: FIXED_CLOCK)
        payload = adapter.build_send_payload(make_outbound())
        self.assertEqual(payload["channel"], "session_webhook")
        self.assertEqual(payload["url"], SESSION_URL)
        self.assertEqual(payload["body"]["text"]["content"], "你好呀，我是多平台智能连接机器人")

    def test_build_send_payload_webhook_adds_hmac_signature(self):
        adapter = DingTalkAdapter(credentials=CREDENTIALS, clock=lambda: FIXED_CLOCK)
        payload = adapter.build_send_payload(make_outbound(channel="webhook"))
        self.assertEqual(payload["timestamp"], FIXED_MS)
        self.assertEqual(payload["sign"], sign_webhook(TEST_SIGNING_KEY, FIXED_MS))
        self.assertEqual(payload["sign_urlencoded"], quote(payload["sign"], safe=""))

    def test_build_send_payload_robot_chat_requires_real_user_id(self):
        adapter = DingTalkAdapter(credentials=CREDENTIALS, clock=lambda: FIXED_CLOCK)
        payload = adapter.build_send_payload(make_outbound(channel="robot_chat"))
        self.assertEqual(payload["body"]["userIds"], ["real-user-id-001"])
        self.assertEqual(payload["body"]["robotCode"], "unit-robot-code")
        with self.assertRaises(AdapterError):
            adapter.build_send_payload(make_outbound(channel="robot_chat", recipient=""))

    def test_build_send_payload_fails_closed_without_signing_key(self):
        adapter = DingTalkAdapter(credentials={}, clock=lambda: FIXED_CLOCK)
        with self.assertRaises(CredentialsMissing):
            adapter.build_send_payload(make_outbound(channel="webhook"))

    def test_build_send_payload_rejects_empty_text_and_missing_request_id(self):
        adapter = DingTalkAdapter(credentials=CREDENTIALS, clock=lambda: FIXED_CLOCK)
        with self.assertRaises(AdapterError):
            adapter.build_send_payload(make_outbound(text=""))
        with self.assertRaises(AdapterError):
            adapter.build_send_payload(make_outbound(client_request_id=""))
        with self.assertRaises(AdapterError):
            adapter.build_send_payload(make_outbound(channel="unknown"))

    def test_round_trip_from_normalize_to_unified_to_outbound_to_send(self):
        adapter = DingTalkAdapter(credentials=CREDENTIALS, clock=lambda: FIXED_CLOCK)
        normalized = adapter.normalize(make_event())
        unified = to_unified("dingtalk", normalized)
        outbound = to_outbound(unified)
        outbound["channel"] = "session_webhook"
        outbound["session_webhook"] = normalized["session_webhook"]
        outbound["text"] = "收到"
        payload = adapter.build_send_payload(outbound)
        self.assertEqual(payload["client_request_id"], outbound["client_request_id"])
        self.assertEqual(payload["url"], normalized["session_webhook"])
        self.assertEqual(payload["body"]["text"]["content"], "收到")


class SignatureTests(unittest.TestCase):
    def test_verify_signature_accepts_valid_and_urlencoded_signature(self):
        adapter = DingTalkAdapter(credentials=CREDENTIALS, clock=lambda: FIXED_CLOCK)
        expected = sign_webhook(TEST_SIGNING_KEY, FIXED_MS)
        self.assertTrue(adapter.verify_signature(
            {"timestamp": FIXED_MS, "sign": expected}, b"{}"))
        self.assertTrue(adapter.verify_signature(
            {"timestamp": FIXED_MS, "sign": quote(expected, safe="")}, b"{}"))

    def test_verify_signature_rejects_wrong_key_missing_and_stale_timestamp(self):
        adapter = DingTalkAdapter(credentials=CREDENTIALS, clock=lambda: FIXED_CLOCK)
        expected = sign_webhook(TEST_SIGNING_KEY, FIXED_MS)
        self.assertFalse(adapter.verify_signature(
            {"timestamp": FIXED_MS, "sign": "wrong"}, b"{}"))
        self.assertFalse(adapter.verify_signature({}, b"{}"))
        self.assertFalse(adapter.verify_signature(
            {"timestamp": str(int(FIXED_CLOCK * 1000) - 400000), "sign": expected}, b"{}"))
        self.assertFalse(adapter.verify_signature(
            {"timestamp": "abc", "sign": expected}, b"{}"))
        no_key = DingTalkAdapter(credentials={}, clock=lambda: FIXED_CLOCK)
        self.assertFalse(no_key.verify_signature(
            {"timestamp": FIXED_MS, "sign": expected}, b"{}"))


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
        adapter = DingTalkAdapter(credentials=CREDENTIALS, clock=lambda: FIXED_CLOCK)
        with self.assertRaises(CredentialsMissing):
            adapter.get_access_token()


class SendTests(unittest.TestCase):
    def test_send_returns_ok_on_errcode_zero_with_mock_transport(self):
        seen = []

        def mock_transport(payload):
            seen.append(payload)
            return {"errcode": 0, "errmsg": "ok"}

        adapter = DingTalkAdapter(
            credentials=CREDENTIALS, transport=mock_transport, clock=lambda: FIXED_CLOCK
        )
        result = adapter.send(adapter.build_send_payload(make_outbound()))
        self.assertTrue(result["ok"])
        self.assertEqual(result["attempts"], 1)
        self.assertEqual(result["client_request_id"], "req-unit-001")
        self.assertEqual(len(seen), 1)

    def test_send_retries_and_reports_failure_with_mock_transport(self):
        calls = []

        def mock_transport(payload):
            calls.append(payload["client_request_id"])
            return {"errcode": 310000, "errmsg": "rate limited"}

        adapter = DingTalkAdapter(
            credentials=CREDENTIALS, transport=mock_transport,
            clock=lambda: FIXED_CLOCK, max_attempts=2,
        )
        result = adapter.send(adapter.build_send_payload(make_outbound()))
        self.assertFalse(result["ok"])
        self.assertEqual(result["attempts"], 2)
        self.assertEqual(len(calls), 2)
        self.assertEqual(len(result["failures"]), 2)

    def test_send_fails_closed_without_transport_and_without_request_id(self):
        adapter = DingTalkAdapter(credentials=CREDENTIALS, clock=lambda: FIXED_CLOCK)
        with self.assertRaises(CredentialsMissing):
            adapter.send(adapter.build_send_payload(make_outbound()))
        with self.assertRaises(AdapterError):
            adapter.send({"body": {}})
        with self.assertRaises(AdapterError):
            adapter.send("not-a-dict")

    def test_send_rejects_non_object_platform_response(self):
        adapter = DingTalkAdapter(
            credentials=CREDENTIALS, transport=lambda payload: "boom",
            clock=lambda: FIXED_CLOCK,
        )
        with self.assertRaises(PlatformRejected):
            adapter.send(adapter.build_send_payload(make_outbound()))


if __name__ == "__main__":
    unittest.main()
