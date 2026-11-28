"""IM-05 前端静态契约单测：API 路由、WS 事件、断线补拉、401 拦截与平台隔离。"""

import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
WEB = ROOT / "web" / "src"

REQUIRED_ROUTES = (
    "/api/v1/auth/login",
    "/api/v1/auth/logout",
    "/api/v1/auth/me",
    "/api/v1/messages",
    "/api/v1/messages/{messageId}/process",
    "/api/v1/messages/{messageId}/reply",
    "/api/v1/messages/{messageId}/retry",
    "/api/v1/todos",
)

WS_EVENTS = (
    "message.created",
    "message.status_changed",
    "message.reply_accepted",
    "message.send_failed",
    "connection.ready",
)


def extract_routes(text):
    return set(re.findall(r"['\"](/api/v1/[^'\"]+)['\"]", text))


def require_contract_route(route, paths):
    if route not in paths:
        raise ValueError(f"契约外路由: {route}")
    return route


class WebContractTests(unittest.TestCase):
    def setUp(self):
        self.paths = set(
            json.loads((ROOT / "contracts" / "openapi.json").read_text(encoding="utf-8"))["paths"]
        )
        self.client_js = (WEB / "api" / "client.js").read_text(encoding="utf-8")
        self.stream_js = (WEB / "api" / "stream.js").read_text(encoding="utf-8")
        self.state_js = (WEB / "store" / "state.js").read_text(encoding="utf-8")

    def test_routes_are_within_frozen_contract(self):
        routes = extract_routes(self.client_js)
        self.assertTrue(routes)
        for route in routes:
            self.assertIn(route, self.paths)

    def test_required_routes_present(self):
        routes = extract_routes(self.client_js)
        for route in REQUIRED_ROUTES:
            self.assertIn(route, routes)

    def test_contract_outside_route_rejected(self):
        with self.assertRaises(ValueError):
            require_contract_route("/api/v1/not-in-contract", self.paths)
        self.assertEqual(
            require_contract_route("/api/v1/messages", self.paths), "/api/v1/messages"
        )

    def test_ws_events_match_design(self):
        for event in WS_EVENTS:
            self.assertIn(event, self.stream_js)

    def test_recovery_tokens_present(self):
        for token in ("cursor", "reconnect", "cursor=", "dedupe"):
            self.assertIn(token, self.stream_js)

    def test_401_interception_and_unauthorized_state(self):
        self.assertIn("401", self.client_js)
        self.assertIn("unauthorized", self.state_js)

    def test_no_platform_private_addresses(self):
        tokens = ("open.feishu.cn", "oapi.dingtalk.com", "api.dingtalk.com", "dingtalk_stream")
        for path in WEB.rglob("*"):
            if path.is_file() and path.suffix.lower() in {".js", ".vue"}:
                text = path.read_text(encoding="utf-8")
                for token in tokens:
                    self.assertNotIn(token, text)

    def test_reply_component_has_no_optimistic_success(self):
        reply = (WEB / "components" / "ConversationReply.vue").read_text(encoding="utf-8")
        self.assertNotRegex(reply, r"(?:status|state)\s*[:=]\s*['\"]replied['\"]")
        for token in ("replying", "send_failed", "retry"):
            self.assertIn(token, reply)


if __name__ == "__main__":
    unittest.main()
