"""平台 HTTP transport：只负责网络、鉴权头与原始响应保留。

- 平台格式转换、发送载荷构造、成功码判定全部由 ``connectors/*_adapter.py``
  负责；本文件不复制任何 Adapter 业务逻辑。
- 钉钉 v1.0 机器人单聊接口（``robot/oToMessages/batchSend``）按官方文档只返回
  ``processQueryKey`` 与三个接收者列表，不回显 ``errcode``。为让 Adapter 的
  "errcode=0 才算成功"判定可用，这里按 **HTTP 200 且三个列表全为空** 折算
  ``errcode=0``，并在响应里原样保留 ``http_status`` 与三个列表；折算规则在
  证据文件中显式标注，不隐藏。
"""

from __future__ import annotations

import json
import socket
import time
import urllib.error
import urllib.request
from urllib.parse import urlencode

DINGTALK_API = "https://api.dingtalk.com"
FEISHU_API = "https://open.feishu.cn/open-apis"
RECEIVER_LISTS = ("invalidStaffIdList", "filteredStaffIdList", "flowControlledStaffIdList")

# 本机 DNS 对钉钉域名优先返回 IPv6（2401:...），而本机没有 IPv6 出口，连接会
# 长时间无响应（socket 超时对这类黑洞连接不生效）。平台调用一律优先 IPv4；
# 只影响本进程，不修改系统 DNS 与 hosts。
_ORIGINAL_GETADDRINFO = socket.getaddrinfo


def _prefer_ipv4(host, port, family=0, type=0, proto=0, flags=0):
    infos = _ORIGINAL_GETADDRINFO(host, port, family, type, proto, flags)
    if family in (0, socket.AF_UNSPEC):
        ipv4 = [info for info in infos if info[0] == socket.AF_INET]
        if ipv4:
            return ipv4
    return infos


if socket.getaddrinfo is not _prefer_ipv4:
    socket.getaddrinfo = _prefer_ipv4



class TransportError(RuntimeError):
    """网络或平台响应异常，调用方必须失败关闭。"""


def get_json(url: str, headers: dict | None = None, timeout: float = 20.0):
    """GET JSON，返回 (HTTP 状态码, 解析后的响应体)；4xx/5xx 也返回响应体（PROD-01 回执查询）。"""
    request = urllib.request.Request(url, method="GET", headers=headers or {})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", "replace")
            status = response.status
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        status = exc.code
    except urllib.error.URLError as exc:
        raise TransportError(f"网络不可达: {exc.reason}") from exc
    try:
        parsed = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError:
        parsed = {"raw": raw}
    return status, parsed


def get_bytes(url: str, headers: dict | None = None, timeout: float = 60.0):
    """GET 二进制（PROD-15 附件下载），返回 (HTTP 状态码, content-type, 原始字节)。"""
    request = urllib.request.Request(url, method="GET", headers=headers or {})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.headers.get("Content-Type", ""), response.read()
    except urllib.error.HTTPError as exc:
        content_type = exc.headers.get("Content-Type", "") if exc.headers else ""
        return exc.code, content_type, exc.read()
    except urllib.error.URLError as exc:
        raise TransportError(f"网络不可达: {exc.reason}") from exc


def post_json(url: str, body: dict, headers: dict | None = None, timeout: float = 20.0):
    """POST JSON，返回 (HTTP 状态码, 解析后的响应体)；HTTP 4xx/5xx 也返回响应体。"""
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers={"Content-Type": "application/json", **(headers or {})},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", "replace")
            status = response.status
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        status = exc.code
    except urllib.error.URLError as exc:
        raise TransportError(f"网络不可达: {exc.reason}") from exc
    try:
        parsed = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError:
        parsed = {"non_json_body": raw[:500]}
    if not isinstance(parsed, dict):
        parsed = {"non_object_body": parsed}
    return status, parsed


def post_multipart(url: str, fields: dict, file_field: str, filename: str,
                   content: bytes, headers: dict | None = None, timeout: float = 60.0):
    """POST multipart/form-data（PROD-02 媒体上传），返回 (HTTP 状态码, 响应体 dict)。"""
    boundary = "----UnifiedMessagesBoundary7MA4YWxkTrZu0gW"
    parts: list[bytes] = []
    for key, value in fields.items():
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{key}\"\r\n\r\n{value}\r\n".encode("utf-8")
        )
    parts.append(
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"{file_field}\"; filename=\"{filename}\"\r\n"
        f"Content-Type: application/octet-stream\r\n\r\n".encode("utf-8")
    )
    parts.append(content)
    parts.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))
    data = b"".join(parts)
    request = urllib.request.Request(
        url, data=data, method="POST",
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}", **(headers or {})},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", "replace")
            status = response.status
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        status = exc.code
    except urllib.error.URLError as exc:
        raise TransportError(f"网络不可达: {exc.reason}") from exc
    try:
        parsed = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError:
        parsed = {"non_json_body": raw[:500]}
    if not isinstance(parsed, dict):
        parsed = {"non_object_body": parsed}
    return status, parsed


class DingTalkToken:
    """钉钉企业内部应用 accessToken；供 Adapter 的 TokenCache 调用。"""

    def __init__(self, app_key: str, app_secret: str):
        self._app_key = app_key
        self._app_secret = app_secret

    def __call__(self) -> dict:
        status, body = post_json(
            f"{DINGTALK_API}/v1.0/oauth2/accessToken",
            {"appKey": self._app_key, "appSecret": self._app_secret},
        )
        token = body.get("accessToken")
        if status != 200 or not token:
            raise TransportError(
                f"钉钉 accessToken 获取失败: http={status} code={body.get('code')} message={body.get('message')}"
            )
        return {"token": token, "expires_in": body.get("expireIn", 7200)}


class FeishuToken:
    """飞书 tenant_access_token；供 Adapter 的 TokenCache 调用。"""

    def __init__(self, app_id: str, app_secret: str):
        self._app_id = app_id
        self._app_secret = app_secret

    def __call__(self) -> dict:
        status, body = post_json(
            f"{FEISHU_API}/auth/v3/tenant_access_token/internal",
            {"app_id": self._app_id, "app_secret": self._app_secret},
        )
        token = body.get("tenant_access_token")
        if status != 200 or body.get("code") != 0 or not token:
            raise TransportError(
                f"飞书 tenant_access_token 获取失败: http={status} code={body.get('code')} msg={body.get('msg')}"
            )
        return {"token": token, "expires_in": body.get("expire", 7200)}


def _normalize_batch_send(status: int, body: dict) -> dict:
    lists = {name: list(body.get(name) or []) for name in RECEIVER_LISTS}
    if status == 200 and not any(lists.values()):
        return {
            "errcode": 0,
            "errmsg": "ok",
            "http_status": status,
            "processQueryKey": body.get("processQueryKey"),
            **lists,
        }
    return {
        "errcode": body.get("code") or status,
        "errmsg": body.get("message") or body.get("errmsg") or "batchSend rejected",
        "http_status": status,
        "raw": body,
        **lists,
    }


class _CachedToken:
    """把 provider 返回的 ``{"token", "expires_in"}`` 收敛成字符串并缓存。

    Token provider（``DingTalkToken`` / ``FeishuToken``）返回的是字典，直接塞进
    HTTP 头会拼出非法值；这里统一取 ``token`` 字段，并提前 300 秒刷新（NFR-02）。
    ``make_*_transport`` 也可接收外部 ``token_cache``（与 Adapter 共用同一实例）。
    """

    def __init__(self, provider, skew_seconds: float = 300.0):
        self._provider = provider
        self._skew = skew_seconds
        self._value = ""
        self._expires_at = 0.0

    def __call__(self) -> str:
        return self.get()

    def get(self) -> str:
        now = time.time()
        if self._value and now < self._expires_at - self._skew:
            return self._value
        result = self._provider()
        if not isinstance(result, dict) or not result.get("token"):
            raise TransportError("token 响应缺少 token 字段")
        self._value = str(result["token"])
        self._expires_at = now + float(result.get("expires_in", 7200))
        return self._value

    def invalidate(self) -> None:
        """判定 token 失效时强制刷新（如飞书 99991668）。"""
        self._value = ""
        self._expires_at = 0.0


def make_dingtalk_transport(app_key: str, app_secret: str, timeout: float = 20.0, token_cache=None):
    """返回 Adapter 可注入的 transport；每次调用现场取 token（本地缓存）。"""
    token = token_cache or _CachedToken(DingTalkToken(app_key, app_secret))

    def transport(payload: dict) -> dict:
        channel = payload.get("channel")
        if channel == "session_webhook":
            status, body = post_json(payload["url"], payload["body"], timeout=timeout)
            body = dict(body)
            body.setdefault("http_status", status)
            return body
        if channel == "robot_chat":
            status, body = post_json(
                f"{DINGTALK_API}/v1.0/robot/oToMessages/batchSend",
                payload["body"],
                headers={"x-acs-dingtalk-access-token": token.get()},
                timeout=timeout,
            )
            return _normalize_batch_send(status, body)
        if channel == "webhook":
            separator = "&" if "?" in payload["url"] else "?"
            url = payload["url"] + separator + urlencode(
                {"timestamp": payload["timestamp"], "sign": payload["sign"]}
            )
            status, body = post_json(url, payload["body"], timeout=timeout)
            body = dict(body)
            body.setdefault("http_status", status)
            return body
        if channel == "receipt_query":
            url = f"{DINGTALK_API}/v1.0/robot/oToMessages/readStatus?" + urlencode(
                {"robotCode": payload["robot_code"], "processQueryKey": payload["receipt_key"]}
            )
            status, body = get_json(
                url, headers={"x-acs-dingtalk-access-token": token.get()}, timeout=timeout
            )
            body = dict(body)
            body.setdefault("http_status", status)
            return {"ok": status == 200 and not body.get("code"), "response": body}
        if channel == "media_upload":
            # PROD-02：oapi 媒体上传（type=image|file），multipart 字段名 media。
            kind = payload.get("kind") or "file"
            url = "https://oapi.dingtalk.com/media/upload?" + urlencode(
                {"access_token": token.get(), "type": kind}
            )
            status, body = post_multipart(
                url, {}, "media", payload["file_name"], payload["content_bytes"], timeout=timeout
            )
            if body.get("errcode") in (40014, 40001, 42001):
                # 新版 accessToken 与 oapi 不兼容时回退旧版 gettoken（如实记录于 findings）。
                _, legacy = get_json(
                    "https://oapi.dingtalk.com/gettoken?" + urlencode(
                        {"appkey": app_key, "appsecret": app_secret}
                    ), timeout=timeout
                )
                if legacy.get("access_token"):
                    url = "https://oapi.dingtalk.com/media/upload?" + urlencode(
                        {"access_token": legacy["access_token"], "type": kind}
                    )
                    status, body = post_multipart(
                        url, {}, "media", payload["file_name"], payload["content_bytes"], timeout=timeout
                    )
            body = dict(body)
            body.setdefault("http_status", status)
            return body
        if channel == "media_download":
            # PROD-15：钉钉机器人消息文件下载（downloadCode → downloadUrl → 二进制）。
            status, body = post_json(
                f"{DINGTALK_API}/v1.0/robot/messageFiles/download",
                {"downloadCode": payload["download_code"],
                 "robotCode": payload.get("robot_code") or app_key},
                headers={"x-acs-dingtalk-access-token": token.get()},
                timeout=timeout,
            )
            if status != 200 or not body.get("downloadUrl"):
                return {
                    "errcode": body.get("code") or status,
                    "errmsg": body.get("message") or "缺少 downloadUrl",
                    "http_status": status,
                }
            try:
                dl_status, content_type, data = get_bytes(body["downloadUrl"], timeout=timeout)
            except TransportError as exc:
                return {"errcode": -1, "errmsg": str(exc), "http_status": status}
            if dl_status != 200:
                return {"errcode": dl_status, "errmsg": "附件下载失败", "http_status": dl_status}
            return {"http_status": dl_status, "content_type": content_type, "content_bytes": data}
        raise TransportError(f"钉钉不支持的发送通道: {channel}")

    return transport


def make_feishu_transport(app_id: str, app_secret: str, timeout: float = 20.0, token_cache=None):
    """返回 Adapter 可注入的 transport；Authorization 用租户 token。

    飞书刚签发的 token 偶发被回复接口判为 ``99991668``（token 未生效）；该错误
    表示请求未被受理，重取 token 后重试一次是安全的，不会产生重复消息。
    """
    token = token_cache or _CachedToken(FeishuToken(app_id, app_secret))

    def transport(payload: dict) -> dict:
        channel = payload.get("channel")
        if channel in {"reply", "im_send"}:
            url = f"{FEISHU_API}/{payload['url']}"
            status, body = post_json(
                url, payload["body"], headers={"Authorization": f"Bearer {token.get()}"}, timeout=timeout
            )
            if body.get("code") == 99991668:
                token.invalidate()
                status, body = post_json(
                    url, payload["body"], headers={"Authorization": f"Bearer {token.get()}"}, timeout=timeout
                )
            body = dict(body)
            body.setdefault("http_status", status)
            return body
        if channel == "webhook":
            status, body = post_json(payload["url"], payload["body"], timeout=timeout)
            body = dict(body)
            body.setdefault("http_status", status)
            return body
        if channel == "receipt_query":
            url = f"{FEISHU_API}/im/v1/messages/{payload['receipt_key']}/read_users?user_id_type=open_id"
            status, body = get_json(
                url, headers={"Authorization": f"Bearer {token.get()}"}, timeout=timeout
            )
            if body.get("code") == 99991668:
                token.invalidate()
                status, body = get_json(
                    url, headers={"Authorization": f"Bearer {token.get()}"}, timeout=timeout
                )
            body = dict(body)
            body.setdefault("http_status", status)
            return {"ok": status == 200 and body.get("code") == 0, "response": body}
        if channel == "media_upload":
            # PROD-02：图片走 im/v1/images，文件走 im/v1/files（官方 multipart 字段）。
            kind = payload.get("kind") or "file"
            if kind == "image":
                url = f"{FEISHU_API}/im/v1/images"
                fields = {"image_type": "message"}
                file_field = "image"
            else:
                url = f"{FEISHU_API}/im/v1/files"
                ext = (payload.get("file_name") or "").rsplit(".", 1)[-1].lower()
                file_type = ext if ext in {"opus", "mp4", "pdf", "doc", "xls", "ppt"} else "stream"
                fields = {"file_type": file_type, "file_name": payload["file_name"]}
                file_field = "file"
            status, body = post_multipart(
                url, fields, file_field, payload["file_name"], payload["content_bytes"],
                headers={"Authorization": f"Bearer {token.get()}"}, timeout=timeout,
            )
            if body.get("code") == 99991668:
                token.invalidate()
                status, body = post_multipart(
                    url, fields, file_field, payload["file_name"], payload["content_bytes"],
                    headers={"Authorization": f"Bearer {token.get()}"}, timeout=timeout,
                )
            body = dict(body)
            body.setdefault("http_status", status)
            return body
        if channel == "media_download":
            # PROD-15：飞书获取消息中的资源文件（im/v1/messages/{id}/resources/{file_key}?type=file）。
            url = (
                f"{FEISHU_API}/im/v1/messages/{payload['message_id']}/resources/"
                f"{payload['file_key']}?type=file"
            )
            headers = {"Authorization": f"Bearer {token.get()}"}
            status, content_type, data = get_bytes(url, headers=headers, timeout=timeout)
            if status == 200 and "application/json" in (content_type or "").lower():
                try:
                    body = json.loads(data.decode("utf-8", "replace")) if data else {}
                except json.JSONDecodeError:
                    body = {}
                if body.get("code") == 99991668:
                    token.invalidate()
                    status, content_type, data = get_bytes(url, headers={"Authorization": f"Bearer {token.get()}"}, timeout=timeout)
                    if status == 200 and "application/json" not in (content_type or "").lower():
                        return {"http_status": status, "content_type": content_type, "content_bytes": data}
                    try:
                        body = json.loads(data.decode("utf-8", "replace")) if data else {}
                    except json.JSONDecodeError:
                        body = {}
                return {"code": body.get("code") or status, "msg": body.get("msg") or "下载失败",
                        "http_status": status}
            if status != 200:
                return {"code": status, "msg": "下载失败", "http_status": status}
            return {"http_status": status, "content_type": content_type, "content_bytes": data}
        raise TransportError(f"飞书不支持的发送通道: {channel}")

    return transport
