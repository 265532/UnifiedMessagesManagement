"""统一入口认证与会话控制（NFR-13），纯 ASGI、不依赖 FastAPI。

把认证判定从 ``app.py`` 的路由处理器中抽出来，使会话、中间件、验签与口令校验可以
在无框架依赖的环境（CI、Harness 验证解释器）中被直接测试；``app.py`` 只做框架装配。

- 会话：登录后签发 HttpOnly Cookie；**空闲超时 30 分钟自动失效**，并保留 8 小时绝对
  有效期；每次有效访问续期空闲窗口。
- 角色：会话签发时写入 users 表的角色（admin / agent）；管理类 API 由 app.py 的
  ``require_admin`` 依据会话角色返回 403。停用、改密或改角色后由 ``drop_user`` 撤销该
  用户的既有会话，避免旧会话沿用旧权限。
- 受保护范围：``/api/v1/`` 下除登录与健康检查外的全部路由；WebSocket ``/ws/v1``
  未认证以 4401 关闭。
- 口令：优先校验 ``UM_ADMIN_PASSWORD_SHA256``（口令以摘要形式存放），未配置时回落到
  ``UM_ADMIN_PASSWORD`` 明文环境变量（演示账号形态）。
- 边界：本模块只保证「无有效会话不得访问」与会话时效，不替代 HTTPS、CSRF 防护与
  渗透测试；离线单测通过不等于线上认证已被外部验证。
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from datetime import timedelta
from typing import Any, Callable, Mapping

SESSION_COOKIE = "um_session"
SESSION_TTL = timedelta(hours=8)
SESSION_IDLE_MINUTES = 30
WEBSOCKET_PATH = "/ws/v1"
API_PREFIX = "/api/v1"
PUBLIC_API_PATHS = frozenset({"/api/v1/auth/login", "/api/v1/health"})
UNAUTHORIZED_MESSAGE = "未认证或会话失效"
FORBIDDEN_MESSAGE = "需要管理员权限"


class ForbiddenError(Exception):
    """已认证但角色权限不足（app.py 统一映射为 403）。"""


def _idle_minutes_from_env(env: Mapping[str, str] | None = None) -> int:
    """读取 ``SESSION_IDLE_MINUTES``；缺省或非法时取 30 分钟，不因配置错误放宽失效。"""
    source = os.environ if env is None else env
    try:
        value = int(source.get("SESSION_IDLE_MINUTES", SESSION_IDLE_MINUTES))
    except (TypeError, ValueError):
        return SESSION_IDLE_MINUTES
    return value if value > 0 else SESSION_IDLE_MINUTES


class SessionStore:
    """内存会话存储：空闲超时 + 绝对有效期，时钟可注入以便确定性测试。"""

    def __init__(self, clock: Callable[[], float] | None = None, idle_minutes: int | None = None,
                 ttl: timedelta = SESSION_TTL):
        self._sessions: dict[str, dict] = {}
        self._lock = threading.Lock()
        self._clock = clock or time.time
        self._ttl_seconds = ttl.total_seconds()
        self._idle_seconds = (
            _idle_minutes_from_env() if idle_minutes is None else int(idle_minutes)
        ) * 60

    def create(self, username: str, display_name: str, role: str = "admin",
               user_id: int = 1) -> tuple[str, str]:
        token = secrets.token_urlsafe(32)
        now = self._clock()
        expires = now + self._ttl_seconds
        with self._lock:
            self._sessions[token] = {
                "user_id": int(user_id),
                "username": username,
                "display_name": display_name,
                "role": role,
                "session_expires_at": _iso_from_epoch(expires),
                "_expires": expires,
                "_last_seen": now,
            }
        return token, _iso_from_epoch(expires)

    def get(self, token: str | None) -> dict | None:
        """返回有效会话的公开字段；过期、空闲超时或未知令牌返回 None。"""
        if not token:
            return None
        now = self._clock()
        with self._lock:
            record = self._sessions.get(token)
            if not record:
                return None
            expired = (
                now >= record["_expires"]
                or now - record["_last_seen"] >= self._idle_seconds
            )
            if expired:
                self._sessions.pop(token, None)
                return None
            record["_last_seen"] = now
            return {key: value for key, value in record.items() if not key.startswith("_")}

    def drop(self, token: str | None) -> None:
        if token:
            with self._lock:
                self._sessions.pop(token, None)

    def drop_user(self, user_id: int) -> int:
        """撤销某用户的全部会话（停用 / 改密 / 改角色后调用），返回撤销数量。"""
        with self._lock:
            tokens = [
                token for token, record in self._sessions.items()
                if int(record.get("user_id", -1)) == int(user_id)
            ]
            for token in tokens:
                self._sessions.pop(token, None)
        return len(tokens)


def _iso_from_epoch(value: float) -> str:
    from datetime import datetime, timezone

    return datetime.fromtimestamp(value, tz=timezone.utc).isoformat()


def verify_admin_password(username: Any, password: Any, env: Mapping[str, str] | None = None) -> bool:
    """恒定时间口令校验；优先比对 SHA-256 摘要，未配置摘要时回落到明文环境变量。"""
    source = os.environ if env is None else env
    user_ok = hmac.compare_digest(str(username or ""), str(source.get("UM_ADMIN_USERNAME", "admin")))
    digest = str(source.get("UM_ADMIN_PASSWORD_SHA256", "") or "").strip().lower()
    if digest:
        provided = hashlib.sha256(str(password or "").encode("utf-8")).hexdigest()
        password_ok = hmac.compare_digest(provided, digest)
    else:
        password_ok = hmac.compare_digest(
            str(password or ""), str(source.get("UM_ADMIN_PASSWORD", "admin123"))
        )
    return user_ok and password_ok


def session_token(scope: dict) -> str | None:
    """从 ASGI scope 的 Cookie 头取出会话令牌；无 Cookie 返回 None。"""
    for name, value in scope.get("headers") or []:
        if name.decode("latin-1").lower() == "cookie":
            for part in value.decode("latin-1").split(";"):
                key, _, token = part.strip().partition("=")
                if key == SESSION_COOKIE:
                    return token
    return None


def is_protected_path(path: str) -> bool:
    """/api/v1 下除登录与健康检查外的路由都要求有效会话。"""
    if not (path == API_PREFIX or path.startswith(API_PREFIX + "/")):
        return False
    return path not in PUBLIC_API_PATHS


class SessionAuthMiddleware:
    """纯 ASGI 会话中间件：受保护路由无会话返回 401，WebSocket 无会话以 4401 关闭。"""

    def __init__(self, app, sessions: SessionStore):
        self.app = app
        self.sessions = sessions

    async def __call__(self, scope, receive, send) -> None:
        kind = scope.get("type")
        if kind == "websocket":
            if scope.get("path") == WEBSOCKET_PATH and self.sessions.get(session_token(scope)) is None:
                await send({"type": "websocket.close", "code": 4401, "reason": "unauthorized"})
                return
            await self.app(scope, receive, send)
            return
        if kind == "http" and is_protected_path(scope.get("path", "")):
            if self.sessions.get(session_token(scope)) is None:
                body = json.dumps(
                    {"code": "unauthorized", "message": UNAUTHORIZED_MESSAGE, "retryable": False},
                    ensure_ascii=False,
                ).encode("utf-8")
                await send({
                    "type": "http.response.start",
                    "status": 401,
                    "headers": [
                        (b"content-type", b"application/json; charset=utf-8"),
                        (b"content-length", str(len(body)).encode("latin-1")),
                        (b"cache-control", b"no-store"),
                    ],
                })
                await send({"type": "http.response.body", "body": body})
                return
        await self.app(scope, receive, send)


def verify_webhook(
    adapters: Mapping[str, Any], platform: str, headers: Mapping[str, str], body: bytes
) -> tuple[Any, tuple[int, str, str] | None]:
    """Webhook 入站判定：平台未装配 -> 400；验签失败 -> 401；否则返回 (adapter, None)。"""
    adapter = adapters.get(platform)
    if adapter is None:
        return None, (400, "bad_request", f"未知平台: {platform}")
    normalized = {str(key).lower(): value for key, value in (headers or {}).items()}
    if not adapter.verify_signature(normalized, body):
        return None, (401, "signature_invalid", "验签失败")
    return adapter, None


__all__ = [
    "API_PREFIX", "FORBIDDEN_MESSAGE", "ForbiddenError", "PUBLIC_API_PATHS", "SESSION_COOKIE",
    "SESSION_IDLE_MINUTES", "SESSION_TTL", "SessionAuthMiddleware", "SessionStore",
    "UNAUTHORIZED_MESSAGE", "WEBSOCKET_PATH", "is_protected_path", "session_token",
    "verify_admin_password", "verify_webhook",
]
