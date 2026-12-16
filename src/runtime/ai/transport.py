"""PROD-06 模型调用通道：Mock 供应商离线可用，真实供应商走 OpenAI 兼容接口。

密钥只从环境变量读取（注册表登记变量名），绝不入库、绝不返回前端。
``opener`` 可注入，离线单测用假 opener 覆盖成功/超时/HTTP 错误三分支，不发起真实请求。
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request

from .registry import MODELS, PROVIDERS

PROMPT = "用不超过 80 字概括以下消息的要点，保留诉求与时间信息：\n"


def mock_complete(model_id: str, message: dict) -> str:
    text = (message.get("content") or {}).get("text") or ""
    limit = 60 if model_id.endswith("/fast") else 120
    return f"【摘要】{text[:limit]}"


def make_client(registry, opener=None, timeout: float = 8.0):
    """返回 ``call(model_id, message) -> str``；缺密钥抛 KeyError，超时抛 TimeoutError。"""
    send = opener or urllib.request.urlopen

    def call(model_id: str, message: dict) -> str:
        model = MODELS[model_id]
        provider = PROVIDERS[model["provider"]]
        if provider["kind"] == "mock":
            return mock_complete(model_id, message)
        key = registry.env.get(provider["key_env"], "")
        if not key:
            raise KeyError("missing_key")
        text = (message.get("content") or {}).get("text") or ""
        payload = {
            "model": model["api_model"],
            "messages": [{"role": "user", "content": PROMPT + text[:model["max_chars"]]}],
            "max_tokens": 200,
        }
        request = urllib.request.Request(
            provider["endpoint"],
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
        )
        try:
            with send(request, timeout=timeout) as response:
                body = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"provider_http_{exc.code}") from exc
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, (TimeoutError, OSError)) and "timed out" in str(exc.reason):
                raise TimeoutError("provider_timeout") from exc
            raise RuntimeError(f"provider_unreachable: {exc.reason}") from exc
        return body["choices"][0]["message"]["content"]

    return call