"""PROD-15 入站附件下载并入主产品回归：白名单、SHA-256 内容寻址、下载复核哈希、MockTransport。

全部离线用例：内存库 + 临时 blob 目录 + Mock downloader/transport，不连接真实平台。
验证规则见 .harness/feature_list.json PROD-15；契约增量依据 ADR-0007。
"""

import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.core import schema  # noqa: E402
from src.core.mapping import to_unified  # noqa: E402
from src.runtime.attachments import (  # noqa: E402
    ALLOWED_EXTENSIONS,
    ALLOWED_MIME_TYPES,
    MAX_ATTACHMENT_BYTES,
    AttachmentError,
    AttachmentStore,
    declared_attachments,
    download_attachment,
    list_message_attachments,
    safe_file_name,
    sha256_hex,
)
from src.runtime.repo import RuntimeRepo  # noqa: E402

try:
    from fastapi.testclient import TestClient
except ImportError:
    TestClient = None

HAS_WEB_FRAMEWORK = TestClient is not None
ROOT = Path(__file__).resolve().parents[1]
ADMIN_USER = "p15-admin"
ADMIN_PASSWORD = "admin-pass-15"
PDF_BYTES = b"%PDF-1.4 p15 sample bytes\x00\x01\x02"


def _attachment(file_name="报告.pdf", mime="application/pdf", size=None,
                platform_file_id="file_v2_p15", checksum=None):
    return {
        "file_name": file_name,
        "mime_type": mime,
        "size_bytes": len(PDF_BYTES) if size is None else size,
        "platform_file_id": platform_file_id,
        "checksum_sha256": checksum,
    }


def _file_message(repo, event_id="evt-p15-1", platform="feishu", *, file_name="报告.pdf",
                  mime="application/pdf", size=None, platform_file_id="file_v2_p15",
                  checksum=None, text=None, platform_message_id="om-p15-1",
                  extra_attachment=None):
    payload = schema.sample_inbound(platform, event_id)
    payload["message_type"] = "file"
    payload["platform_message_id"] = platform_message_id
    payload["content"] = {
        "text": text if text is not None else file_name,
        "attachments": [_attachment(file_name, mime, size, platform_file_id, checksum)],
    }
    if extra_attachment is not None:
        payload["content"]["attachments"].append(extra_attachment)
    return repo.store.insert_inbound(payload)["message_id"]


class AttachmentStoreUnitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = RuntimeRepo(":memory:")
        self.addCleanup(self.repo.store.close)
        self.store = AttachmentStore(self.repo.store.conn, blob_dir=self.tmp.name,
                                     lock=self.repo.lock)

    def test_write_blob_is_content_addressed_and_deduplicated(self):
        digest = self.store.write_blob(PDF_BYTES)
        self.assertEqual(digest, hashlib.sha256(PDF_BYTES).hexdigest())
        self.assertTrue((Path(self.tmp.name) / digest).is_file())
        self.assertEqual((Path(self.tmp.name) / digest).read_bytes(), PDF_BYTES)
        self.assertEqual(self.store.write_blob(PDF_BYTES), digest)
        files = [p for p in Path(self.tmp.name).iterdir() if p.is_file()]
        self.assertEqual(len(files), 1, "同内容重复写入复用同一个内容寻址 blob")

    def test_read_blob_verifies_hash_and_fails_closed_on_tamper_or_missing(self):
        digest = self.store.write_blob(PDF_BYTES)
        self.assertEqual(self.store.read_blob(digest), PDF_BYTES)
        (Path(self.tmp.name) / digest).write_bytes(b"tampered content")
        with self.assertRaises(AttachmentError) as ctx:
            self.store.read_blob(digest)
        self.assertEqual(ctx.exception.code, "blob_corrupt")
        with self.assertRaises(AttachmentError) as ctx:
            self.store.read_blob("0" * 64)
        self.assertEqual(ctx.exception.code, "blob_missing")
        with self.assertRaises(AttachmentError):
            self.store.blob_path("../escape")

    def test_safe_file_name_strips_paths_and_rejects_bad_names(self):
        self.assertEqual(safe_file_name("..\\..\\etc\\passwd.txt"), "passwd.txt")
        self.assertEqual(safe_file_name("dir/报告.pdf"), "报告.pdf")
        self.assertEqual(safe_file_name("  报告.pdf  "), "报告.pdf")
        for bad in ("", "   ", "..", ".", "a" * 201, None, 123):
            with self.subTest(bad=bad):
                with self.assertRaises(AttachmentError):
                    safe_file_name(bad)

    def test_whitelists_cover_prototype_scope(self):
        self.assertTrue({"pdf", "png", "xlsx", "zip", "mp4"} <= ALLOWED_EXTENSIONS)
        self.assertTrue({"application/pdf", "image/png", "application/json"} <= ALLOWED_MIME_TYPES)
        self.assertNotIn("exe", ALLOWED_EXTENSIONS)
        self.assertEqual(MAX_ATTACHMENT_BYTES, 8 * 1024 * 1024)

    def test_list_message_attachments_marks_declared_as_not_downloaded(self):
        mid = _file_message(self.repo, platform_message_id="om-list-1")
        message = self.repo.get_message(mid)
        self.assertEqual(len(declared_attachments(message)), 1)
        items = list_message_attachments(self.store, message)
        self.assertEqual(len(items), 1)
        self.assertIs(items[0]["downloaded"], False)
        self.assertEqual(items[0]["index"], 0)
        self.assertEqual(items[0]["file_name"], "报告.pdf")
        self.assertTrue(items[0]["download_url"].endswith(f"/messages/{mid}/attachments/0/download"))

    def test_list_message_attachments_without_attachments_is_empty(self):
        payload = schema.sample_inbound("feishu", "evt-p15-text")
        mid = self.repo.store.insert_inbound(payload)["message_id"]
        self.assertEqual(list_message_attachments(self.store, self.repo.get_message(mid)), [])


class DownloadUnitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = RuntimeRepo(":memory:")
        self.addCleanup(self.repo.store.close)
        self.store = AttachmentStore(self.repo.store.conn, blob_dir=self.tmp.name,
                                     lock=self.repo.lock)

    def _message(self, **kwargs):
        mid = _file_message(self.repo, **kwargs)
        return self.repo.get_message(mid)

    def test_download_success_stores_blob_and_metadata_then_serves_cached(self):
        message = self._message()
        calls = []

        def downloader(platform, file_id, msg):
            calls.append((platform, file_id, msg.get("platform_message_id")))
            return PDF_BYTES

        result = download_attachment(self.store, message, 0, downloader)
        item = result["item"]
        self.assertEqual(result["content"], PDF_BYTES)
        self.assertIs(result["cached"], False)
        self.assertEqual(item["sha256"], sha256_hex(PDF_BYTES))
        self.assertEqual(item["size_bytes"], len(PDF_BYTES))
        self.assertIs(item["downloaded"], True)
        self.assertEqual(calls, [("feishu", "file_v2_p15", "om-p15-1")])
        self.assertTrue((Path(self.tmp.name) / item["sha256"]).is_file())
        self.assertEqual(self.store.get(message["message_id"], 0)["sha256"], item["sha256"])

        again = download_attachment(self.store, message, 0, downloader)
        self.assertIs(again["cached"], True)
        self.assertEqual(again["content"], PDF_BYTES)
        self.assertEqual(len(calls), 1, "已落地附件再次下载不得重复请求平台")

    def test_download_checksum_mismatch_is_rejected_and_not_stored(self):
        wrong = "0" * 64
        message = self._message(checksum=wrong)
        with self.assertRaises(AttachmentError) as ctx:
            download_attachment(self.store, message, 0, lambda *_: PDF_BYTES)
        self.assertEqual(ctx.exception.status, 422)
        self.assertEqual(ctx.exception.code, "checksum_mismatch")
        self.assertIsNone(self.store.get(message["message_id"], 0))
        self.assertEqual([p for p in Path(self.tmp.name).iterdir() if p.is_file()], [])

    def test_download_checksum_match_is_accepted(self):
        message = self._message(checksum=sha256_hex(PDF_BYTES))
        result = download_attachment(self.store, message, 0, lambda *_: PDF_BYTES)
        self.assertEqual(result["item"]["sha256"], sha256_hex(PDF_BYTES))

    def test_download_rejects_unsupported_extension_and_mime(self):
        for file_name, mime in (("evil.exe", "application/octet-stream"),
                                ("note.txt", "application/x-msdownload")):
            with self.subTest(file_name=file_name, mime=mime):
                message = self._message(event_id=f"evt-p15-bad-{file_name}", file_name=file_name, mime=mime)
                with self.assertRaises(AttachmentError) as ctx:
                    download_attachment(self.store, message, 0, lambda *_: PDF_BYTES)
                self.assertEqual(ctx.exception.status, 422)

    def test_download_rejects_declared_and_actual_size_over_limit(self):
        declared_too_big = self._message(event_id="evt-p15-big1", size=MAX_ATTACHMENT_BYTES + 1)
        with self.assertRaises(AttachmentError) as ctx:
            download_attachment(self.store, declared_too_big, 0, lambda *_: PDF_BYTES)
        self.assertEqual(ctx.exception.code, "file_too_large")
        actual_too_big = self._message(event_id="evt-p15-big2", size=0)
        with patch("src.runtime.attachments.MAX_ATTACHMENT_BYTES", 8):
            with self.assertRaises(AttachmentError) as ctx:
                download_attachment(self.store, actual_too_big, 0, lambda *_: PDF_BYTES)
        self.assertEqual(ctx.exception.code, "file_too_large")

    def test_download_rejects_empty_or_non_bytes_and_downloader_errors(self):
        message = self._message(event_id="evt-p15-bad-download")
        with self.assertRaises(AttachmentError) as ctx:
            download_attachment(self.store, message, 0, lambda *_: b"")
        self.assertEqual(ctx.exception.code, "empty_file")
        with self.assertRaises(AttachmentError) as ctx:
            download_attachment(self.store, message, 0, lambda *_: "not-bytes")
        self.assertEqual(ctx.exception.code, "download_failed")

        def boom(*_args):
            raise RuntimeError("mock transport exploded")

        with self.assertRaises(AttachmentError) as ctx:
            download_attachment(self.store, message, 0, boom)
        self.assertEqual(ctx.exception.status, 502)
        self.assertEqual(ctx.exception.code, "download_failed")
        self.assertIsNone(self.store.get(message["message_id"], 0))

    def test_download_requires_platform_file_id_downloader_and_valid_index(self):
        unlinked = self._message(event_id="evt-p15-unlinked", platform_file_id=None)
        with self.assertRaises(AttachmentError) as ctx:
            download_attachment(self.store, unlinked, 0, lambda *_: PDF_BYTES)
        self.assertEqual(ctx.exception.status, 409)
        self.assertEqual(ctx.exception.code, "attachment_not_linked")
        linked = self._message(event_id="evt-p15-nodownloader")
        with self.assertRaises(AttachmentError) as ctx:
            download_attachment(self.store, linked, 0, None)
        self.assertEqual(ctx.exception.status, 502)
        for bad_index in (-1, 1, 99, True):
            with self.subTest(bad_index=bad_index):
                with self.assertRaises(AttachmentError) as ctx:
                    download_attachment(self.store, linked, bad_index, lambda *_: PDF_BYTES)
                self.assertEqual(ctx.exception.status, 404)

    def test_clear_all_removes_metadata_and_blobs(self):
        message = self._message(event_id="evt-p15-clear")
        download_attachment(self.store, message, 0, lambda *_: PDF_BYTES)
        self.assertEqual(self.store.clear_all(), 1)
        self.assertEqual(self.store.list_for_message(message["message_id"]), [])
        self.assertEqual([p for p in Path(self.tmp.name).iterdir() if p.is_file()], [])


class AdapterFileTests(unittest.TestCase):
    """平台 file_key / downloadCode 入站归一化 + MockTransport 下载。"""

    def test_feishu_normalize_file_message_carries_attachment(self):
        from connectors.feishu_adapter import FeishuAdapter

        adapter = FeishuAdapter(credentials={"app_id": "unit-app", "webhook_sign_key": ""})
        event = {
            "event": {
                "message": {
                    "message_id": "om-p15-file-1", "chat_id": "oc-p15", "chat_type": "p2p",
                    "message_type": "file", "create_time": "1764478800000",
                    "content": json.dumps({"file_key": "file_v2_p15", "file_name": "报告.pdf"}),
                },
                "sender": {"sender_id": {"open_id": "ou-p15"}},
            },
            "sender_name": "测试账号",
        }
        normalized = adapter.normalize(event)
        self.assertEqual(normalized["message_type"], "file")
        self.assertEqual(normalized["text"], "报告.pdf")
        self.assertEqual(len(normalized["attachments"]), 1)
        attachment = normalized["attachments"][0]
        self.assertEqual(attachment["platform_file_id"], "file_v2_p15")
        self.assertEqual(attachment["file_name"], "报告.pdf")
        unified = to_unified("feishu", normalized)
        self.assertEqual(unified["content"]["attachments"][0]["platform_file_id"], "file_v2_p15")

    def test_dingtalk_normalize_file_message_carries_download_code(self):
        from connectors.dingtalk_adapter import DingTalkAdapter

        adapter = DingTalkAdapter(credentials={"client_id": "unit-robot", "signing_key": ""})
        event = {
            "msgId": "msg-p15-file-1", "msgtype": "file", "conversationType": "1",
            "conversationId": "cid-p15", "senderId": "sender-p15", "senderNick": "测试账号",
            "content": {"downloadCode": "dc-p15-1", "fileName": "清单.xlsx"},
            "createAt": "1764478800000",
        }
        normalized = adapter.normalize(event)
        self.assertEqual(normalized["message_type"], "file")
        self.assertEqual(normalized["attachments"][0]["platform_file_id"], "dc-p15-1")
        self.assertEqual(normalized["attachments"][0]["file_name"], "清单.xlsx")
        unified = to_unified("dingtalk", normalized)
        self.assertEqual(unified["content"]["attachments"][0]["platform_file_id"], "dc-p15-1")

    def test_feishu_download_media_uses_mock_transport_and_checks_payload(self):
        from connectors.feishu_adapter import FeishuAdapter

        calls = []

        def transport(payload):
            calls.append(payload)
            return {"http_status": 200, "content_type": "application/pdf", "content_bytes": PDF_BYTES}

        adapter = FeishuAdapter(credentials={"app_id": "unit-app", "webhook_sign_key": ""},
                                transport=transport)
        content = adapter.download_media("file_v2_p15", "om-p15-file-1")
        self.assertEqual(content, PDF_BYTES)
        self.assertEqual(calls[0]["channel"], "media_download")
        self.assertEqual(calls[0]["file_key"], "file_v2_p15")
        self.assertEqual(calls[0]["message_id"], "om-p15-file-1")

    def test_dingtalk_download_media_uses_mock_transport_and_checks_payload(self):
        from connectors.dingtalk_adapter import DingTalkAdapter

        calls = []

        def transport(payload):
            calls.append(payload)
            return {"http_status": 200, "content_type": "application/pdf", "content_bytes": PDF_BYTES}

        adapter = DingTalkAdapter(credentials={"client_id": "unit-robot", "signing_key": ""},
                                  transport=transport)
        content = adapter.download_media("dc-p15-1", "msg-p15-file-1")
        self.assertEqual(content, PDF_BYTES)
        self.assertEqual(calls[0]["channel"], "media_download")
        self.assertEqual(calls[0]["download_code"], "dc-p15-1")
        self.assertEqual(calls[0]["robot_code"], "unit-robot")

    def test_download_media_fails_closed_without_transport_or_on_error_shape(self):
        from connectors.dingtalk_adapter import CredentialsMissing, DingTalkAdapter
        from connectors.feishu_adapter import AdapterError, FeishuAdapter

        with self.assertRaises(CredentialsMissing):
            DingTalkAdapter(credentials={"client_id": "unit-robot", "signing_key": ""}).download_media("dc-1")
        failing = FeishuAdapter(
            credentials={"app_id": "unit-app", "webhook_sign_key": ""},
            transport=lambda payload: {"code": 99991663, "msg": "no permission"},
        )
        with self.assertRaises(AdapterError):
            failing.download_media("file_key_1", "om-1")

    def test_mapping_keeps_attachments_but_plain_text_messages_unchanged(self):
        text = schema.sample_inbound("feishu", "evt-p15-map-text")
        raw = {"event_id": "evt-p15-map", "conversation_id": "oc-1", "sender_id": "ou-1",
               "text": "看附件", "attachments": [_attachment()]}
        unified = to_unified("feishu", raw)
        self.assertEqual(unified["content"]["attachments"][0]["file_name"], "报告.pdf")
        plain = to_unified("feishu", {"event_id": "evt-p15-map-text", "conversation_id": "oc-1",
                                      "sender_id": "ou-1", "text": "纯文本"})
        self.assertNotIn("attachments", plain["content"])
        self.assertEqual(text["message_type"], "text")


@unittest.skipUnless(HAS_WEB_FRAMEWORK, "需要 fastapi/httpx 才能跑 HTTP 用例")
class AttachmentHttpTests(unittest.TestCase):
    def setUp(self):
        from src.runtime.app import create_app
        from src.runtime.hub import EventHub

        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = RuntimeRepo(":memory:")
        self.addCleanup(self.repo.store.close)
        self.env = patch.dict(os.environ, {
            "UM_ADMIN_USERNAME": ADMIN_USER, "UM_ADMIN_PASSWORD": ADMIN_PASSWORD,
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        self.calls = []
        self.payload = PDF_BYTES

        def downloader(platform, file_id, message):
            self.calls.append((platform, file_id, message.get("platform_message_id")))
            return self.payload

        self.downloader = downloader
        self.app = create_app(
            self.repo, EventHub(), outbox=None, adapters={},
            attachment_dir=self.tmp.name, attachment_downloader=downloader,
        )
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)
        login = self.client.post("/api/v1/auth/login", json={
            "username": ADMIN_USER, "password": ADMIN_PASSWORD,
        })
        self.assertEqual(login.status_code, 200, login.text)
        self.mid = _file_message(self.repo, event_id="evt-p15-http-1")

    def _new_client(self):
        client = TestClient(self.app)
        self.addCleanup(client.close)
        return client

    def test_list_requires_authentication_and_unknown_message_is_404(self):
        anonymous = self._new_client()
        self.assertEqual(anonymous.get(f"/api/v1/messages/{self.mid}/attachments").status_code, 401)
        self.assertEqual(anonymous.get(
            f"/api/v1/messages/{self.mid}/attachments/0/download").status_code, 401)
        self.assertEqual(self.client.get("/api/v1/messages/999999/attachments").status_code, 404)

    def test_list_declared_attachment_before_and_after_download(self):
        before = self.client.get(f"/api/v1/messages/{self.mid}/attachments").json()
        self.assertEqual(before["total"], 1)
        self.assertIs(before["items"][0]["downloaded"], False)
        self.assertEqual(before["items"][0]["file_name"], "报告.pdf")
        self.assertIsNone(before["items"][0]["downloaded_at"])

        downloaded = self.client.post(f"/api/v1/messages/{self.mid}/attachments/0/download")
        self.assertEqual(downloaded.status_code, 200, downloaded.text)
        after = self.client.get(f"/api/v1/messages/{self.mid}/attachments").json()
        self.assertIs(after["items"][0]["downloaded"], True)
        self.assertEqual(after["items"][0]["sha256"], hashlib.sha256(PDF_BYTES).hexdigest())
        self.assertTrue(after["items"][0]["downloaded_at"])

    def test_post_download_returns_metadata_and_stores_blob(self):
        response = self.client.post(f"/api/v1/messages/{self.mid}/attachments/0/download")
        self.assertEqual(response.status_code, 200, response.text)
        item = response.json()
        self.assertEqual(item["sha256"], hashlib.sha256(PDF_BYTES).hexdigest())
        self.assertEqual(item["size_bytes"], len(PDF_BYTES))
        self.assertIs(item["downloaded"], True)
        self.assertEqual(self.calls, [("feishu", "file_v2_p15", "om-p15-1")])
        self.assertTrue((Path(self.tmp.name) / item["sha256"]).is_file())
        # 二次下载走缓存：不再调用平台 downloader
        again = self.client.post(f"/api/v1/messages/{self.mid}/attachments/0/download")
        self.assertEqual(again.status_code, 200)
        self.assertEqual(len(self.calls), 1)

    def test_get_download_returns_bytes_with_headers_and_downloads_on_demand(self):
        response = self.client.get(f"/api/v1/messages/{self.mid}/attachments/0/download")
        self.assertEqual(response.status_code, 200, response.text[:200])
        self.assertEqual(response.content, PDF_BYTES)
        self.assertIn("application/pdf", response.headers["content-type"])
        self.assertIn("attachment", response.headers["content-disposition"])
        self.assertIn("filename*=UTF-8''", response.headers["content-disposition"])
        self.assertEqual(response.headers["x-content-sha256"], hashlib.sha256(PDF_BYTES).hexdigest())
        self.assertEqual(response.headers["x-content-type-options"], "nosniff")
        self.assertEqual(len(self.calls), 1)

    def test_download_errors_map_to_http_status_and_codes(self):
        bad = _file_message(self.repo, event_id="evt-p15-http-bad", file_name="evil.exe",
                            mime="application/octet-stream")
        response = self.client.post(f"/api/v1/messages/{bad}/attachments/0/download")
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["code"], "unsupported_file_type")
        self.assertEqual(self.client.post(
            f"/api/v1/messages/{self.mid}/attachments/5/download").status_code, 404)
        self.assertEqual(self.client.get(
            f"/api/v1/messages/{self.mid}/attachments/5/download").status_code, 404)
        self.assertEqual(self.client.get("/api/v1/messages/999999/attachments/0/download").status_code, 404)

    def test_checksum_mismatch_returns_422_without_storing(self):
        mid = _file_message(self.repo, event_id="evt-p15-http-mismatch", checksum="f" * 64)
        response = self.client.post(f"/api/v1/messages/{mid}/attachments/0/download")
        self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(response.json()["code"], "checksum_mismatch")
        listed = self.client.get(f"/api/v1/messages/{mid}/attachments").json()
        self.assertIs(listed["items"][0]["downloaded"], False)
        self.assertEqual([p for p in Path(self.tmp.name).iterdir() if p.is_file()], [])

    def test_download_requires_configured_channel_and_reports_failure(self):
        from src.runtime.app import create_app
        from src.runtime.hub import EventHub

        bare = create_app(self.repo, EventHub(), outbox=None, adapters={},
                          attachment_dir=self.tmp.name)
        client = TestClient(bare)
        self.addCleanup(client.close)
        login = client.post("/api/v1/auth/login", json={"username": ADMIN_USER, "password": ADMIN_PASSWORD})
        self.assertEqual(login.status_code, 200)
        mid = _file_message(self.repo, event_id="evt-p15-http-nochannel")
        response = client.post(f"/api/v1/messages/{mid}/attachments/0/download")
        self.assertEqual(response.status_code, 502, response.text)
        self.assertIn(response.json()["code"], {"platform_unavailable", "download_unavailable"})

        def boom(*_args):
            raise RuntimeError("mock transport exploded")

        failing = create_app(self.repo, EventHub(), outbox=None, adapters={},
                             attachment_dir=self.tmp.name, attachment_downloader=boom)
        failing_client = TestClient(failing)
        self.addCleanup(failing_client.close)
        failing_client.post("/api/v1/auth/login", json={"username": ADMIN_USER, "password": ADMIN_PASSWORD})
        response = failing_client.post(f"/api/v1/messages/{mid}/attachments/0/download")
        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.json()["code"], "download_failed")

    def test_download_writes_audit_entry_and_any_agent_can_read_download(self):
        from src.runtime.app import create_app
        from src.runtime.hub import EventHub

        agent_env = patch.dict(os.environ, {"UM_ADMIN_USERNAME": ADMIN_USER,
                                            "UM_ADMIN_PASSWORD": ADMIN_PASSWORD})
        agent_env.start()
        self.addCleanup(agent_env.stop)
        agent_app = create_app(self.repo, EventHub(), outbox=None, adapters={},
                               attachment_dir=self.tmp.name, attachment_downloader=self.downloader)
        admin = TestClient(agent_app)
        self.addCleanup(admin.close)
        admin.post("/api/v1/auth/login", json={"username": ADMIN_USER, "password": ADMIN_PASSWORD})
        created = admin.post("/api/v1/users", json={"username": "p15-agent", "password": "agent-pass-15"})
        self.assertEqual(created.status_code, 201, created.text)
        agent = TestClient(agent_app)
        self.addCleanup(agent.close)
        self.assertEqual(agent.post("/api/v1/auth/login", json={
            "username": "p15-agent", "password": "agent-pass-15"}).status_code, 200)

        mid = _file_message(self.repo, event_id="evt-p15-http-agent")
        listed = agent.get(f"/api/v1/messages/{mid}/attachments")
        self.assertEqual(listed.status_code, 200)
        got = agent.get(f"/api/v1/messages/{mid}/attachments/0/download")
        self.assertEqual(got.status_code, 200)
        self.assertEqual(got.content, PDF_BYTES)

        audit = admin.get("/api/v1/audit", params={"action": "attachment.download"}).json()
        self.assertEqual(audit["total"], 1)
        self.assertEqual(audit["items"][0]["object_id"], f"{mid}:0")
        self.assertEqual(audit["items"][0]["actor"], "p15-agent")
        self.assertEqual(audit["items"][0]["result"], "ok")

    def test_platform_adapter_mock_transport_end_to_end_feishu(self):
        from connectors.feishu_adapter import FeishuAdapter
        from src.runtime.app import create_app
        from src.runtime.hub import EventHub

        transports = []

        def transport(payload):
            transports.append(payload)
            return {"http_status": 200, "content_type": "application/pdf", "content_bytes": PDF_BYTES}

        adapter = FeishuAdapter(credentials={"app_id": "unit-app", "webhook_sign_key": ""},
                                transport=transport)
        app = create_app(self.repo, EventHub(), outbox=None, adapters={"feishu": adapter},
                         attachment_dir=self.tmp.name)
        client = TestClient(app)
        self.addCleanup(client.close)
        client.post("/api/v1/auth/login", json={"username": ADMIN_USER, "password": ADMIN_PASSWORD})
        mid = _file_message(self.repo, event_id="evt-p15-http-e2e-feishu", platform="feishu",
                            platform_file_id="file_v2_p15", platform_message_id="om-p15-1")
        response = client.post(f"/api/v1/messages/{mid}/attachments/0/download")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["sha256"], hashlib.sha256(PDF_BYTES).hexdigest())
        self.assertEqual(transports[0]["channel"], "media_download")
        self.assertEqual(transports[0]["file_key"], "file_v2_p15")
        self.assertEqual(transports[0]["message_id"], "om-p15-1")

    def test_platform_adapter_mock_transport_end_to_end_dingtalk(self):
        from connectors.dingtalk_adapter import DingTalkAdapter
        from src.runtime.app import create_app
        from src.runtime.hub import EventHub

        transports = []

        def transport(payload):
            transports.append(payload)
            return {"http_status": 200, "content_type": "application/pdf", "content_bytes": PDF_BYTES}

        adapter = DingTalkAdapter(credentials={"client_id": "unit-robot", "signing_key": ""},
                                  transport=transport)
        app = create_app(self.repo, EventHub(), outbox=None, adapters={"dingtalk": adapter},
                         attachment_dir=self.tmp.name)
        client = TestClient(app)
        self.addCleanup(client.close)
        client.post("/api/v1/auth/login", json={"username": ADMIN_USER, "password": ADMIN_PASSWORD})
        mid = _file_message(self.repo, event_id="evt-p15-http-e2e-ding", platform="dingtalk",
                            platform_file_id="dc-p15-1", platform_message_id="msg-p15-1")
        response = client.post(f"/api/v1/messages/{mid}/attachments/0/download")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(transports[0]["channel"], "media_download")
        self.assertEqual(transports[0]["download_code"], "dc-p15-1")
        self.assertEqual(transports[0]["robot_code"], "unit-robot")
        got = client.get(f"/api/v1/messages/{mid}/attachments/0/download")
        self.assertEqual(got.content, PDF_BYTES)
        self.assertEqual(len(transports), 1, "已落地附件 GET 不再请求平台")


class AttachmentContractAndWiringTests(unittest.TestCase):
    def setUp(self):
        self.spec = json.loads((ROOT / "contracts" / "openapi.json").read_text(encoding="utf-8"))
        self.client_js = (ROOT / "web" / "src" / "api" / "client.js").read_text(encoding="utf-8")
        self.reply_vue = (ROOT / "web" / "src" / "components" / "ConversationReply.vue").read_text(encoding="utf-8")
        self.app_source = (ROOT / "src" / "runtime" / "app.py").read_text(encoding="utf-8")
        self.attachments_source = (ROOT / "src" / "runtime" / "attachments.py").read_text(encoding="utf-8")

    def test_openapi_declares_attachment_routes_and_schemas(self):
        paths = self.spec["paths"]
        base = "/api/v1/messages/{messageId}/attachments"
        download = base + "/{attachmentIndex}/download"
        self.assertIn(base, paths)
        self.assertIn("get", paths[base])
        self.assertIn(download, paths)
        self.assertIn("post", paths[download])
        self.assertIn("get", paths[download])
        self.assertIn("404", paths[download]["post"]["responses"])
        self.assertIn("422", paths[download]["post"]["responses"])
        schemas = self.spec["components"]["schemas"]
        self.assertIn("AttachmentItem", schemas)
        self.assertIn("AttachmentList", schemas)
        self.assertIn("Attachments", [tag["name"] for tag in self.spec["tags"]])
        self.assertIn("attachment.download",
                      schemas["AuditLogEntry"]["properties"]["action"]["enum"])

    def test_client_exposes_attachment_methods_and_routes_are_in_contract(self):
        for method in ("listAttachments", "downloadAttachment", "attachmentDownloadUrl"):
            self.assertIn(method, self.client_js)
        import re
        routes = set(re.findall(r"['\"](/api/v1/[^'\"]+)['\"]", self.client_js))
        for route in routes:
            self.assertIn(route, self.spec["paths"], f"client 路由未登记契约: {route}")
        self.assertIn("/api/v1/messages/{messageId}/attachments", routes)

    def test_workbench_reply_view_has_attachment_list_and_download_entry(self):
        for token in ("listAttachments", "attachmentDownloadUrl", "att-list", "附件"):
            self.assertIn(token, self.reply_vue)
        self.assertIn("下载", self.reply_vue)
        self.assertIn("待下载", self.reply_vue)

    def test_app_and_transports_wire_attachment_download(self):
        self.assertIn("AttachmentStore(", self.app_source)
        self.assertIn("download_attachment(", self.app_source)
        self.assertIn("/attachments/{attachment_index}/download", self.app_source)
        self.assertIn("attachment.download", self.app_source)
        self.assertIn("def download_media", (ROOT / "connectors" / "feishu_adapter.py").read_text(encoding="utf-8"))
        self.assertIn("def download_media", (ROOT / "connectors" / "dingtalk_adapter.py").read_text(encoding="utf-8"))
        transports = (ROOT / "src" / "runtime" / "transports.py").read_text(encoding="utf-8")
        self.assertIn("media_download", transports)
        self.assertIn("get_bytes", transports)
        self.assertIn("download", self.attachments_source)


MYSQL_URL = os.environ.get("UM_TEST_MYSQL_URL", "").strip()


@unittest.skipUnless(MYSQL_URL, "未设置 UM_TEST_MYSQL_URL，跳过真实 MySQL 方言对照")
class MySQLAttachmentParityTests(unittest.TestCase):
    """正式运行时是 MySQL：attachments 建表/写入/清单/内容寻址必须与 SQLite 同结果。"""

    def setUp(self):
        from src.core.db import Database

        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        admin = Database(database_url=MYSQL_URL)
        admin.execute("DROP TABLE IF EXISTS attachments")
        admin.close()
        self.repo = RuntimeRepo(database_url=MYSQL_URL)
        self.addCleanup(self.repo.store.close)
        self.assertTrue(self.repo.store.conn.is_mysql)
        self.store = AttachmentStore(self.repo.store.conn, blob_dir=self.tmp.name, lock=self.repo.lock)

    def test_mysql_attachment_ingest_and_list(self):
        mid = _file_message(self.repo, event_id="evt-p15-mysql-1", platform="feishu")
        message = self.repo.get_message(mid)
        result = download_attachment(self.store, message, 0, lambda *_: PDF_BYTES)
        self.assertEqual(result["item"]["sha256"], sha256_hex(PDF_BYTES))
        listed = list_message_attachments(self.store, message)
        self.assertEqual(len(listed), 1)
        self.assertIs(listed[0]["downloaded"], True)
        self.assertEqual(self.store.read_blob(result["item"]["sha256"]), PDF_BYTES)


if __name__ == "__main__":
    unittest.main()
