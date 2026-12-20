"""CL-01 演示模式：合成事件全部走真实管线，demo 端点不进冻结契约（ADR-0003）。

红线（方案 v2）：
- inject 构造平台形状 raw payload 后经真实 ``ingress.handle(platform, raw)``
  完成 normalize / 去重 / 入库 / WS 广播，不伪造状态、不绕过管线；
- duplicate 重投同一 ``platform_event_id``，命中核心层真实去重分支；
  409 是 demo 端点的自定义响应（现有 ingress duplicate 分支是"记录并原样返回"）；
- reset 只清空独立演示库（demo_db 标记），真实库永不触碰；
- 演示回复由 demo_serve 装配的 MockTransport 承接，不连接真实平台、不向真实用户发消息；
- demo 端点（inject/duplicate/reset/mode）仅由独立演示入口挂载，真实入口 serve.py 不挂载。

本模块顶层只导入标准库与纯运行时模块；FastAPI 在 register_demo_routes 内惰性导入。
"""

from __future__ import annotations

import json
import time
import uuid

from .ingress import Ingress
from .outbox import OutboxSender
from .repo import RuntimeRepo
from .sandbox import SandboxRunner, list_scenarios

__all__ = ["DemoRuntime", "DEMO_PLATFORMS", "register_demo_routes"]

DEMO_PLATFORMS = ("dingtalk", "feishu")
DEMO_TABLES = ("messages", "message_status_history", "outbox_events", "feedback_events", "reply_contexts")


def _demo_event_id(platform: str) -> str:
    suffix = uuid.uuid4().hex[:12]
    return f"msg-demo-dt-{suffix}" if platform == "dingtalk" else f"om_demo_fs_{suffix}"


def build_demo_raw(platform: str, text: str, sender_name: str = "演示同事") -> dict:
    """构造平台形状的原始回调体（合成事件，文本带「演示」标识）。"""
    event_id = _demo_event_id(platform)
    now_ms = int(time.time() * 1000)
    marked = text if text.startswith("【演示】") else f"【演示】{text}"
    if platform == "dingtalk":
        return {
            "msgId": event_id,
            "senderId": f"$:LWCP_v1:$demo-{event_id}",
            "senderStaffId": f"staff-demo-{event_id[-6:]}",
            "senderNick": sender_name,
            "conversationType": "1",
            "conversationId": f"cid-demo-{event_id[-6:]}",
            "sessionWebhook": "",
            "createAt": now_ms,
            "text": {"content": marked},
        }
    if platform == "feishu":
        return {
            "message_id": event_id,
            "chat_id": "oc_demo_cl01",
            "chat_type": "group",
            "message_type": "text",
            "content": json.dumps({"text": marked}, ensure_ascii=False),
            "create_time": str(now_ms),
            "sender": {"sender_id": {"open_id": "ou_demo_cl01", "user_id": "user_demo_cl01"}},
            "sender_name": sender_name,
        }
    raise ValueError(f"不支持的演示平台: {platform}")


class DemoRuntime:
    """演示装配：复用 RuntimeRepo / Ingress / OutboxSender（与真实模式同一套类）。

    ``demo_db`` 是独立演示库路径标记；reset 只清这个库，真实库永不触碰。
    """

    def __init__(self, repo: RuntimeRepo, hub, adapters: dict, demo_db: str):
        self.repo = repo
        self.hub = hub
        self.adapters = adapters
        self.demo_db = demo_db
        self.ingress = Ingress(repo, hub, adapters)
        self.outbox = OutboxSender(repo, adapters, hub)
        self._last_raw: dict = {}

    def inject(self, platform: str, text: str | None = None) -> dict:
        """合成新消息：真实 ingress.handle 完成 normalize/去重/入库/广播。"""
        if platform not in DEMO_PLATFORMS:
            return {"result": "unsupported_platform", "platform": platform}
        raw = build_demo_raw(platform, text or "请确认今天的工作安排")
        result = self.ingress.handle(platform, raw)
        if result.get("result") == "accepted":
            self._last_raw[platform] = raw
        return {
            "demo": True,
            "platform": platform,
            "result": result.get("result"),
            "message_id": result.get("message_id"),
            "status": result.get("status"),
        }

    def duplicate(self, platform: str) -> dict:
        """重投最近一次注入的同一 platform_event_id，走真实去重分支。"""
        raw = self._last_raw.get(platform)
        if raw is None:
            return {"demo": True, "result": "no_prior_event", "platform": platform}
        replay = self.ingress.handle(platform, dict(raw))
        return {
            "demo": True,
            "platform": platform,
            "result": replay.get("result"),
            "status": replay.get("status"),
            "platform_event_id": raw.get("msgId") or raw.get("message_id"),
        }

    def reset(self) -> dict:
        """只清空演示库（demo_db）；真实库与本方法无任何连接。"""
        with self.repo.lock:
            conn = self.repo.store.conn
            cleared = self.repo.store.count_messages()
            for table in DEMO_TABLES:
                conn.execute(f"DELETE FROM {table}")
            if conn.is_mysql:
                for table in DEMO_TABLES:
                    conn.execute(f"ALTER TABLE {table} AUTO_INCREMENT = 1")
            else:
                conn.execute(
                    "DELETE FROM sqlite_sequence WHERE name IN (%s)" % ",".join("?" for _ in DEMO_TABLES),
                    DEMO_TABLES,
                )
            # PROD-14：忽略标记按 message_id 存放，演示库 id 会复用，必须一并清空。
            from .batch import IgnoreStore

            IgnoreStore(conn, lock=self.repo.lock).clear_all()
            # PROD-13：待办附加字段同理按 message_id 存放，不清会挂到新消息上。
            from .todo_ext import TodoExtStore

            TodoExtStore(conn, lock=self.repo.lock).clear_all()
            # PROD-15：附件元数据与 blob 也按 message_id 关联，演示库重置时一并清空。
            from .attachments import AttachmentStore

            AttachmentStore(conn, lock=self.repo.lock).clear_all()
            # PROD-20：建议卡按 message_id 关联，演示库 id 复用时会挂错，重置时一并清空。
            from .advisor import clear_advice_cards

            clear_advice_cards(conn, lock=self.repo.lock)
            # PROD-21：简报快照含 message_id 回链，演示库 id 复用会指向错消息，重置时一并清空。
            from .briefing import clear_briefings

            clear_briefings(conn, lock=self.repo.lock)
            # PROD-23：规则定义/命中/标记与演示库消息关联，重置时一并清空。
            from .rules import clear_rules

            clear_rules(conn, lock=self.repo.lock)
            # PROD-25：统一事件成员/操作日志与演示库消息关联，重置时一并清空。
            from .events import clear_events

            clear_events(conn, lock=self.repo.lock)
            conn.commit()
        self._last_raw.clear()
        return {"ok": True, "demo_db": self.demo_db, "cleared_messages": cleared}


def register_demo_routes(app, demo: DemoRuntime, require) -> None:
    """挂载 demo 端点（契约外，ADR-0003 决策 2）；仅演示入口调用。"""
    from fastapi import Request
    from fastapi.responses import JSONResponse

    # FastAPI 依据端点函数的模块 globals 解析注解；Request 为惰性导入，
    # 这里注入模块 globals 使 `request: Request` 可被识别为请求对象而非查询参数。
    # 顶层仍不导入 FastAPI（CI 无依赖解释器可导入本模块）。
    globals()["Request"] = Request

    def _error(status: int, code: str, message: str) -> JSONResponse:
        return JSONResponse(status_code=status, content={"code": code, "message": message, "retryable": False})

    async def _body(request: Request) -> dict:
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001 - demo 端点允许空体
            body = {}
        return body if isinstance(body, dict) else {}

    @app.get("/api/v1/demo/mode")
    async def demo_mode(request: Request):
        require(request)
        return {
            "demo": True,
            "platforms": list(DEMO_PLATFORMS),
            "notice": "演示模式：合成事件经真实管线，回复走 MockTransport，不连接真实平台",
        }

    @app.post("/api/v1/demo/inject")
    async def demo_inject(request: Request):
        require(request)
        body = await _body(request)
        platform = str(body.get("platform") or "")
        if platform not in DEMO_PLATFORMS:
            return _error(422, "validation_error", f"platform 只能是 {DEMO_PLATFORMS}")
        return demo.inject(platform, body.get("text"))

    @app.post("/api/v1/demo/duplicate")
    async def demo_duplicate(request: Request):
        require(request)
        body = await _body(request)
        platform = str(body.get("platform") or "")
        if platform not in DEMO_PLATFORMS:
            return _error(422, "validation_error", f"platform 只能是 {DEMO_PLATFORMS}")
        result = demo.duplicate(platform)
        if result.get("result") == "duplicate":
            # demo 端点自定义响应：重复事件以 409 呈现（核心分支本身是记录并原样返回）
            return JSONResponse(status_code=409, content=result)
        return result

    @app.post("/api/v1/demo/reset")
    async def demo_reset(request: Request):
        require(request)
        return demo.reset()

    # --- PROD-22 可靠性沙盘（契约外，仅演示入口挂载；ADR-0010） ---------------
    runner = SandboxRunner(demo.repo, demo.hub, demo.ingress)

    @app.get("/api/v1/demo/scenarios")
    async def demo_scenarios(request: Request):
        """列出可靠性演练场景（5 个）：预期、说明与对应单测名。"""
        require(request)
        return list_scenarios()

    @app.post("/api/v1/demo/scenarios/{scenario_id}/run")
    async def demo_scenario_run(request: Request, scenario_id: str):
        """执行一个可靠性演练：合成事件 + 沙盘 MockTransport，返回预期对照/状态流转/重试/降级。"""
        require(request)
        try:
            return runner.run(scenario_id)
        except KeyError:
            return _error(404, "not_found", f"未知沙盘场景: {scenario_id}")
