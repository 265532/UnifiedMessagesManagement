"""PROD-02 文件发送双 Adapter 单测（Mock transport，不触网）。

覆盖：sampleFile/sampleImageMsg 与 msg_type=file/image 载荷构造、上传通道、
缺 media 标识失败关闭、outbox 媒体回复失败走 send_failed/retry 既有语义。
"""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from connectors.dingtalk_adapter import DingTalkAdapter, AdapterError as DTError  # noqa: E402
from connectors.feishu_adapter import FeishuAdapter, AdapterError as FSError  # noqa: E402
from src.runtime.outbox import OutboxSender  # noqa: E402
from src.runtime.repo import RuntimeRepo  # noqa: E402


def dt(transport=None):
    return DingTalkAdapter(credentials={"client_id": "robotTest"}, transport=transport)


def fs(transport=None):
    return FeishuAdapter(credentials={"webhook_sign_key": "signTest"}, transport=transport)


class DingTalkFilePayloadTest(unittest.TestCase):
    def test_file_robot_chat_payload(self):
        payload = dt().build_send_payload({
            "client_request_id": "req-file-0001", "channel": "robot_chat", "recipient": "staff1",
            "media": {"kind": "file", "media_id": "@mediaX", "file_name": "report.pdf", "file_type": "pdf"},
        })
        self.assertEqual(payload["body"]["msgKey"], "sampleFile")
        import json
        param = json.loads(payload["body"]["msgParam"])
        self.assertEqual(param["mediaId"], "@mediaX")
        self.assertEqual(param["fileName"], "report.pdf")
        self.assertEqual(param["fileType"], "pdf")

    def test_image_robot_chat_payload(self):
        import json
        payload = dt().build_send_payload({
            "client_request_id": "req-img-0001", "channel": "robot_chat", "recipient": "staff1",
            "media": {"kind": "image", "media_id": "@imgX"},
        })
        self.assertEqual(payload["body"]["msgKey"], "sampleImageMsg")
        self.assertEqual(json.loads(payload["body"]["msgParam"])["photoURL"], "@imgX")

    def test_file_on_webhook_fail_closed(self):
        with self.assertRaises(DTError):
            dt().build_send_payload({
                "client_request_id": "req-file-0002", "channel": "session_webhook",
                "session_webhook": "https://oapi.dingtalk.com/robot/sendBySession?session=x",
                "media": {"kind": "file", "media_id": "@m", "file_name": "a.pdf"},
            })

    def test_missing_media_id_fail_closed(self):
        with self.assertRaises(DTError):
            dt().build_send_payload({
                "client_request_id": "req-file-0003", "channel": "robot_chat", "recipient": "s",
                "media": {"kind": "file", "file_name": "a.pdf"},
            })


class FeishuFilePayloadTest(unittest.TestCase):
    def test_file_reply_payload(self):
        import json
        payload = fs().build_send_payload({
            "client_request_id": "req-file-0004", "channel": "reply", "reply_to": "om_x",
            "media": {"kind": "file", "file_key": "file_v3_x"},
        })
        self.assertEqual(payload["body"]["msg_type"], "file")
        self.assertEqual(json.loads(payload["body"]["content"])["file_key"], "file_v3_x")
        self.assertEqual(payload["url"], "im/v1/messages/om_x/reply")

    def test_image_im_send_payload(self):
        import json
        payload = fs().build_send_payload({
            "client_request_id": "req-img-0002", "channel": "im_send", "recipient": "ou_x",
            "media": {"kind": "image", "image_key": "img_v3_x"},
        })
        self.assertEqual(payload["body"]["msg_type"], "image")
        self.assertEqual(json.loads(payload["body"]["content"])["image_key"], "img_v3_x")

    def test_file_on_webhook_fail_closed(self):
        with self.assertRaises(FSError):
            fs().build_send_payload({
                "client_request_id": "req-file-0005", "channel": "webhook",
                "media": {"kind": "file", "file_key": "f"},
            })

    def test_missing_file_key_fail_closed(self):
        with self.assertRaises(FSError):
            fs().build_send_payload({
                "client_request_id": "req-file-0006", "channel": "reply", "reply_to": "om_x",
                "media": {"kind": "file"},
            })


class UploadMediaTest(unittest.TestCase):
    def test_dingtalk_upload_returns_media_id(self):
        transport = mock.Mock(return_value={"errcode": 0, "media_id": "@upX"})
        out = dt(transport).upload_media(b"%PDF-1.4 test", "file", "t.pdf")
        self.assertEqual(out["media_id"], "@upX")
        self.assertEqual(transport.call_args[0][0]["channel"], "media_upload")

    def test_dingtalk_upload_failure_raises(self):
        transport = mock.Mock(return_value={"errcode": 40004, "errmsg": "bad type"})
        with self.assertRaises(DTError):
            dt(transport).upload_media(b"x", "file", "t.exe")

    def test_feishu_upload_file_and_image(self):
        transport = mock.Mock(return_value={"code": 0, "data": {"file_key": "file_v3_u"}})
        self.assertEqual(fs(transport).upload_media(b"x", "file", "t.pdf")["file_key"], "file_v3_u")
        transport = mock.Mock(return_value={"code": 0, "data": {"image_key": "img_v3_u"}})
        self.assertEqual(fs(transport).upload_media(b"x", "image", "t.png")["image_key"], "img_v3_u")

    def test_empty_content_fail_closed(self):
        with self.assertRaises(FSError):
            fs(mock.Mock()).upload_media(b"", "file", "t.pdf")


class StubHub:
    def __init__(self):
        self.events = []

    def broadcast(self, event):
        self.events.append(event)


class StubFeishuAdapter:
    """Mock Adapter：第一次发送失败、重试成功，验证既有 send_failed/retry 语义。"""

    def __init__(self):
        self.calls = 0

    def build_send_payload(self, outbound):
        return {"channel": "reply", "client_request_id": outbound["client_request_id"],
                "body": {"msg_type": "file", "content": "{}"}, "url": "im/v1/messages/om/reply"}

    def send(self, payload):
        self.calls += 1
        if self.calls == 1:
            return {"ok": False, "reason": "media upload rejected"}
        return {"ok": True, "reason": "sent"}


class OutboxMediaFailureSemanticsTest(unittest.TestCase):
    def test_media_reply_send_failed_then_retry_replied(self):
        with tempfile.TemporaryDirectory() as td:
            repo = RuntimeRepo(str(Path(td) / "t.sqlite3"))
            unified = {
                "schema_version": "1.0", "platform": "feishu", "platform_event_id": "evt-file-1",
                "platform_message_id": "om_file_1", "direction": "inbound", "message_type": "text",
                "status": "displayed", "version": 1,
                "conversation": {"platform_conversation_id": "oc_file", "conversation_type": "group"},
                "sender": {"platform_user_id": "u_file", "display_name": "Owner"},
                "content": {"text": "请发文件"},
                "occurred_at": "2026-12-15T00:00:00+00:00",
            }
            try:
                mid = repo.store.insert_inbound(unified)["message_id"]
                repo.process(mid, 1)
                repo.accept_reply(mid, "附件如下", "req-media-0001",
                                  media={"kind": "file", "file_key": "file_v3_x"})
                stub = StubFeishuAdapter()
                dispatcher = OutboxSender(repo, {"feishu": stub}, StubHub())
                first = dispatcher.send(mid)
                self.assertFalse(first["ok"])
                self.assertEqual(repo.get_message(mid)["status"], "send_failed")
                repo.mark_retrying(mid)
                second = dispatcher.send(mid)
                self.assertTrue(second["ok"])
                self.assertEqual(repo.get_message(mid)["status"], "replied")
                self.assertEqual(stub.calls, 2)
            finally:
                repo.store.conn.close()


if __name__ == "__main__":
    unittest.main()