"""文件传输原型离线单测（不属于 Harness / 产品单测发现范围）。

运行：``python -m unittest discover -s prototype/file_transfer -p "test_*.py" -v``
"""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import server  # noqa: E402


def multipart(fields: dict, files: dict) -> tuple[bytes, str]:
    boundary = "proto-boundary-123"
    out = []
    for key, value in fields.items():
        out.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
        )
    for key, (name, data) in files.items():
        out.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"; '
            f'filename="{name}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode()
            + data + b"\r\n"
        )
    out.append(f"--{boundary}--\r\n".encode())
    return b"".join(out), f"multipart/form-data; boundary={boundary}"


class ServiceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "storage"
        self.svc = server.FileTransferService(self.root)
        self.addCleanup(self.tmp.cleanup)

    def ingest(self, platform="feishu", name="report.pdf", data=b"%PDF-1.7 inbound",
               event="evt-1", mime="application/pdf"):
        return self.svc.ingest(platform=platform, name=name, mime=mime, data=data,
                               platform_event_id=event, platform_file_id="platform-file-1")["message"]

    # --- 入站与契约形状 ---
    def test_ingest_shape_and_hash(self):
        m = self.ingest()
        self.assertEqual(m["status"], "stored")
        self.assertEqual(m["message_type"], "file")
        self.assertEqual(m["direction"], "inbound")
        a = m["content"]["attachments"][0]
        self.assertEqual(set(a), {"file_name", "mime_type", "size_bytes",
                                  "platform_file_id", "checksum_sha256"})
        self.assertEqual(a["size_bytes"], len(b"%PDF-1.7 inbound"))
        self.assertEqual(a["checksum_sha256"], server._sha256(b"%PDF-1.7 inbound"))
        self.assertTrue((self.root / m["prototype"]["storage_path"]).is_file())
        self.assertEqual(m["timeline"][0]["to"], "received")
        self.assertEqual(m["timeline"][1]["to"], "stored")

    def test_ingest_idempotent_by_event(self):
        first = self.svc.ingest(platform="feishu", name="a.pdf", mime="application/pdf",
                                data=b"abc", platform_event_id="evt-dup")
        again = self.svc.ingest(platform="feishu", name="a.pdf", mime="application/pdf",
                                data=b"abc", platform_event_id="evt-dup")
        self.assertFalse(first["duplicate"])
        self.assertTrue(again["duplicate"])
        self.assertEqual(first["message"]["id"], again["message"]["id"])
        self.assertEqual(len(self.svc.list_messages()), 1)

    def test_display_process_download(self):
        m = self.ingest()
        self.assertEqual(self.svc.mark_displayed(m["id"])["status"], "displayed")
        self.assertEqual(self.svc.mark_processed(m["id"])["status"], "processed")
        data, name, mime = self.svc.download(m["id"])
        self.assertEqual((data, name, mime), (b"%PDF-1.7 inbound", "report.pdf", "application/pdf"))
        self.assertEqual(len(self.svc.timeline(m["id"])), 4)

    def test_download_checksum_guard(self):
        m = self.ingest()
        (self.root / "blobs" / m["prototype"]["blob"]).write_bytes(b"tampered")
        with self.assertRaises(server.PrototypeError) as ctx:
            self.svc.download(m["id"])
        self.assertEqual(ctx.exception.code, "checksum_mismatch")

    # --- 出站：复用既有 Adapter ---
    def test_reply_feishu_uses_adapter(self):
        m = self.svc.mark_displayed(self.ingest()["id"])
        r = self.svc.reply_with_file(m["id"], name="answer.pdf", mime="application/pdf",
                                     data=b"%PDF-1.7 reply", client_request_id="req-00000001")
        self.assertEqual([c["channel"] for c in r["platform_calls"]], ["media_upload", "reply"])
        self.assertTrue(r["platform_response"]["ok"])
        self.assertEqual(r["platform_response"]["platform_code"], 0)
        self.assertTrue(r["platform_response"]["mock"])
        self.assertEqual(r["message"]["direction"], "outbound")
        self.assertEqual(r["message"]["status"], "replied")
        self.assertEqual(r["message"]["reply_to"], str(m["id"]))
        self.assertEqual(self.svc.get_message(m["id"])["status"], "replied")

    def test_reply_dingtalk_uses_adapter(self):
        m = self.svc.mark_displayed(self.ingest(platform="dingtalk", event="evt-dt")["id"])
        r = self.svc.reply_with_file(m["id"], name="photo.png", mime="image/png",
                                     data=b"\x89PNG reply", client_request_id="req-00000002")
        self.assertEqual([c["channel"] for c in r["platform_calls"]], ["media_upload", "robot_chat"])
        self.assertEqual(r["platform_response"]["platform_code"], 0)
        self.assertEqual(r["message"]["status"], "replied")

    def test_reply_idempotent_by_request(self):
        m = self.svc.mark_displayed(self.ingest()["id"])
        args = dict(name="a.pdf", mime="application/pdf", data=b"%PDF reply",
                    client_request_id="req-00000003")
        first = self.svc.reply_with_file(m["id"], **args)
        again = self.svc.reply_with_file(m["id"], **args)
        self.assertTrue(again["duplicate"])
        self.assertEqual(first["message"]["id"], again["message"]["id"])
        self.assertEqual(len(self.svc.list_messages()), 2)  # 入站 + 一条出站

    def test_confirm_and_timeline(self):
        m = self.svc.mark_displayed(self.ingest()["id"])
        self.svc.reply_with_file(m["id"], name="a.pdf", mime="application/pdf", data=b"%PDF",
                                 client_request_id="req-00000004")
        self.assertEqual(self.svc.confirm(m["id"])["status"], "confirmed")
        self.assertEqual(self.svc.timeline(m["id"])[-1]["to"], "confirmed")

    # --- 状态机与边界 ---
    def test_illegal_transition(self):
        m = self.ingest()
        with self.assertRaises(server.PrototypeError) as ctx:
            self.svc.mark_processed(m["id"])
        self.assertEqual(ctx.exception.code, "not_displayed")
        with self.assertRaises(server.PrototypeError):
            self.svc.confirm(m["id"])

    def test_reject_empty_file(self):
        with self.assertRaises(server.PrototypeError) as ctx:
            self.ingest(data=b"")
        self.assertEqual(ctx.exception.code, "empty_file")

    def test_reject_too_large(self):
        with self.assertRaises(server.PrototypeError) as ctx:
            self.ingest(data=b"x" * (server.MAX_FILE_BYTES + 1))
        self.assertEqual(ctx.exception.code, "file_too_large")

    def test_reject_bad_extension(self):
        with self.assertRaises(server.PrototypeError) as ctx:
            self.ingest(name="payload.exe")
        self.assertEqual(ctx.exception.code, "unsupported_extension")

    def test_reject_bad_mime(self):
        with self.assertRaises(server.PrototypeError) as ctx:
            self.ingest(mime="application/x-msdownload")
        self.assertEqual(ctx.exception.code, "unsupported_mime")

    def test_safe_name_no_path_traversal(self):
        m = self.ingest(name="../../evil.pdf")
        a = m["content"]["attachments"][0]
        self.assertEqual(a["file_name"], "evil.pdf")
        self.assertTrue(m["prototype"]["storage_path"].startswith("blobs/"))
        self.assertNotIn("..", m["prototype"]["storage_path"])
        self.assertTrue((self.root / m["prototype"]["storage_path"]).is_file())

    def test_invalid_blob_id(self):
        with self.assertRaises(server.PrototypeError) as ctx:
            self.svc._read_blob("../../etc/passwd")
        self.assertEqual(ctx.exception.code, "invalid_blob")

    def test_missing_request_id(self):
        m = self.svc.mark_displayed(self.ingest()["id"])
        with self.assertRaises(server.PrototypeError) as ctx:
            self.svc.reply_with_file(m["id"], name="a.pdf", mime="application/pdf",
                                     data=b"%PDF", client_request_id="x")
        self.assertEqual(ctx.exception.code, "invalid_request_id")

    def test_unsupported_platform(self):
        with self.assertRaises(server.PrototypeError) as ctx:
            self.ingest(platform="wechat")
        self.assertEqual(ctx.exception.code, "unsupported_platform")

    def test_multipart_parse(self):
        body, ctype = multipart({"platform": "dingtalk", "platform_event_id": "evt-mp"},
                                {"file": ("note.txt", b"hello")})
        fields, files = server.parse_multipart(body, ctype)
        self.assertEqual(fields["platform"], "dingtalk")
        self.assertEqual(files["file"], ("note.txt", b"hello"))


class HttpTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        server.Handler.service = server.FileTransferService(Path(cls.tmp.name) / "store")
        server.Handler.static_dir = server.HERE
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=3)
        cls.tmp.cleanup()

    def req(self, path, body=None, ctype=None):
        url = f"http://127.0.0.1:{self.port}{path}"
        headers = {"Content-Type": ctype} if ctype else {}
        r = urllib.request.Request(url, data=body, headers=headers,
                                   method="POST" if body is not None else "GET")
        try:
            with urllib.request.urlopen(r, timeout=8) as resp:
                raw = resp.read()
                return resp.status, resp.headers, raw
        except urllib.error.HTTPError as e:
            return e.code, e.headers, e.read()

    def test_http_static_and_health(self):
        status, _, raw = self.req("/")
        self.assertEqual(status, 200)
        self.assertIn(b"mock", raw)
        status, _, raw = self.req("/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(raw)["mode"], "offline-prototype")

    def test_http_full_roundtrip(self):
        body, ctype = multipart({"platform": "feishu", "platform_event_id": "evt-http-1",
                                 "platform_file_id": "pf-1"},
                                {"file": ("inbound.pdf", b"%PDF-1.7 in")})
        status, _, raw = self.req("/api/inbound", body, ctype)
        self.assertEqual(status, 200)
        mid = json.loads(raw)["message"]["id"]

        status, _, raw = self.req(f"/api/messages/{mid}/displayed", b"", "application/json")
        self.assertEqual(json.loads(raw)["message"]["status"], "displayed")

        body, ctype = multipart({"client_request_id": "req-http-0001"},
                                {"file": ("reply.pdf", b"%PDF-1.7 out")})
        status, _, raw = self.req(f"/api/messages/{mid}/reply", body, ctype)
        self.assertEqual(status, 200)
        result = json.loads(raw)
        self.assertEqual(result["platform_response"]["platform_code"], 0)
        self.assertTrue(result["platform_response"]["mock"])
        out_id = result["message"]["id"]

        status, headers, raw = self.req(f"/api/files/{out_id}/download")
        self.assertEqual(status, 200)
        self.assertEqual(raw, b"%PDF-1.7 out")
        self.assertIn("reply.pdf", headers.get("Content-Disposition", ""))

        status, _, raw = self.req(f"/api/messages/{mid}/confirm", b"", "application/json")
        self.assertEqual(json.loads(raw)["message"]["status"], "confirmed")
        status, _, raw = self.req("/api/messages")
        self.assertEqual(len(json.loads(raw)["messages"]), 2)

    def test_http_not_found(self):
        status, _, raw = self.req("/api/nope")
        self.assertEqual(status, 404)
        self.assertEqual(json.loads(raw)["code"], "not_found")


if __name__ == "__main__":
    unittest.main(verbosity=2)
