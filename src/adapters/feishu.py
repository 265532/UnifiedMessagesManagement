"""飞书适配器占位：按 2026-11-28 用户口径本轮跳过，只留接口。

用户明确说明后续自行补齐；本文件不实现验签、发送或 Token 管理，也不发起真实调用。
"""

from __future__ import annotations

from .base import PlatformAdapter


class FeishuAdapter(PlatformAdapter):
    platform = "feishu"

    def normalize(self, raw_payload: dict) -> dict:
        raise NotImplementedError("飞书适配器待用户补齐（2026-11-28 用户口径：暂时跳过）")

    def build_send_payload(self, outbound: dict) -> dict:
        raise NotImplementedError("飞书适配器待用户补齐（2026-11-28 用户口径：暂时跳过）")

    def verify_signature(self, headers: dict, body: bytes) -> bool:
        raise NotImplementedError("飞书适配器待用户补齐（2026-11-28 用户口径：暂时跳过）")
