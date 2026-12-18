"""DEF-01 回归：合法 JSON 但非对象的请求体必须 422，不得 500。

覆盖 login / process / reply / confirm / ai-active 五个写端点 × 字符串/数组/数字/null/布尔
五类非对象体；并锁定两条既有口径不回退：非法 JSON 裸字节仍 422、retry 设计上容忍
非对象体（未知消息返回 404 而非 500）。全部离线用例：内存库 + Mock 装配，不连接真实平台。
缺陷登记见 docs/testing/defect-register.md。
"""

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.core import schema  # noqa: E402
from src.runtime.repo import RuntimeRepo  # noqa: E402

try:
    from fastapi.testclient import TestClient
except ImportError:
    TestClient = None

HAS_WEB_FRAMEWORK = TestClient is not None

NON_OBJECT_BODIES = {
    "字符串": b'"not-json"',
    "数组": b"[1,2]",
    "数字": b"42",
    "null": b"null",
    "布尔": b"true",
}

WRITE_ENDPOINTS = (
    ("POST", "/api/v1/auth/login"),
    ("POST", "/api/v1/messages/{mid}/process"),
    ("POST", "/api/v1/messages/{mid}/reply"),
    ("POST", "/api/v1/messages/{mid}/confirm"),
    ("PUT", "/api/v1/ai/active"),
)

JSON_HEADER = {"Content-Type": "application/json"}


@unittest.skipUnless(HAS_WEB_FRAMEWORK, "解释器缺少 Web 框架测试客户端，跳过 HTTP 流程用例")
class NonObjectBodyTests(unittest.TestCase):
    def setUp(self):
        from src.runtime.app import create_app
        from src.runtime.hub import EventHub

        self.repo = RuntimeRepo(":memory:")
        result = self.repo.store.insert_inbound(schema.sample_inbound("dingtalk", "evt-def01-1"))
        self.mid = result["message_id"]
        self.addCleanup(self.repo.store.close)
        self.env = patch.dict(os.environ, {"UM_ADMIN_USERNAME": "def01-admin", "UM_ADMIN_PASSWORD": "placeholder-password"})
        self.env.start()
        self.addCleanup(self.env.stop)
        app = create_app(self.repo, EventHub(), outbox=None, adapters={})
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        login = self.client.post("/api/v1/auth/login", json={"username": "def01-admin", "password": "placeholder-password"})
        self.assertEqual(login.status_code, 200)

    def test_non_object_json_bodies_return_422(self):
        for method, template in WRITE_ENDPOINTS:
            path = template.format(mid=self.mid)
            for label, payload in NON_OBJECT_BODIES.items():
                with self.subTest(endpoint=path, body=label):
                    resp = self.client.request(method, path, content=payload, headers=JSON_HEADER)
                    self.assertEqual(resp.status_code, 422, "非对象请求体必须校验拒绝，不得落入 500")
                    self.assertEqual(resp.json()["code"], "validation_error")

    def test_invalid_json_still_422(self):
        for method, template in WRITE_ENDPOINTS:
            path = template.format(mid=self.mid)
            with self.subTest(endpoint=path):
                resp = self.client.request(method, path, content=b"not-json", headers=JSON_HEADER)
                self.assertEqual(resp.status_code, 422)
                self.assertEqual(resp.json()["code"], "validation_error")

    def test_retry_tolerates_non_object_body_by_design(self):
        resp = self.client.post("/api/v1/messages/999999/retry", content=b"true", headers=JSON_HEADER)
        self.assertEqual(resp.status_code, 404, "retry 容忍非对象体，未知消息应 404 而非 500")


if __name__ == "__main__":
    unittest.main()