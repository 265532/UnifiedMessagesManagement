"""钉钉适配器占位：保留接口，本轮不发起真实调用。

按 2026-11-28 用户授权，可参考 main 分支 demo 接入文档中的调用形态（仅形态与字段
语义），供后续 IM-04 设计：入站有长连接与 HTTP 回调两种入口、事件唯一标识可作幂等
键、单向群机器人通道仅支持文本、发送需 HMAC 加签与毫秒时间戳、机器人单聊的收件人
须用通讯录真实 userId 而非回调里的加密 senderId、单聊会话名按昵称回落。

本文件不复制任何真实 AppKey / Webhook 地址 / 口令 / 人员标识，也不发起真实调用；
IM-04 仍须人工批准与真实测试企业后单独开工。
"""

from __future__ import annotations

from .base import PlatformAdapter


class DingTalkAdapter(PlatformAdapter):
    platform = "dingtalk"

    def normalize(self, raw_payload: dict) -> dict:
        raise NotImplementedError("钉钉真实入站解析留待 IM-04（需人工批准与真实测试企业）")

    def build_send_payload(self, outbound: dict) -> dict:
        raise NotImplementedError("钉钉真实发送载荷构造留待 IM-04（需人工批准）")

    def verify_signature(self, headers: dict, body: bytes) -> bool:
        raise NotImplementedError("钉钉回调验签留待 IM-04（需人工批准）")
