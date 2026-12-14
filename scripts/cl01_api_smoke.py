"""CL-01 接口层本机冒烟（QA-02 先例：带依赖解释器实跑，非 Harness 验证命令）。

用法：python scripts/cl01_api_smoke.py
需要安装 fastapi / httpx 的解释器；验证解释器与 CI 不运行本脚本。

覆盖：登录 → demo/mode → inject → process → reply（后台发送）→ confirm
（省略 client_request_id 的人工确认路径）→ 重复 confirm 幂等 → 非法态 409 →
stats → demo/duplicate 409 → reset → 未认证 401。
平台通道为 MockTransport，不连接真实平台；冒烟通过不等于真实平台现场验收。
"""

from __future__ import annotations

import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from src.runtime.app import create_app  # noqa: E402
from src.runtime.demo import DemoRuntime  # noqa: E402
from src.runtime.demo_serve import build_demo_adapters  # noqa: E402
from src.runtime.hub import EventHub  # noqa: E402
from src.runtime.repo import RuntimeRepo  # noqa: E402

CHECKS = []


def check(name, condition):
    CHECKS.append((name, bool(condition)))
    if not condition:
        raise AssertionError(f"冒烟失败: {name}")


def wait_status(client, message_id, target, timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        detail = client.get(f"/api/v1/messages/{message_id}").json()
        if detail.get("status") == target:
            return detail
        time.sleep(0.05)
    raise AssertionError(f"消息 {message_id} 在 {timeout}s 内未到达 {target}")


def main() -> int:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        db = str(Path(tmp) / "demo.sqlite3")
        repo = RuntimeRepo(db)
        try:
            hub = EventHub()
            adapters, _transports = build_demo_adapters()
            demo = DemoRuntime(repo, hub, adapters, demo_db=db)
            app = create_app(repo, hub, demo.outbox, adapters, ingress=demo.ingress, demo=demo)
            with TestClient(app) as client:
                login = client.post("/api/v1/auth/login", json={"username": "admin", "password": "admin123"})
                check("登录 200", login.status_code == 200)

                mode = client.get("/api/v1/demo/mode")
                check("demo/mode 标识", mode.status_code == 200 and mode.json()["demo"] is True)

                injected = client.post("/api/v1/demo/inject", json={"platform": "dingtalk", "text": "接口层冒烟"})
                check("inject 200 且入库", injected.status_code == 200 and injected.json()["result"] == "accepted")
                message_id = injected.json()["message_id"]

                detail = client.get(f"/api/v1/messages/{message_id}").json()
                processed = client.post(f"/api/v1/messages/{message_id}/process", json={"version": detail["version"]})
                check("process 200", processed.status_code == 200 and processed.json()["status"] == "processed")

                reply = client.post(f"/api/v1/messages/{message_id}/reply", json={
                    "text": "冒烟回复", "client_request_id": "cl01-smoke-0001", "message_type": "text",
                })
                check("reply 202 受理", reply.status_code == 202)
                wait_status(client, message_id, "replied")
                check("后台发送到达 replied", True)

                confirmed = client.post(f"/api/v1/messages/{message_id}/confirm", json={
                    "receipt": {"ok": True, "platform_message_id": "om-smoke-cl01"},
                })
                check("confirm 200（省略 client_request_id 走 outbox 默认）",
                      confirmed.status_code == 200 and confirmed.json()["result"] == "confirmed")
                again = client.post(f"/api/v1/messages/{message_id}/confirm", json={
                    "receipt": {"ok": True, "platform_message_id": "om-smoke-cl01"},
                })
                check("重复 confirm 幂等 duplicate", again.status_code == 200 and again.json()["result"] == "duplicate")

                other = client.post("/api/v1/demo/inject", json={"platform": "feishu", "text": "待处理"}).json()
                illegal = client.post(f"/api/v1/messages/{other['message_id']}/confirm", json={"receipt": {"ok": True}})
                check("非法态 confirm 409", illegal.status_code == 409)

                stats = client.get("/api/v1/stats")
                body = stats.json()
                check("stats 维度与建议", stats.status_code == 200 and body["by_platform"] and body["by_status"]
                      and any(item["message_id"] == other["message_id"] for item in body["suggestions"]))

                dup = client.post("/api/v1/demo/duplicate", json={"platform": "dingtalk"})
                check("demo/duplicate 409", dup.status_code == 409 and dup.json()["result"] == "duplicate")

                reset = client.post("/api/v1/demo/reset")
                listing = client.get("/api/v1/messages").json()
                check("reset 只清演示库", reset.status_code == 200 and listing["items"] == [])

            with TestClient(app) as anonymous:
                check("未认证 stats 401", anonymous.get("/api/v1/stats").status_code == 401)
        finally:
            repo.store.close()
    print(f"CL01_API_SMOKE_OK {sum(1 for _, ok in CHECKS if ok)}/{len(CHECKS)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())