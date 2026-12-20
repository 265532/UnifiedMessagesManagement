#!/usr/bin/env python3
"""IM-03 飞书 Adapter —— 离线可测实现，不含真实平台调用。

边界（引用本文件时必须一并引用）：
- 实现平台专有格式与统一消息之间的转换、回调验签、Token 缓存、发送载荷构造
  与发送编排；网络调用全部通过可注入的 transport 完成。
- 离线单测使用 Mock transport：Mock 通过不等于 M1/M2 通过，不等于真实
  测试企业收发成功，也不等于 IM-03 已验收。真实收发证据须由人工批准后
  在测试企业实际产生，并另行归档为 M1 manifest。
- 凭证只从环境变量或调用方注入的 credentials 读取；本文件与单测都不含
  任何真实 App ID、口令、token 或人员标识。
- 未配置凭证或 transport 时一律失败关闭，绝不伪造平台响应。

接口形态参考（仅形态与字段语义，来自 2026-11-30《飞书凭证联调记录》）：
- 入站：官方 lark-oapi WebSocket 长连接，订阅 im.message.receive_v1，
  免公网 IP 与 HTTP 回调；事件含 message_id / chat_id / chat_type /
  message_type / content（JSON 字符串）/ create_time（毫秒）/
  sender.sender_id.user_id（open_id）。
- 出站：im/v1/messages/{message_id}/reply 原路回复；群机器人 Webhook 加签；
  im/v1/messages?receive_id_type=open_id 主动发送。
- 成功判据：code=0 / msg=success。
- 验签说明：HTTP 回调的 Verification Token 比对是飞书明确机制；自定义机器人
  加签按 HMAC-SHA256(key=timestamp+换行+密钥, msg=空) 形态实现。二者均**未与
  真实飞书回调联调**，上线前须按官方文档校准并实测，不得把本实现当作已验证。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import mimetypes
import os
import threading
import time
from datetime import datetime, timezone
from typing import Any, Callable

from src.adapters.base import PlatformAdapter

# 只登记环境变量名，不写任何凭证值；运行时由 os.environ 或注入的 credentials 提供。
ENV_KEYS = {
    "app_id": "FEISHU_APP_ID",
    "callback_token": "FEISHU_VERIFICATION_TOKEN",
    "webhook_sign_key": "FEISHU_WEBHOOK_SIGN_KEY",
}

SIGNATURE_SKEW_SECONDS = 300
# NFR-02：Token 剩余有效期低于 300 秒即主动刷新（与 .env.example 的
# TOKEN_REFRESH_SKEW_SECONDS 默认值一致）。
TOKEN_REFRESH_SKEW_SECONDS = 300
# NFR-01：平台限流（HTTP 429 或业务码 429）按 500ms 起步、2 倍指数退避后重试。
INITIAL_BACKOFF_MS = 500
BACKOFF_FACTOR = 2
RATE_LIMIT_CODE = 429
# NFR-02：鉴权失败立即刷新 Token 并用新 Token 重发。平台专有失效码只收录本仓库
# 已实际遇到并处理过的 99991668（Token 未生效），其余以 HTTP / 业务码 401、403 判定。
AUTH_FAILURE_CODES = (401, 403, 99991668)
DIRECT = "direct"
GROUP = "group"


def backoff_seconds(retry_ordinal: int) -> float:
    """第 ``retry_ordinal`` 次重试前的等待：0.5s / 1s / 2s / 4s / 8s ..."""
    return INITIAL_BACKOFF_MS / 1000 * BACKOFF_FACTOR ** (max(1, int(retry_ordinal)) - 1)


def is_rate_limited(response: dict) -> bool:
    return any(response.get(key) == RATE_LIMIT_CODE for key in ("http_status", "code"))


def is_auth_failure(response: dict) -> bool:
    return any(response.get(key) in AUTH_FAILURE_CODES for key in ("http_status", "code"))


class AdapterError(ValueError):
    """飞书载荷或配置不符合契约。"""


class CredentialsMissing(AdapterError):
    """未配置凭证或 transport，失败关闭。"""


class PlatformRejected(AdapterError):
    """平台返回非成功码或响应不合法。"""


def sign_webhook(secret: str, timestamp_seconds: str) -> str:
    """自定义机器人加签：base64(HMAC-SHA256(key=timestamp+换行+secret, msg=空))。"""
    key = f"{timestamp_seconds}\n{secret}".encode("utf-8")
    digest = hmac.new(key, b"", hashlib.sha256).digest()
    return base64.b64encode(digest).decode("ascii")


class TokenCache:
    """Token 缓存：剩余有效期低于阈值即刷新；刷新失败不沿用旧值。

    刷新期间在途请求在同一把锁上排队，新 Token 就绪后再继续，避免并发重复刷新；
    平台判定 Token 失效后由 ``invalidate()`` 立即作废缓存。
    """

    def __init__(
        self,
        provider: Callable[[], dict],
        clock: Callable[[], float] | None = None,
        skew_seconds: int = TOKEN_REFRESH_SKEW_SECONDS,
    ):
        self._provider = provider
        self._clock = clock or time.time
        self._skew = skew_seconds
        self._value = ""
        self._expires_at = 0.0
        self._lock = threading.Lock()

    def get(self) -> str:
        with self._lock:
            now = self._clock()
            if self._value and now < self._expires_at - self._skew:
                return self._value
            result = self._provider()
            if not isinstance(result, dict) or not result.get("token"):
                raise PlatformRejected("token 响应缺少 token 字段")
            try:
                ttl = float(result.get("expires_in", 7200))
            except (TypeError, ValueError) as exc:
                raise PlatformRejected("expires_in 非法") from exc
            if ttl <= 0:
                raise PlatformRejected("expires_in 必须为正数")
            self._value = str(result["token"])
            self._expires_at = now + ttl
            return self._value

    def invalidate(self) -> None:
        """平台判定 Token 失效：立即作废缓存，下次 ``get`` 重新向 provider 取值。"""
        with self._lock:
            self._value = ""
            self._expires_at = 0.0


class FeishuAdapter(PlatformAdapter):
    """飞书 Adapter：复用统一接口，把平台差异全部封装在此。"""

    platform = "feishu"

    def __init__(
        self,
        credentials: dict | None = None,
        transport: Callable[[dict], dict] | None = None,
        token_provider: Callable[[], dict] | None = None,
        clock: Callable[[], float] | None = None,
        max_attempts: int = 3,
        token_cache: TokenCache | None = None,
        sleeper: Callable[[float], None] | None = None,
        retry_rejected_only: bool = False,
    ):
        self._credentials = dict(credentials) if credentials is not None else None
        self._transport = transport
        self._clock = clock or time.time
        self._max_attempts = max(1, int(max_attempts))
        # True：只对平台「明确拒绝」的响应（限流 / 鉴权失败）自动重试；其余失败一次即返回，
        # 由调用方转 send_failed。真实发送默认采用该策略，避免结果未知时产生重复消息。
        self._retry_rejected_only = bool(retry_rejected_only)
        # ``token_cache`` 可与 transport 共用同一实例：Adapter 判定失效后作废，
        # transport 的下一次调用即拿到新 Token（NFR-02 的重发路径）。
        self._tokens = token_cache or TokenCache(
            token_provider or self._default_token_provider, clock=clock
        )
        self._sleep = sleeper or time.sleep

    def _config(self, key: str, env_name: str) -> str:
        if self._credentials is not None:
            return str(self._credentials.get(key) or "")
        return os.environ.get(env_name, "")

    def _default_token_provider(self) -> dict:
        # 真实换 token 是平台网络调用；离线路径不发起，明确失败关闭。
        raise CredentialsMissing("未注入 token_provider；真实 token 获取需人工批准与测试企业凭证")

    def get_access_token(self) -> str:
        """供外部编排使用；离线未注入 provider 时抛 CredentialsMissing。"""
        return self._tokens.get()

    @staticmethod
    def _extract_text(content: Any) -> str:
        text = ""
        if isinstance(content, dict):
            text = str(content.get("text") or "")
        elif isinstance(content, str):
            try:
                parsed = json.loads(content)
                text = str(parsed.get("text") or "") if isinstance(parsed, dict) else content
            except json.JSONDecodeError:
                text = content
        else:
            raise AdapterError("content 类型不支持，无法解析为文本")
        if not text.strip():
            raise AdapterError("消息文本为空，无法归一化")
        return text

    @staticmethod
    def _content_object(content: Any) -> dict:
        if isinstance(content, dict):
            return content
        if isinstance(content, str):
            try:
                parsed = json.loads(content)
                return parsed if isinstance(parsed, dict) else {}
            except json.JSONDecodeError:
                return {}
        return {}

    @classmethod
    def _file_attachment(cls, msg_type: str, content: Any) -> dict:
        """PROD-15：把飞书 file/image 消息的 file_key/image_key 归一成契约附件声明。"""
        obj = cls._content_object(content)
        key = obj.get("file_key") if msg_type == "file" else (obj.get("image_key") or obj.get("file_key"))
        if not key:
            raise AdapterError("文件消息缺少 file_key/image_key，无法归一化")
        if msg_type == "image":
            name = str(obj.get("file_name") or f"{key}.png")
            mime = str(obj.get("mime_type") or "image/png")
        else:
            name = str(obj.get("file_name") or key)
            mime = str(obj.get("mime_type") or (mimetypes.guess_type(name)[0] or "application/octet-stream"))
        size = obj.get("size_bytes")
        size = int(size) if isinstance(size, int) and not isinstance(size, bool) and size >= 0 else 0
        return {
            "file_name": name, "mime_type": mime, "size_bytes": size,
            "platform_file_id": str(key), "checksum_sha256": None,
        }

    @staticmethod
    def _occurred_at(raw: Any) -> str:
        if raw is None:
            raise AdapterError("缺少 create_time，拒绝编造事件时间")
        try:
            millis = int(raw)
        except (TypeError, ValueError) as exc:
            raise AdapterError("create_time 不是毫秒时间戳") from exc
        if millis <= 0:
            raise AdapterError("create_time 非法")
        return datetime.fromtimestamp(millis / 1000, tz=timezone.utc).isoformat()

    def normalize(self, raw_payload: dict) -> dict:
        """把飞书长连接事件归一化成 core.mapping.to_unified 需要的通用键。"""
        if not isinstance(raw_payload, dict):
            raise AdapterError("飞书事件载荷必须是对象")
        event = raw_payload.get("event")
        message = event.get("message") if isinstance(event, dict) else None
        if not isinstance(message, dict):
            candidate = raw_payload.get("message")
            message = candidate if isinstance(candidate, dict) else raw_payload
        message_id = message.get("message_id") or raw_payload.get("message_id")
        if not message_id:
            raise AdapterError("缺少 message_id，无法作为 platform_event_id 幂等键")
        chat_id = message.get("chat_id") or raw_payload.get("chat_id")
        if not chat_id:
            raise AdapterError("缺少 chat_id，无法标识会话")
        sender = (
            message.get("sender")
            or (event.get("sender") if isinstance(event, dict) else None)
            or raw_payload.get("sender")
            or {}
        )
        if not isinstance(sender, dict):
            raise AdapterError("sender 必须是对象")
        sender_id_obj = sender.get("sender_id")
        if not isinstance(sender_id_obj, dict):
            sender_id_obj = sender
        sender_id = (
            sender_id_obj.get("user_id")
            or sender_id_obj.get("open_id")
            or sender.get("open_id")
        )
        if not sender_id:
            raise AdapterError("缺少 sender open_id，无法标识发送方")
        chat_type = message.get("chat_type") or raw_payload.get("chat_type") or "p2p"
        conversation_type = GROUP if str(chat_type) in {"group", "2"} else DIRECT
        create_time = message.get("create_time") or raw_payload.get("create_time")
        content_value = message.get("content") or raw_payload.get("content")
        msg_type = str(message.get("message_type") or raw_payload.get("message_type") or "text").lower()
        attachments: list = []
        if msg_type in {"file", "image"}:
            attachments = [self._file_attachment(msg_type, content_value)]
            text = attachments[0]["file_name"]
        else:
            text = self._extract_text(content_value)
        normalized = {
            "event_id": str(message_id),
            "conversation_id": str(chat_id),
            "conversation_type": conversation_type,
            "conversation_title": message.get("chat_name") or raw_payload.get("sender_name"),
            "sender_id": str(sender_id),
            "sender_name": raw_payload.get("sender_name") or message.get("sender_name"),
            "text": text,
            "message_type": "file" if attachments else "text",
            "occurred_at": self._occurred_at(create_time),
            "platform_message_id": str(message_id),
            "reply_to": str(message_id),
        }
        if attachments:
            normalized["attachments"] = attachments
        return normalized

    def build_send_payload(self, outbound: dict) -> dict:
        """把平台无关出站载荷转换成飞书请求体；不发起网络调用。"""
        if not isinstance(outbound, dict):
            raise AdapterError("出站载荷必须是对象")
        text = outbound.get("text")
        media = outbound.get("media")
        if media is None and (not isinstance(text, str) or not text.strip()):
            raise AdapterError("出站文本不能为空")
        request_id = outbound.get("client_request_id")
        if not request_id:
            raise AdapterError("缺少 client_request_id，无法保证幂等")
        channel = outbound.get("channel") or (
            "reply" if outbound.get("reply_to") or outbound.get("message_id") else "webhook"
        )
        if media is not None:
            # PROD-02：msg_type=file/image，content 仅含 file_key/image_key（官方结构）。
            if not isinstance(media, dict) or media.get("kind") not in {"file", "image"}:
                raise AdapterError("media 必须含 kind=file|image，失败关闭")
            kind = media["kind"]
            key_field = "file_key" if kind == "file" else "image_key"
            key_value = media.get(key_field)
            if not key_value:
                raise AdapterError(f"缺少 {key_field}，拒绝发送（失败关闭）")
            if channel == "webhook" and kind == "file":
                raise AdapterError("飞书自定义机器人 webhook 不支持文件消息，失败关闭")
            msg_type = "file" if kind == "file" else "image"
            content = json.dumps({key_field: key_value}, ensure_ascii=False)
            payload: dict[str, Any] = {
                "channel": channel,
                "client_request_id": str(request_id),
                "body": {"msg_type": msg_type, "content": content},
            }
            if channel == "reply":
                reply_to = outbound.get("reply_to") or outbound.get("message_id")
                if not reply_to:
                    raise AdapterError("reply 通道缺少 message_id")
                payload["message_id"] = str(reply_to)
                payload["url"] = f"im/v1/messages/{reply_to}/reply"
            elif channel == "im_send":
                recipient = outbound.get("recipient")
                if not recipient:
                    raise AdapterError("im_send 通道缺少 open_id 收件人")
                payload["receive_id"] = str(recipient)
                payload["url"] = "im/v1/messages?receive_id_type=open_id"
            elif channel == "webhook":
                signing_key = self._config("webhook_sign_key", ENV_KEYS["webhook_sign_key"])
                if not signing_key:
                    raise CredentialsMissing("webhook 通道缺少加签密钥，失败关闭")
                timestamp = str(int(self._clock()))
                payload["timestamp"] = timestamp
                payload["sign"] = sign_webhook(signing_key, timestamp)
                payload["body"] = {
                    "timestamp": timestamp, "sign": payload["sign"],
                    "msg_type": msg_type, "content": content,
                }
            else:
                raise AdapterError(f"未知发送通道: {channel}")
            return payload
        payload: dict[str, Any] = {
            "channel": channel,
            "client_request_id": str(request_id),
            "body": {"msg_type": "text", "content": json.dumps({"text": text}, ensure_ascii=False)},
        }
        if channel == "reply":
            reply_to = outbound.get("reply_to") or outbound.get("message_id")
            if not reply_to:
                raise AdapterError("reply 通道缺少 message_id")
            payload["message_id"] = str(reply_to)
            payload["url"] = f"im/v1/messages/{reply_to}/reply"
        elif channel == "im_send":
            recipient = outbound.get("recipient")
            if not recipient:
                raise AdapterError("im_send 通道缺少 open_id 收件人")
            payload["receive_id"] = str(recipient)
            payload["url"] = "im/v1/messages?receive_id_type=open_id"
        elif channel == "webhook":
            signing_key = self._config("webhook_sign_key", ENV_KEYS["webhook_sign_key"])
            if not signing_key:
                raise CredentialsMissing("webhook 通道缺少加签密钥，失败关闭")
            timestamp = str(int(self._clock()))
            payload["timestamp"] = timestamp
            payload["sign"] = sign_webhook(signing_key, timestamp)
            payload["body"] = {
                "timestamp": timestamp,
                "sign": payload["sign"],
                "msg_type": "text",
                "content": {"text": text},
            }
        else:
            raise AdapterError(f"未知发送通道: {channel}")
        return payload

    def verify_signature(self, headers: dict, body: bytes) -> bool:
        """HTTP 回调校验：Verification Token 比对 + 可选签名；缺配置失败关闭。"""
        if not isinstance(headers, dict) or not isinstance(body, (bytes, bytearray)):
            return False
        token = self._config("callback_token", ENV_KEYS["callback_token"])
        if not token:
            return False
        incoming_token = str(
            headers.get("x-lark-request-token")
            or headers.get("X-Lark-Request-Token")
            or headers.get("verification_token")
            or ""
        )
        if not incoming_token or not hmac.compare_digest(token, incoming_token):
            return False
        incoming_sign = str(
            headers.get("x-lark-signature") or headers.get("X-Lark-Signature") or ""
        )
        if not incoming_sign:
            return True
        timestamp = str(
            headers.get("x-lark-request-timestamp")
            or headers.get("X-Lark-Request-Timestamp")
            or ""
        )
        if not timestamp.isdigit():
            return False
        if abs(int(self._clock()) - int(timestamp)) > SIGNATURE_SKEW_SECONDS:
            return False
        expected = hmac.new(
            f"{timestamp}\n{token}".encode("utf-8"), bytes(body), hashlib.sha256
        ).hexdigest()
        return hmac.compare_digest(expected, incoming_sign)

    def query_receipt(self, receipt_key: str) -> dict:
        """PROD-01 只读回执查询（read_users，7d 窗口）；不做重试编排，失败由调用方降级。"""
        if self._transport is None:
            raise CredentialsMissing("未注入 transport；真机查询需人工批准与测试企业凭证")
        if not receipt_key:
            raise AdapterError("缺少 receipt_key（出站 message_id），拒绝查询")
        return self._transport({"channel": "receipt_query", "receipt_key": receipt_key})

    def upload_media(self, content: bytes, kind: str, file_name: str) -> dict:
        """PROD-02：im/v1/files 或 im/v1/images 上传取 file_key/image_key；失败抛错。"""
        if kind not in {"file", "image"}:
            raise AdapterError("media kind 必须为 file|image，失败关闭")
        if not content:
            raise AdapterError("空文件拒绝上传（失败关闭）")
        if not file_name:
            raise AdapterError("缺少文件名，失败关闭")
        if self._transport is None:
            raise AdapterError("未装配 transport，失败关闭")
        result = self._transport({
            "channel": "media_upload", "kind": kind,
            "file_name": file_name, "content_bytes": content,
        })
        data = result.get("data") if isinstance(result.get("data"), dict) else {}
        key_field = "file_key" if kind == "file" else "image_key"
        key_value = result.get(key_field) or data.get(key_field)
        if not key_value:
            raise AdapterError(f"媒体上传失败: code={result.get('code')} msg={result.get('msg')}")
        return {key_field: key_value}

    def download_media(self, platform_file_id: str, message_id: str | None = None) -> bytes:
        """PROD-15：按入站 file_key 下载消息资源文件；离线路径由注入的 MockTransport 提供。"""
        if not platform_file_id:
            raise AdapterError("缺少 file_key，拒绝下载（失败关闭）")
        if not message_id:
            raise AdapterError("缺少 message_id，无法定位附件消息")
        if self._transport is None:
            raise CredentialsMissing("未注入 transport；真实下载需人工批准与测试企业凭证")
        result = self._transport({
            "channel": "media_download", "platform": "feishu",
            "file_key": str(platform_file_id), "message_id": str(message_id),
        })
        if not isinstance(result, dict):
            raise AdapterError("附件下载响应不是对象")
        content = result.get("content_bytes")
        if not isinstance(content, (bytes, bytearray)):
            raise AdapterError(
                f"附件下载失败: code={result.get('code')} msg={result.get('msg')}"
            )
        return bytes(content)

    def send(self, payload: dict) -> dict:
        """执行发送编排；真实网络调用必须由注入的 transport 完成。"""
        if not isinstance(payload, dict) or not isinstance(payload.get("body"), dict):
            raise AdapterError("发送载荷非法，缺少 body")
        if not payload.get("client_request_id"):
            raise AdapterError("缺少 client_request_id，拒绝非幂等发送")
        if self._transport is None:
            raise CredentialsMissing("未注入 transport；真实发送需人工批准与测试企业凭证")
        failures: list[dict] = []
        backoff_ms: list[int] = []
        token_refreshes = 0
        for attempt in range(1, self._max_attempts + 1):
            response = self._transport(payload)
            if not isinstance(response, dict):
                raise PlatformRejected("平台响应不是对象")
            if response.get("code") == 0:
                return {
                    "ok": True,
                    "code": 0,
                    "attempts": attempt,
                    "client_request_id": payload["client_request_id"],
                    "response": response,
                    "backoff_ms": backoff_ms,
                    "token_refreshes": token_refreshes,
                }
            failures.append({
                "attempt": attempt,
                "code": response.get("code"),
                "msg": response.get("msg"),
            })
            auth_failed = is_auth_failure(response)
            rate_limited = is_rate_limited(response)
            if attempt >= self._max_attempts or (self._retry_rejected_only and not (auth_failed or rate_limited)):
                break
            if auth_failed:
                # 平台已明确拒绝：立即刷新 Token 后重发，不做退避等待。
                self._tokens.invalidate()
                token_refreshes += 1
                continue
            if rate_limited:
                # 限流属明确拒绝：按指数退避等待后重试，仍失败由调用方转 send_failed。
                delay = backoff_seconds(attempt)
                backoff_ms.append(int(round(delay * 1000)))
                self._sleep(delay)
        return {
            "ok": False,
            "code": failures[-1]["code"] if failures else None,
            "attempts": self._max_attempts,
            "client_request_id": payload["client_request_id"],
            "failures": failures,
            "backoff_ms": backoff_ms,
            "token_refreshes": token_refreshes,
        }
