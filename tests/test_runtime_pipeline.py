"""实时装配的离线单测：入口 -> 归一化 -> 入库 -> 回复 -> 发送 -> 状态回流。

边界：全部使用 Mock transport 与伪造事件，不连接任何平台、不读取真实凭证；
Mock 通过不代表平台侧真实收发通过（真实证据另见运行日志与交接文档）。
"""

import json
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from connectors.dingtalk_adapter import DingTalkAdapter  # noqa: E402
from connectors.feishu_adapter import FeishuAdapter  # noqa: E402
from src.runtime.hub import EventHub  # noqa: E402
from src.runtime.ingress import Ingress  # noqa: E402
from src.runtime.outbox import OutboxSender  # noqa: E402
from src.runtime.repo import RuntimeRepo  # noqa: E402


def dingtalk_event(**overrides):
    event = {
        "msgId": "msg-dt-1",
        "senderId": "$:LWCP_v1:$encrypted-sender",
        "senderStaffId": "staff-real-1",
        "senderNick": "测试同事",
        "conversationType": "1",
        "conversationId": "cid-direct-1",
        "sessionWebhook": "https://oapi.dingtalk.com/robot/sendBySession?session=abc",
        "createAt": 1790000000000,
        "text": {"content": "帮我确认发货清单"},
    }
    event.update(overrides)
    return event


def feishu_event(**overrides):
    event = {
        "message_id": "om_feishu_1",
        "chat_id": "oc_group_1",
        "chat_type": "group",
        "message_type": "text",
        "content": "{\"text\":\"请确认今天的排班\"}",
        "create_time": "1790000000000",
        "sender": {"sender_id": {"open_id": "ou_test_1", "user_id": "user_1"}},
        "sender_name": "",
    }
    event.update(overrides)
    return event


class Capture:
    def __init__(self, response):
        self.response = response
        self.payloads = []

    def __call__(self, payload):
        self.payloads.append(payload)
        return self.response


def build(platform, transport):
    repo = RuntimeRepo(":memory:")
    hub = EventHub()
    if platform == "dingtalk":
        adapter = DingTalkAdapter(
            credentials={"client_id": "robot-test", "signing_key": ""},
            transport=transport,
            max_attempts=1,
        )
    else:
        adapter = FeishuAdapter(
            credentials={"app_id": "cli-test", "webhook_sign_key": ""},
            transport=transport,
            max_attempts=1,
        )
    adapters = {platform: adapter}
    ingress = Ingress(repo, hub, adapters)
    outbox = OutboxSender(repo, adapters, hub)
    return repo, ingress, outbox


class DingTalkLivePathTests(unittest.TestCase):
    def test_direct_message_ingest_and_page_reply_via_batch_send(self):
        transport = Capture({
            "errcode": 0,
            "errmsg": "ok",
            "http_status": 200,
            "processQueryKey": "pq-1",
            "invalidStaffIdList": [],
            "filteredStaffIdList": [],
            "flowControlledStaffIdList": [],
        })
        repo, ingress, outbox = build("dingtalk", transport)
        result = ingress.handle("dingtalk", dingtalk_event())
        self.assertEqual(result["result"], "accepted")
        message_id = result["message_id"]

        listed = repo.list_messages()
        self.assertEqual(len(listed["items"]), 1)
        self.assertEqual(listed["items"][0]["platform"], "dingtalk")
        self.assertEqual(listed["items"][0]["content_text"], "帮我确认发货清单")

        repo.accept_reply(message_id, "已确认，今天 18:00 前发出", "web-1-000001")
        outbox.send(message_id)

        payload = transport.payloads[-1]
        self.assertEqual(payload["channel"], "robot_chat")
        self.assertEqual(payload["body"]["robotCode"], "robot-test")
        self.assertEqual(payload["body"]["userIds"], ["staff-real-1"])
        # 发送的必须是页面填写的回复正文，而不是原始入站文本
        reply_text = json.loads(payload["body"]["msgParam"])["content"]
        self.assertEqual(reply_text, "已确认，今天 18:00 前发出")

        message = repo.get_message(message_id)
        self.assertEqual(message["status"], "replied")
        history = repo.detail(message_id)["status_history"]
        self.assertIn("invalidStaffIdList=[]", history[-1]["reason"])
        self.assertIn("processQueryKey=pq-1", history[-1]["reason"])

    def test_group_message_replies_through_session_webhook(self):
        transport = Capture({"errcode": 0, "errmsg": "ok"})
        repo, ingress, outbox = build("dingtalk", transport)
        result = ingress.handle(
            "dingtalk",
            dingtalk_event(
                msgId="msg-dt-group-1",
                conversationType="2",
                conversationId="cid-group-1",
                text={"content": "群里 @机器人 的消息"},
            ),
        )
        message_id = result["message_id"]
        repo.accept_reply(message_id, "收到", "web-2-000001")
        outbox.send(message_id)

        payload = transport.payloads[-1]
        self.assertEqual(payload["channel"], "session_webhook")
        self.assertTrue(payload["url"].startswith("https://oapi.dingtalk.com/"))
        self.assertEqual(repo.get_message(message_id)["status"], "replied")

    def test_missing_staff_id_fails_closed_without_sending(self):
        transport = Capture({"errcode": 0})
        repo, ingress, outbox = build("dingtalk", transport)
        result = ingress.handle("dingtalk", dingtalk_event(senderStaffId=""))
        message_id = result["message_id"]
        repo.accept_reply(message_id, "收到", "web-3-000001")
        outcome = outbox.send(message_id)

        self.assertFalse(outcome["ok"])
        self.assertEqual(transport.payloads, [])
        self.assertEqual(repo.get_message(message_id)["status"], "send_failed")

    def test_failed_send_can_be_retried(self):
        transport = Capture({"errcode": 88, "errmsg": "flow controlled"})
        repo, ingress, outbox = build("dingtalk", transport)
        result = ingress.handle("dingtalk", dingtalk_event(msgId="msg-dt-3"))
        message_id = result["message_id"]
        repo.accept_reply(message_id, "第一次", "web-4-000001")
        outbox.send(message_id)
        self.assertEqual(repo.get_message(message_id)["status"], "send_failed")

        transport.response = {
            "errcode": 0, "errmsg": "ok", "processQueryKey": "pq-2",
            "invalidStaffIdList": [], "filteredStaffIdList": [], "flowControlledStaffIdList": [],
        }
        repo.mark_retrying(message_id)
        outbox.send(message_id)
        self.assertEqual(repo.get_message(message_id)["status"], "replied")


class FeishuLivePathTests(unittest.TestCase):
    def test_group_message_ingest_and_reply(self):
        transport = Capture({
            "code": 0,
            "msg": "success",
            "http_status": 200,
            "data": {"message_id": "om_reply_1"},
        })
        repo, ingress, outbox = build("feishu", transport)
        result = ingress.handle("feishu", feishu_event())
        self.assertEqual(result["result"], "accepted")
        message_id = result["message_id"]

        item = repo.list_messages()["items"][0]
        self.assertEqual(item["conversation"]["conversation_type"], "group")

        repo.accept_reply(message_id, "排班已确认", "web-5-000001")
        outbox.send(message_id)

        payload = transport.payloads[-1]
        self.assertEqual(payload["channel"], "reply")
        self.assertEqual(payload["message_id"], "om_feishu_1")
        self.assertEqual(payload["url"], "im/v1/messages/om_feishu_1/reply")
        self.assertEqual(repo.get_message(message_id)["status"], "replied")
        self.assertIn("msg=success", repo.detail(message_id)["status_history"][-1]["reason"])


class IngressBoundaryTests(unittest.TestCase):
    def test_duplicate_event_is_ignored(self):
        repo, ingress, _ = build("dingtalk", Capture({"errcode": 0}))
        first = ingress.handle("dingtalk", dingtalk_event())
        second = ingress.handle("dingtalk", dingtalk_event())
        self.assertEqual(first["result"], "accepted")
        self.assertEqual(second["result"], "duplicate")
        self.assertEqual(len(repo.list_messages()["items"]), 1)

    def test_invalid_event_is_rejected_not_fabricated(self):
        repo, ingress, _ = build("dingtalk", Capture({"errcode": 0}))
        broken = dingtalk_event()
        broken.pop("msgId")
        result = ingress.handle("dingtalk", broken)
        self.assertEqual(result["result"], "parse_failed")
        self.assertEqual(repo.list_messages()["items"], [])

    def test_missing_adapter_fails_closed(self):
        repo = RuntimeRepo(":memory:")
        ingress = Ingress(repo, EventHub(), {})
        self.assertEqual(ingress.handle("feishu", feishu_event())["result"], "adapter_missing")


if __name__ == "__main__":
    unittest.main()
