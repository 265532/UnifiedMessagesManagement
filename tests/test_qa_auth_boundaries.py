"""QA-02 异常与边界 · 认证与未授权访问（NFR-13）。

由 QA 独立编写，针对真实认证装配（``SessionStore`` / 纯 ASGI 会话中间件 / Webhook 验签 /
口令校验）做边界测试；HTTP 与 WebSocket 调用用标准库驱动的最小 ASGI 客户端，不依赖
httpx / TestClient，也不新增第三方依赖。全部为离线用例，不连接真实平台；Mock / 离线
通过不等于线上认证已被外部渗透验证。

说明：``create_app``（FastAPI 装配）本身在无框架依赖的解释器与 CI 中不可导入，因此这里
直接测它所装配的认证组件，并对 ``create_app`` 的接线做源码级静态核对（见最后一个用例）。
"""

import asyncio
import hashlib
import json
import sys
import unittest
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from connectors.feishu_adapter import FeishuAdapter  # noqa: E402
from src.runtime.auth import (  # noqa: E402
    SESSION_COOKIE,
    SessionAuthMiddleware,
    SessionStore,
    verify_admin_password,
    verify_webhook,
)

ROOT = Path(__file__).resolve().parents[1]

# NFR-13：会话空闲超时 30 分钟（1800 秒）自动失效。
SESSION_IDLE_MINUTES = 30
IDLE_WINDOW = timedelta(minutes=SESSION_IDLE_MINUTES)
USERNAME = "qa-admin"
PASSWORD = "qa-only-password"
ADMIN_ENV = {"UM_ADMIN_USERNAME": USERNAME, "UM_ADMIN_PASSWORD": PASSWORD}

# 契约中必须受会话保护的路由（contracts/openapi.json 的路径写法）
PROTECTED_ROUTES = (
    "/api/v1/messages",
    "/api/v1/messages/{message_id}/process",
    "/api/v1/messages/{message_id}/reply",
    "/api/v1/messages/{message_id}/retry",
    "/api/v1/todos",
)
PROTECTED_REQUESTS = {
    PROTECTED_ROUTES[0]: ("GET", "/api/v1/messages"),
    PROTECTED_ROUTES[1]: ("POST", "/api/v1/messages/1/process"),
    PROTECTED_ROUTES[2]: ("POST", "/api/v1/messages/1/reply"),
    PROTECTED_ROUTES[3]: ("POST", "/api/v1/messages/1/retry"),
    PROTECTED_ROUTES[4]: ("GET", "/api/v1/todos"),
}


class EchoApp:
    """中间件下游的占位应用：记录被放行的请求并返回 200。"""

    def __init__(self):
        self.seen = []

    async def __call__(self, scope, receive, send):
        self.seen.append((scope["type"], scope["path"]))
        if scope["type"] == "http":
            await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"application/json")]})
            await send({"type": "http.response.body", "body": b'{"downstream": true}'})


def call(app, method, path, cookie=None, extra_headers=None):
    """用标准库驱动一次 HTTP 请求，返回 (状态码, JSON, 响应头)。"""
    headers = [(b"host", b"qa.test")]
    if cookie:
        headers.append((b"cookie", cookie.encode()))
    for name, value in (extra_headers or {}).items():
        headers.append((name.encode(), value.encode()))
    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method,
        "scheme": "http", "path": path, "raw_path": path.encode(), "query_string": b"",
        "root_path": "", "headers": headers, "client": ("127.0.0.1", 40000), "server": ("qa.test", 80),
    }
    messages = []

    async def receive():
        return {"type": "http.request", "body": b"{}", "more_body": False}

    async def send(message):
        messages.append(message)

    asyncio.run(app(scope, receive, send))
    start = next(item for item in messages if item["type"] == "http.response.start")
    data = b"".join(item.get("body", b"") for item in messages if item["type"] == "http.response.body")
    return start["status"], json.loads(data or b"{}"), start["headers"]


def websocket_close_codes(app, path, cookie=None):
    headers = [(b"host", b"qa.test")]
    if cookie:
        headers.append((b"cookie", cookie.encode()))
    scope = {
        "type": "websocket", "asgi": {"version": "3.0"}, "http_version": "1.1", "scheme": "ws",
        "path": path, "raw_path": path.encode(), "query_string": b"", "root_path": "",
        "headers": headers, "client": ("127.0.0.1", 40000), "server": ("qa.test", 80), "subprotocols": [],
    }
    messages = []

    async def receive():
        return {"type": "websocket.connect"}

    async def send(message):
        messages.append(message)

    asyncio.run(app(scope, receive, send))
    return [item["code"] for item in messages if item["type"] == "websocket.close"]


class AuthBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.clock = {"now": 1_000_000.0}
        self.sessions = SessionStore(clock=lambda: self.clock["now"], idle_minutes=SESSION_IDLE_MINUTES)
        self.downstream = EchoApp()
        self.app = SessionAuthMiddleware(self.downstream, self.sessions)

    def login(self):
        token, _ = self.sessions.create(USERNAME, USERNAME)
        return f"{SESSION_COOKIE}={token}"

    def test_login_accepts_valid_password_and_rejects_wrong_password(self):
        self.assertTrue(verify_admin_password(USERNAME, PASSWORD, ADMIN_ENV))
        self.assertFalse(verify_admin_password(USERNAME, "wrong-password", ADMIN_ENV))
        self.assertFalse(verify_admin_password("someone-else", PASSWORD, ADMIN_ENV))
        self.assertFalse(verify_admin_password(USERNAME, "", ADMIN_ENV))

    def test_protected_routes_return_401_without_session(self):
        for route, (method, path) in PROTECTED_REQUESTS.items():
            with self.subTest(route=route):
                status, payload, _ = call(self.app, method, path)
                self.assertEqual(status, 401, f"{route} 未认证不得访问")
                self.assertEqual(payload["code"], "unauthorized")
        self.assertEqual(self.downstream.seen, [], "被拒绝的请求不得到达下游应用")

    def test_session_cookie_grants_access_to_protected_routes(self):
        cookie = self.login()
        for route, (method, path) in PROTECTED_REQUESTS.items():
            with self.subTest(route=route):
                status, _, _ = call(self.app, method, path, cookie=cookie)
                self.assertEqual(status, 200)

    def test_public_routes_are_not_blocked(self):
        for method, path in (("POST", "/api/v1/auth/login"), ("GET", "/api/v1/health")):
            with self.subTest(path=path):
                status, _, _ = call(self.app, method, path)
                self.assertEqual(status, 200, "登录与健康检查不得被会话中间件拦截")

    def test_session_expires_after_30_minutes_idle(self):
        cookie = self.login()
        self.clock["now"] += (IDLE_WINDOW - timedelta(seconds=1)).total_seconds()
        status, _, _ = call(self.app, "GET", "/api/v1/messages", cookie=cookie)
        self.assertEqual(status, 200, "空闲不足 30 分钟不应失效")
        self.clock["now"] += IDLE_WINDOW.total_seconds() + 1
        status, payload, _ = call(self.app, "GET", "/api/v1/messages", cookie=cookie)
        self.assertEqual(status, 401, "空闲超过 30 分钟必须失效")
        self.assertEqual(payload["code"], "unauthorized")

    def test_activity_slides_idle_window(self):
        cookie = self.login()
        for _ in range(3):
            self.clock["now"] += (IDLE_WINDOW - timedelta(minutes=1)).total_seconds()
            status, _, _ = call(self.app, "GET", "/api/v1/todos", cookie=cookie)
            self.assertEqual(status, 200, "有活动时应续期空闲窗口")
        self.clock["now"] += IDLE_WINDOW.total_seconds() + 1
        status, _, _ = call(self.app, "GET", "/api/v1/todos", cookie=cookie)
        self.assertEqual(status, 401)

    def test_session_still_expires_at_absolute_ttl_when_active(self):
        cookie = self.login()
        # 16 次续期后累计约 7 小时 44 分，仍在 8 小时绝对有效期内
        for _ in range(16):
            self.clock["now"] += (IDLE_WINDOW - timedelta(minutes=1)).total_seconds()
            status, _, _ = call(self.app, "GET", "/api/v1/todos", cookie=cookie)
            self.assertEqual(status, 200)
        # 距上次活动仅 16 分钟（未空闲超时），但累计已超过 8 小时绝对有效期
        self.clock["now"] += timedelta(minutes=16, seconds=1).total_seconds()
        status, _, _ = call(self.app, "GET", "/api/v1/todos", cookie=cookie)
        self.assertEqual(status, 401)

    def test_logout_invalidates_session(self):
        cookie = self.login()
        status, _, _ = call(self.app, "GET", "/api/v1/messages", cookie=cookie)
        self.assertEqual(status, 200)
        # 登出：登录处理器调用 sessions.drop(token) 清除会话
        self.sessions.drop(cookie.split("=", 1)[1])
        status, payload, _ = call(self.app, "GET", "/api/v1/messages", cookie=cookie)
        self.assertEqual(status, 401, "登出后同一会话不得复用")
        self.assertEqual(payload["code"], "unauthorized")

    def test_websocket_without_session_is_rejected_with_4401(self):
        self.assertEqual(websocket_close_codes(self.app, "/ws/v1"), [4401])
        self.assertEqual(self.downstream.seen, [])
        codes = websocket_close_codes(self.app, "/ws/v1", cookie=self.login())
        self.assertEqual(codes, [], "已认证的 WebSocket 应放行给下游")
        self.assertEqual(self.downstream.seen, [("websocket", "/ws/v1")])

    def test_webhook_with_invalid_signature_returns_401(self):
        adapters = {"feishu": FeishuAdapter(credentials={"callback_token": "qa-callback-token", "webhook_sign_key": ""})}
        adapter, failure = verify_webhook(
            adapters, "feishu", {"x-lark-request-token": "not-the-configured-value"}, b"{}"
        )
        self.assertIsNone(adapter)
        self.assertEqual(failure[0], 401)
        self.assertEqual(failure[1], "signature_invalid")
        adapter, failure = verify_webhook(adapters, "feishu", {}, b"{}")
        self.assertEqual(failure[1], "signature_invalid", "缺少验签头同样失败关闭")
        adapter, failure = verify_webhook(adapters, "feishu", {"x-lark-request-token": "qa-callback-token"}, b"{}")
        self.assertIsNone(failure)
        self.assertIsNotNone(adapter)
        adapter, failure = verify_webhook({}, "feishu", {}, b"{}")
        self.assertEqual(failure[0], 400, "未装配平台应明确拒绝")

    def test_hashed_admin_password_is_accepted(self):
        digest = hashlib.sha256(PASSWORD.encode()).hexdigest()
        env = {"UM_ADMIN_USERNAME": USERNAME, "UM_ADMIN_PASSWORD_SHA256": digest}
        self.assertTrue(verify_admin_password(USERNAME, PASSWORD, env))
        self.assertFalse(verify_admin_password(USERNAME, "wrong-password", env))

    def test_session_store_rejects_unknown_token(self):
        self.assertIsNone(self.sessions.get("unknown-session-token"))
        self.assertIsNone(self.sessions.get(None))

    def test_create_app_wires_session_middleware_and_webhook_check(self):
        """静态核对：create_app 必须把会话中间件与验签判定接入请求链路。"""
        source = (ROOT / "src/runtime/app.py").read_text(encoding="utf-8")
        self.assertIn("SessionAuthMiddleware(", source, "create_app 必须以会话中间件包裹应用")
        self.assertIn("SessionStore(", source, "create_app 必须创建会话存储")
        self.assertIn("verify_webhook(", source, "Webhook 入口必须走统一验签判定")
        self.assertIn("verify_admin_password(", source, "登录必须走统一口令校验")


if __name__ == "__main__":
    unittest.main()
