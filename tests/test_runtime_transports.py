"""平台 transport 的离线单测：token 字符串化、接收者列表折算、鉴权重试。

边界：全部使用 Mock ``post_json``，不发任何真实请求；Mock 通过不代表平台侧通过。
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import src.runtime.transports as transports  # noqa: E402


class FakeTokenProvider:
    def __init__(self, token="t-test", expires_in=7200):
        self.token = token
        self.expires_in = expires_in
        self.calls = 0

    def __call__(self):
        self.calls += 1
        return {"token": self.token, "expires_in": self.expires_in}


class Patch:
    """临时替换模块内 post_json 与 token provider。"""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.original_post = transports.post_json
        self.original_dingtalk = transports.DingTalkToken
        self.original_feishu = transports.FeishuToken

    def __enter__(self):
        def fake_post(url, body, headers=None, timeout=20.0):
            self.calls.append({"url": url, "body": body, "headers": headers or {}})
            return self.responses.pop(0)

        transports.post_json = fake_post
        self.dingtalk_token = FakeTokenProvider("dt-token")
        self.feishu_token = FakeTokenProvider("fs-token")
        transports.DingTalkToken = lambda *a, **k: self.dingtalk_token
        transports.FeishuToken = lambda *a, **k: self.feishu_token
        return self

    def __exit__(self, *exc):
        transports.post_json = self.original_post
        transports.DingTalkToken = self.original_dingtalk
        transports.FeishuToken = self.original_feishu


class DingTalkTransportTests(unittest.TestCase):
    def test_batch_send_header_is_string_and_lists_map_to_success(self):
        with Patch([(200, {
            "processQueryKey": "pq-1",
            "invalidStaffIdList": [],
            "filteredStaffIdList": [],
            "flowControlledStaffIdList": [],
        })]) as patch:
            transport = transports.make_dingtalk_transport("k", "s")
            response = transport({"channel": "robot_chat", "body": {"userIds": ["u1"]}})

        header = patch.calls[0]["headers"]["x-acs-dingtalk-access-token"]
        self.assertIsInstance(header, str)
        self.assertEqual(header, "dt-token")
        self.assertEqual(response["errcode"], 0)
        self.assertEqual(response["processQueryKey"], "pq-1")
        for name in transports.RECEIVER_LISTS:
            self.assertEqual(response[name], [])

    def test_non_empty_receiver_list_is_not_success(self):
        with Patch([(200, {
            "invalidStaffIdList": ["u1"],
            "filteredStaffIdList": [],
            "flowControlledStaffIdList": [],
        })]) as patch:
            transport = transports.make_dingtalk_transport("k", "s")
            response = transport({"channel": "robot_chat", "body": {}})

        self.assertNotEqual(response["errcode"], 0)
        self.assertEqual(response["invalidStaffIdList"], ["u1"])
        self.assertIsInstance(patch.calls[0]["headers"]["x-acs-dingtalk-access-token"], str)

    def test_session_webhook_passes_platform_errcode(self):
        with Patch([(200, {"errcode": 0, "errmsg": "ok"})]):
            transport = transports.make_dingtalk_transport("k", "s")
            response = transport({
                "channel": "session_webhook",
                "url": "https://example.invalid/session",
                "body": {"msgtype": "text"},
            })
        self.assertEqual(response["errcode"], 0)
        self.assertEqual(response["http_status"], 200)

    def test_token_is_cached_between_calls(self):
        with Patch([
            (200, {"processQueryKey": "p1", "invalidStaffIdList": [],
                   "filteredStaffIdList": [], "flowControlledStaffIdList": []}),
            (200, {"processQueryKey": "p2", "invalidStaffIdList": [],
                   "filteredStaffIdList": [], "flowControlledStaffIdList": []}),
        ]) as patch:
            transport = transports.make_dingtalk_transport("k", "s")
            transport({"channel": "robot_chat", "body": {}})
            transport({"channel": "robot_chat", "body": {}})
        self.assertEqual(patch.dingtalk_token.calls, 1)


class FeishuTransportTests(unittest.TestCase):
    def test_reply_uses_bearer_string_and_reports_success(self):
        with Patch([(200, {"code": 0, "msg": "success", "data": {"message_id": "om_2"}})]) as patch:
            transport = transports.make_feishu_transport("a", "s")
            response = transport({
                "channel": "reply",
                "url": "im/v1/messages/om_1/reply",
                "body": {"msg_type": "text"},
            })

        call = patch.calls[0]
        self.assertEqual(call["url"], "https://open.feishu.cn/open-apis/im/v1/messages/om_1/reply")
        self.assertEqual(call["headers"]["Authorization"], "Bearer fs-token")
        self.assertEqual(response["code"], 0)
        self.assertEqual(response["msg"], "success")

    def test_invalid_token_is_retried_once(self):
        with Patch([
            (400, {"code": 99991668, "msg": "Invalid access token"}),
            (200, {"code": 0, "msg": "success", "data": {"message_id": "om_2"}}),
        ]) as patch:
            transport = transports.make_feishu_transport("a", "s")
            response = transport({
                "channel": "reply",
                "url": "im/v1/messages/om_1/reply",
                "body": {"msg_type": "text"},
            })

        self.assertEqual(response["code"], 0)
        self.assertEqual(len(patch.calls), 2)
        self.assertEqual(patch.feishu_token.calls, 2)


if __name__ == "__main__":
    unittest.main()
