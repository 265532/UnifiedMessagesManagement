"""飞书适配器占位（IM-02 只留接口）。

2026-11-28 曾按用户口径「飞书暂时跳过、留下接口、后续由用户补齐」；该口径已于
2026-11-30 13:00 由用户明确撤销，飞书 Adapter 改由本项目实现，见
`connectors/feishu_adapter.py`（IM-03）。

本文件仍保留 IM-02 的接口占位语义，不实现验签、发送或 Token 管理，也不发起
真实调用；真实平台调用须人工批准与真实测试企业。
"""

from __future__ import annotations

from .base import PlatformAdapter


class FeishuAdapter(PlatformAdapter):
    platform = "feishu"

    def normalize(self, raw_payload: dict) -> dict:
        raise NotImplementedError("IM-02 接口占位；飞书实现见 connectors/feishu_adapter.py（IM-03）")

    def build_send_payload(self, outbound: dict) -> dict:
        raise NotImplementedError("IM-02 接口占位；飞书实现见 connectors/feishu_adapter.py（IM-03）")

    def verify_signature(self, headers: dict, body: bytes) -> bool:
        raise NotImplementedError("IM-02 接口占位；飞书实现见 connectors/feishu_adapter.py（IM-03）")
