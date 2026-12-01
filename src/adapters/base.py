"""平台适配器抽象接口（IM-02 只留接口）。

真实平台调用属于 IM-03 / IM-04，且两任务 human_required=true，须人工批准与真实
测试企业。核心服务只依赖这里的四个方法，不依赖任何平台 SDK 或专有字段。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class PlatformAdapter(ABC):
    """所有平台适配器的统一契约。"""

    platform: str = ""

    @abstractmethod
    def normalize(self, raw_payload: dict) -> dict:
        """把平台专有事件载荷归一化为通用键，供 core.mapping.to_unified 使用。"""

    @abstractmethod
    def build_send_payload(self, outbound: dict) -> dict:
        """把平台无关出站载荷转换成平台发送接口所需的请求体。"""

    @abstractmethod
    def verify_signature(self, headers: dict, body: bytes) -> bool:
        """校验平台回调签名；未配置密钥时必须失败关闭。"""

    def send(self, payload: dict) -> dict:
        """真实发送。本轮不实现，避免任何未经授权的平台调用。"""
        raise NotImplementedError("真实平台发送未实现；IM-03/IM-04 需人工批准与真实测试企业")
