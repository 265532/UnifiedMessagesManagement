"""CL-01 独立演示入口：python -m src.runtime.demo_serve --port 8001

隔离设计（方案 v2 §4.1，真实入口 serve.py 字节级零改动）：
- 独立演示库 ``.runtime/demo.sqlite3``，与真实库 ``.runtime/unified.sqlite3`` 互不相干；
- 装配复用 RuntimeRepo / Ingress / OutboxSender（经 DemoRuntime，与真实模式同一套类），
  演示回复走本文件的 MockTransport，不向真实平台发送、不读取真实凭据；
- **不启动平台长连接**（不启动钉钉 Stream / 飞书 WS），演示事件只能由 demo 端点注入；
- reset 只清演示库；两进程可并存（真实 8000 / 演示 8001），答辩现场即时切换。

边界：演示路径通过不等于真实平台现场验收；合成事件全程带「演示」标识。
本模块顶层只导入标准库与纯运行时模块；FastAPI/uvicorn 在 main 内惰性导入。
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.runtime.demo import DemoRuntime  # noqa: E402
from src.runtime.hub import EventHub  # noqa: E402
from src.runtime.repo import RuntimeRepo  # noqa: E402

DINGTALK_DEMO_OK = {
    "errcode": 0,
    "errmsg": "ok",
    "http_status": 200,
    "processQueryKey": "pq-demo-cl01",
    "invalidStaffIdList": [],
    "filteredStaffIdList": [],
    "flowControlledStaffIdList": [],
}
FEISHU_DEMO_OK = {
    "code": 0,
    "msg": "success",
    "http_status": 200,
    "data": {"message_id": "om_demo_reply_cl01"},
}


class MockTransport:
    """演示专用平台通道：记录请求并返回预设成功响应，不发出任何网络请求。"""

    def __init__(self, response: dict):
        self.response = response
        self.requests: list = []

    def __call__(self, request: dict) -> dict:
        self.requests.append(dict(request))
        return dict(self.response)


def build_demo_adapters() -> tuple:
    """装配两个平台 Adapter，transport 全部为 MockTransport；不读取真实凭据。"""
    from connectors.dingtalk_adapter import DingTalkAdapter
    from connectors.feishu_adapter import FeishuAdapter

    transports = {
        "dingtalk": MockTransport(DINGTALK_DEMO_OK),
        "feishu": MockTransport(FEISHU_DEMO_OK),
    }
    adapters = {
        "dingtalk": DingTalkAdapter(
            credentials={"client_id": "demo-robot-cl01", "signing_key": ""},
            transport=transports["dingtalk"],
            max_attempts=1,
        ),
        "feishu": FeishuAdapter(
            credentials={"app_id": "cli-demo-cl01", "webhook_sign_key": ""},
            transport=transports["feishu"],
            max_attempts=1,
        ),
    }
    return adapters, transports


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="统一消息管理 · CL-01 独立演示入口（不启动平台长连接）")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8001)
    parser.add_argument("--db", default=str(ROOT / ".runtime" / "demo.sqlite3"))
    parser.add_argument("--static", default=str(ROOT / "web" / "dist"))
    parser.add_argument("--check", action="store_true", help="只检查演示装配，不启动服务")
    args = parser.parse_args(argv)

    Path(args.db).parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

    adapters, _transports = build_demo_adapters()
    # 独立演示库 demo.sqlite3：reset 只清这个库，真实库永不触碰
    repo = RuntimeRepo(args.db)
    hub = EventHub()
    demo = DemoRuntime(repo, hub, adapters, demo_db=args.db)

    if args.check:
        print(f"DEMO_READY adapters={','.join(sorted(adapters))} db={args.db} platforms=mock")
        return 0

    from src.runtime.app import create_app

    app = create_app(
        repo, hub, demo.outbox, adapters,
        static_dir=args.static, ingress=demo.ingress, demo=demo,
    )

    import uvicorn

    print(
        f"DEMO_READY url=http://{args.host}:{args.port}/ 演示模式（MockTransport，不启动平台长连接）",
        flush=True,
    )
    uvicorn.run(app, host=args.host, port=args.port, log_level="info", access_log=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())