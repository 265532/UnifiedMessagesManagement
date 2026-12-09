"""真实 FastAPI 装配的认证冒烟（补充核对，不属于 Harness 验证命令）。

为什么单独存在：Harness 验证解释器与 CI 未安装 FastAPI，``tests/test_qa_auth_boundaries.py``
因此只测纯 ASGI 的认证组件。本脚本在装有项目依赖的解释器上启动 ``create_app`` 的真实
请求链路，确认 ``SessionAuthMiddleware``、登录 Cookie、WebSocket 4401 与 Webhook 验签在
框架装配后仍然生效。

运行：``<装有 fastapi / httpx 的解释器> scripts/api_auth_smoke.py``
全部为内存存储与 Mock transport，不连接真实平台、不读取凭证。
"""

from __future__ import annotations

import json
import platform
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from connectors.feishu_adapter import FeishuAdapter  # noqa: E402
from src.runtime.app import SESSION_COOKIE, create_app  # noqa: E402
from src.runtime.hub import EventHub  # noqa: E402
from src.runtime.outbox import OutboxSender  # noqa: E402
from src.runtime.repo import RuntimeRepo  # noqa: E402

USERNAME = "smoke-admin"
PASSWORD = "smoke-only-password"


def build():
    repo = RuntimeRepo(":memory:")
    hub = EventHub()
    adapters = {
        "feishu": FeishuAdapter(
            credentials={"callback_token": "smoke-callback-token", "webhook_sign_key": ""},
            transport=lambda payload: {"code": 0, "msg": "success"},
        ),
    }
    import os

    os.environ["UM_ADMIN_USERNAME"] = USERNAME
    os.environ["UM_ADMIN_PASSWORD"] = PASSWORD
    os.environ.pop("UM_ADMIN_PASSWORD_SHA256", None)
    app = create_app(repo, hub, OutboxSender(repo, adapters, hub), adapters)
    return TestClient(app)


def main() -> int:
    client = build()
    steps = []

    def step(name, ok, **facts):
        steps.append({"step": name, "ok": bool(ok), **facts})
        print(f"[{'PASS' if ok else 'FAIL'}] {name} " + " ".join(f"{k}={v!r}" for k, v in facts.items()))
        return ok

    ok = True
    wrong = client.post("/api/v1/auth/login", json={"username": USERNAME, "password": "wrong-password"})
    ok &= step("错误口令登录被拒绝", wrong.status_code == 401 and wrong.json()["code"] == "unauthorized",
               status=wrong.status_code)
    login = client.post("/api/v1/auth/login", json={"username": USERNAME, "password": PASSWORD})
    ok &= step("正确口令登录成功并签发 HttpOnly Cookie",
               login.status_code == 200 and SESSION_COOKIE in client.cookies
               and "httponly" in login.headers.get("set-cookie", "").lower(), status=login.status_code)
    anonymous = TestClient(client.app)
    blocked = anonymous.get("/api/v1/messages")
    ok &= step("无会话访问受保护路由返回 401",
               blocked.status_code == 401 and blocked.json()["code"] == "unauthorized", status=blocked.status_code)
    listed = client.get("/api/v1/messages")
    ok &= step("带会话访问受保护路由返回 200", listed.status_code == 200, status=listed.status_code)
    health = anonymous.get("/api/v1/health")
    ok &= step("健康检查保持公开", health.status_code == 200, status=health.status_code)
    webhook = anonymous.post("/webhooks/feishu", json={},
                             headers={"x-lark-request-token": "wrong-callback-token"})
    ok &= step("Webhook 验签失败返回 401 signature_invalid",
               webhook.status_code == 401 and webhook.json()["code"] == "signature_invalid",
               status=webhook.status_code)
    close_code = None
    try:
        with anonymous.websocket_connect("/ws/v1"):
            pass
    except Exception as exc:  # noqa: BLE001 - Starlette 以 WebSocketDisconnect 暴露关闭码
        close_code = getattr(exc, "code", None)
    ok &= step("无会话 WebSocket 以 4401 关闭", close_code == 4401, code=close_code)
    logout = client.post("/api/v1/auth/logout")
    reused = client.get("/api/v1/messages")
    ok &= step("登出后会话不可复用", logout.status_code == 200 and reused.status_code == 401,
               status=reused.status_code)

    import fastapi
    import httpx
    import starlette

    summary = {
        "task": "QA-02",
        "kind": "real-framework-auth-smoke",
        "command": "<project interpreter> scripts/api_auth_smoke.py",
        "exit_code": 0 if ok else 1,
        "steps_total": len(steps),
        "steps_failed": [step for step in steps if not step["ok"]],
        "steps": steps,
        "environment": {
            "python": sys.version.split()[0], "executable": sys.executable,
            "platform": platform.platform(), "fastapi": fastapi.__version__,
            "starlette": starlette.__version__, "httpx": httpx.__version__,
            "storage": "sqlite3 :memory:", "network": "none (Mock transport)",
        },
        "boundary": "真实框架装配的离线冒烟；不连接真实平台，不代表线上认证已被外部渗透验证",
    }
    target = ROOT / ".harness/evidence/QA-02/api-auth-smoke.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"冒烟结果: {'PASS' if ok else 'FAIL'} ({len(steps) - len(summary['steps_failed'])}/{len(steps)})，证据 {target}")
    return summary["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
