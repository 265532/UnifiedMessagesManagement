"""CL-01 闭环打磨与数据反馈面板离线单测（先写会失败的测试，再实现）。

覆盖：
- 演示注入走真实管线（Ingress.handle → normalize/去重/入库/广播）；
- duplicate 重投同一 platform_event_id 命中真实去重分支；
- reset 只清演示库，真实库字节不变；
- confirm 回执接线（replied→confirmed / 非法态拒绝 / 重复回执幂等）；
- stats 聚合维度与 suggestions 逐条带 message_id 可追踪；
- 新模块顶层纯标准库（CI 无 FastAPI 解释器可跑）；
- app.py / 前端 / demo_serve 的接线与隔离标记静态核对。

边界：平台通道为 MockTransport，不连接真实平台；离线通过不等于真实平台现场验收。
"""

import ast
import hashlib
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.core.state_machine import TransitionError  # noqa: E402
from src.runtime.demo import DemoRuntime  # noqa: E402
from src.runtime.demo_serve import build_demo_adapters  # noqa: E402
from src.runtime.repo import RuntimeRepo  # noqa: E402
from src.runtime.stats import build_stats  # noqa: E402

LOOP_STATUSES = ("received", "stored", "displayed", "processed", "replying", "replied", "confirmed")
NEW_ROUTES = ("/api/v1/messages/{messageId}/confirm", "/api/v1/stats")


class RecordingHub:
    """记录运行时代码实际 broadcast 的事件，不连接浏览器。"""

    def __init__(self):
        self.events = []
        self._lock = threading.Lock()

    def broadcast(self, event):
        with self._lock:
            self.events.append(json.loads(json.dumps(event, ensure_ascii=False)))

    def client_count(self):
        return 0

    def bind_loop(self, loop):
        return None


def make_demo(db=":memory:"):
    repo = RuntimeRepo(db)
    hub = RecordingHub()
    adapters, transports = build_demo_adapters()
    demo = DemoRuntime(repo, hub, adapters, demo_db=db)
    return demo, hub, transports


def run_loop(demo, platform="dingtalk"):
    """inject → 处理 → 回复 → 发送（Mock）→ 回执确认，返回 message_id 与 request_id。"""
    injected = demo.inject(platform, "请确认今天的演示排期")
    message_id = injected["message_id"]
    message = demo.repo.get_message(message_id)
    demo.repo.process(message_id, message["version"], "CL-01 单测处理")
    request_id = f"cl01-{platform}-{message_id:04d}"
    demo.repo.accept_reply(message_id, "演示回复：已确认", request_id)
    outcome = demo.outbox.send(message_id)
    assert outcome["ok"], outcome
    receipt = {"ok": True, "client_request_id": request_id, "platform_message_id": "om_cl01_receipt"}
    confirmed = demo.repo.feedback.confirm_ack(message_id, receipt)
    assert confirmed["result"] == "confirmed"
    return message_id, request_id


class DemoPipelineTests(unittest.TestCase):
    def setUp(self):
        self.demo, self.hub, self.transports = make_demo()
        self.addCleanup(self.demo.repo.store.close)

    def test_inject_uses_real_ingress_pipeline(self):
        result = self.demo.inject("dingtalk", "演示：新消息")
        self.assertEqual(result["result"], "accepted")
        message = self.demo.repo.get_message(result["message_id"])
        self.assertEqual(message["status"], "stored")
        self.assertIn("演示", message["content"]["text"])
        rows = self.demo.repo.store.history(result["message_id"])
        self.assertEqual([row["to_status"] for row in rows], ["received", "stored"])
        self.assertIn("message.created", [event["type"] for event in self.hub.events])

    def test_duplicate_replays_same_platform_event_id(self):
        self.demo.inject("feishu", "演示：将被重投")
        count_before = self.demo.repo.store.count_messages()
        mark = len(self.hub.events)
        replay = self.demo.duplicate("feishu")
        self.assertEqual(replay["result"], "duplicate")
        self.assertEqual(self.demo.repo.store.count_messages(), count_before)
        self.assertEqual(len(self.hub.events), mark, "重复事件不得再次广播")

    def test_reset_clears_demo_db_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            real_db = Path(tmp) / "real.sqlite3"
            real_repo = RuntimeRepo(str(real_db))
            real_repo.store.close()
            before = hashlib.sha256(real_db.read_bytes()).hexdigest()
            self.demo.inject("dingtalk", "演示：待清空")
            self.assertGreater(self.demo.repo.store.count_messages(), 0)
            result = self.demo.reset()
            self.assertTrue(result["ok"])
            self.assertEqual(self.demo.repo.store.count_messages(), 0)
            after = hashlib.sha256(real_db.read_bytes()).hexdigest()
            self.assertEqual(before, after, "reset 不得触碰真实库")

    def test_full_loop_reaches_confirmed_via_confirm_ack(self):
        message_id, _ = run_loop(self.demo)
        rows = self.demo.repo.store.history(message_id)
        self.assertEqual([row["to_status"] for row in rows], list(LOOP_STATUSES))
        self.assertEqual(self.demo.repo.get_message(message_id)["status"], "confirmed")
        self.assertTrue(self.transports["dingtalk"].requests, "回复应经 MockTransport 发出")

    def test_confirm_illegal_state_rejected(self):
        injected = self.demo.inject("dingtalk", "演示：尚未回复")
        with self.assertRaises(TransitionError):
            self.demo.repo.feedback.confirm_ack(
                injected["message_id"], {"ok": True, "client_request_id": "cl01-illegal-0001"}
            )

    def test_confirm_duplicate_receipt_is_idempotent(self):
        message_id, request_id = run_loop(self.demo)
        again = self.demo.repo.feedback.confirm_ack(
            message_id, {"ok": True, "client_request_id": request_id}
        )
        self.assertEqual(again["result"], "duplicate")
        self.assertEqual(self.demo.repo.get_message(message_id)["status"], "confirmed")


class StatsTests(unittest.TestCase):
    def setUp(self):
        self.demo, self.hub, _ = make_demo()
        self.addCleanup(self.demo.repo.store.close)

    def test_stats_dimensions_and_traceable_suggestions(self):
        run_loop(self.demo, "dingtalk")
        pending = self.demo.inject("feishu", "演示：待处理消息")
        stats = build_stats(self.demo.repo)
        self.assertEqual(stats["total"], 2)
        self.assertEqual(stats["by_platform"], {"dingtalk": 1, "feishu": 1})
        self.assertEqual(stats["by_status"].get("confirmed"), 1)
        self.assertEqual(stats["by_status"].get("stored"), 1)
        self.assertEqual(stats["completion_rate"], 0.5)
        self.assertEqual(stats["pending_todos"], 1)
        self.assertTrue(stats["suggestions"])
        for item in stats["suggestions"]:
            self.assertIsNotNone(item["message_id"])
            self.assertTrue(item["reason"])
        self.assertIn(pending["message_id"], [item["message_id"] for item in stats["suggestions"]])


class WiringTests(unittest.TestCase):
    """接口层与前端无法在验证解释器中运行，这里做源码级静态核对。"""

    def read(self, relative):
        return (ROOT / relative).read_text(encoding="utf-8")

    def test_new_modules_top_level_pure_stdlib(self):
        for relative in ("src/runtime/demo.py", "src/runtime/demo_serve.py", "src/runtime/stats.py"):
            tree = ast.parse(self.read(relative))
            names = set()
            for node in tree.body:
                if isinstance(node, ast.Import):
                    names.update(alias.name.split(".")[0] for alias in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    names.add(node.module.split(".")[0])
            self.assertFalse(names & {"fastapi", "uvicorn", "starlette"}, f"{relative} 顶层导入了 web 框架")

    def test_app_wires_confirm_stats_and_demo_routes(self):
        text = self.read("src/runtime/app.py")
        self.assertIn("confirm_ack", text)
        self.assertIn("/api/v1/messages/{message_id}/confirm", text)
        self.assertIn("/api/v1/stats", text)
        self.assertIn("build_stats", text)
        self.assertIn("register_demo_routes", text)
        tree = ast.parse(text)
        functions = {
            node.name: node for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        confirm = functions.get("confirm_message")
        self.assertIsNotNone(confirm, "app.py 缺少 confirm 端点")
        attrs = {node.attr for node in ast.walk(confirm) if isinstance(node, ast.Attribute)}
        self.assertIn("confirm_ack", attrs)
        self.assertIn("broadcast", attrs)

    def test_frontend_wiring(self):
        controls = self.read("web/src/components/DemoControls.vue")
        for token in ("inject", "duplicate", "reset"):
            self.assertIn(token, controls)
        panel = self.read("web/src/components/StatsPanel.vue")
        for token in ("stats", "suggestions"):
            self.assertIn(token, panel)
        reply = self.read("web/src/components/ConversationReply.vue")
        self.assertIn("confirm", reply)
        client = self.read("web/src/api/client.js")
        paths = set(json.loads(self.read("contracts/openapi.json"))["paths"])
        for route in NEW_ROUTES:
            self.assertIn(route, client)
            self.assertIn(route, paths)

    def test_demo_serve_isolation_markers(self):
        entry = self.read("src/runtime/demo_serve.py")
        for token in ("demo.sqlite3", "MockTransport", "不启动平台长连接", "RuntimeRepo", "Ingress", "OutboxSender"):
            self.assertIn(token, entry)
        serve = self.read("src/runtime/serve.py")
        self.assertNotIn("demo_serve", serve)
        self.assertNotIn("register_demo_routes", serve)
        self.assertNotIn("demo=", serve)


if __name__ == "__main__":
    unittest.main()