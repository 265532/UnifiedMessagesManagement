"""PROD-22 可交互可靠性沙盘离线单测。

覆盖：5 个场景的预期对照与实算字段（状态流转 / 重试次数 / 退避 / Token 刷新 / 降级标志）、
合成事件 + 沙盘 MockTransport（零网络、不触碰演示适配器的 MockTransport）、对应单测名可解析、
仅演示入口挂载（真实入口无 demo/scenarios 路由）、契约无增量（38 路径 / 66 schema 不变）、
前端仅演示模式显示「可靠性演练」视图。

口径：离线单测 + Mock transport；不是真实平台故障实测。
"""

import json
import os
import socket
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.runtime.auth import is_protected_path  # noqa: E402
from src.runtime.repo import RuntimeRepo  # noqa: E402
from src.runtime.sandbox import (  # noqa: E402
    EXPECTED_BACKOFF_MS,
    MAX_ATTEMPTS,
    SCENARIO_IDS,
    SCENARIO_META,
    TEST_REFS,
    SandboxRunner,
    list_scenarios,
)

try:
    from fastapi.testclient import TestClient
except ImportError:  # pragma: no cover
    TestClient = None

HAS_WEB_FRAMEWORK = TestClient is not None
ROOT = Path(__file__).resolve().parents[1]


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def build_runtime():
    """内存演示装配：真实 DemoRuntime + 演示 MockTransport（transports 可检查未被调用）。"""
    from src.runtime.demo import DemoRuntime
    from src.runtime.demo_serve import build_demo_adapters
    from src.runtime.hub import EventHub

    repo = RuntimeRepo(":memory:")
    hub = EventHub()
    adapters, transports = build_demo_adapters()
    demo = DemoRuntime(repo, hub, adapters, demo_db=":memory:")
    return repo, hub, demo, transports


class ScenarioCatalogTests(unittest.TestCase):
    def test_five_scenarios_cover_required_faults(self):
        payload = list_scenarios()
        self.assertTrue(payload["demo"])
        self.assertTrue(payload["synthetic"])
        scenarios = payload["scenarios"]
        self.assertEqual([item["id"] for item in scenarios], list(SCENARIO_IDS))
        self.assertEqual(list(SCENARIO_IDS),
                         ["duplicate", "rate_limit_429", "token_expired", "send_timeout", "crash_recovery"])
        faults = " ".join(item["fault"] for item in scenarios)
        for token in ("重复", "429", "Token", "超时", "崩溃"):
            self.assertIn(token, faults)
        for item in scenarios:
            for field in ("id", "title", "fault", "description", "expected", "test_refs"):
                self.assertTrue(item[field], f"场景 {item['id']} 缺字段 {field}")
            self.assertTrue(item["test_refs"])
        self.assertIn("不向真实平台发请求", payload["note"])

    def test_test_refs_point_to_real_existing_test_cases(self):
        for scenario_id, refs in TEST_REFS.items():
            for ref in refs:
                path = ROOT / ref["path"]
                self.assertTrue(path.is_file(), f"{scenario_id}: 单测文件不存在 {ref['path']}")
                text = read(path)
                class_name, method = ref["case"].split(".", 1)
                self.assertIn(f"class {class_name}(", text, f"{ref['path']} 缺类 {class_name}")
                self.assertIn(f"def {method}(", text, f"{ref['path']} 缺方法 {method}")

    def test_each_scenario_meta_has_expected_and_refs(self):
        for meta in SCENARIO_META:
            self.assertIn(meta["id"], TEST_REFS)
            self.assertEqual(meta["test_refs"], TEST_REFS[meta["id"]])
            self.assertGreater(len(meta["expected"]), 10)


class SandboxRunnerTests(unittest.TestCase):
    def setUp(self):
        self.repo, self.hub, self.demo, self.transports = build_runtime()
        self.addCleanup(self.repo.store.close)
        self.runner = SandboxRunner(self.repo, self.hub, self.demo.ingress)

    def run_scenario(self, scenario_id):
        return self.runner.run(scenario_id)

    def test_duplicate_scenario(self):
        result = self.run_scenario("duplicate")
        self.assertEqual(result["scenario"], "duplicate")
        self.assertEqual(result["verdict"], "pass")
        self.assertEqual(result["final_status"], "stored")
        self.assertTrue(result["degraded"] is False)
        self.assertEqual(result["attempts"], 0)
        self.assertEqual(result["retry_count"], 0)
        self.assertEqual(result["state_flow"], ["received", "stored"])
        self.assertTrue(result["checks"][1]["ok"], "重投必须命中 duplicate")
        self.assertIn("duplicate", result["actual"])
        self.assertEqual(self.repo.store.count_messages(), 1)

    def test_rate_limit_429_scenario(self):
        result = self.run_scenario("rate_limit_429")
        self.assertEqual(result["verdict"], "pass")
        self.assertEqual(result["attempts"], MAX_ATTEMPTS)
        self.assertEqual(result["retry_count"], 4)
        self.assertEqual(result["backoff_ms"], EXPECTED_BACKOFF_MS)
        self.assertEqual(result["backoff_ms"], [500, 1000, 2000, 4000])
        self.assertTrue(result["degraded"])
        self.assertIn("429", result["degrade_reason"])
        self.assertEqual(result["final_status"], "send_failed")
        self.assertEqual(result["state_flow"][-1], "send_failed")
        self.assertEqual(result["token_refreshes"], 0)

    def test_token_expired_scenario(self):
        result = self.run_scenario("token_expired")
        self.assertEqual(result["verdict"], "pass")
        self.assertEqual(result["attempts"], 2)
        self.assertEqual(result["retry_count"], 1)
        self.assertEqual(result["token_refreshes"], 1)
        self.assertFalse(result["degraded"])
        self.assertEqual(result["final_status"], "replied")
        self.assertEqual(result["state_flow"][-1], "replied")

    def test_send_timeout_scenario(self):
        result = self.run_scenario("send_timeout")
        self.assertEqual(result["verdict"], "pass")
        self.assertEqual(result["attempts"], 1)
        self.assertEqual(result["retry_count"], 0)
        self.assertTrue(result["degraded"])
        self.assertEqual(result["final_status"], "send_failed")
        self.assertTrue(any("TimeoutError" in check["actual"] for check in result["checks"]))

    def test_crash_recovery_scenario(self):
        result = self.run_scenario("crash_recovery")
        self.assertEqual(result["verdict"], "pass")
        self.assertEqual(result["pre_recovery_status"], "replying")
        self.assertGreaterEqual(result["recovered_total"], 1)
        self.assertEqual(result["final_status"], "send_failed")
        self.assertTrue(result["degraded"])
        self.assertEqual(result["attempts"], 0)
        self.assertEqual(result["state_flow"][-1], "send_failed")

    def test_all_scenarios_return_expected_actual_checks_and_refs(self):
        for scenario_id in SCENARIO_IDS:
            result = self.run_scenario(scenario_id)
            for field in ("demo", "synthetic", "scenario", "title", "fault", "run_at", "message_id",
                          "expected", "actual", "verdict", "checks", "state_flow", "steps",
                          "attempts", "retry_count", "backoff_ms", "token_refreshes",
                          "degraded", "degrade_reason", "final_status", "test_refs", "transport"):
                self.assertIn(field, result, f"{scenario_id} 缺字段 {field}")
            self.assertTrue(result["demo"] and result["synthetic"])
            self.assertEqual(result["verdict"], "pass", f"{scenario_id} checks 未全过")
            self.assertTrue(all(check["ok"] for check in result["checks"]))
            self.assertTrue(result["checks"], f"{scenario_id} 缺 checks")
            for check in result["checks"]:
                self.assertTrue(check["name"] and "expected" in check and "actual" in check)
            self.assertGreaterEqual(len(result["state_flow"]), 2)
            self.assertGreaterEqual(len(result["steps"]), 2)
            self.assertTrue(result["test_refs"])
            self.assertIn("MockTransport", result["transport"])
            self.assertIn("零网络请求", result["transport"])
            self.assertGreater(result["message_id"], 0)

    def test_state_flow_is_derived_from_real_status_history(self):
        result = self.run_scenario("send_timeout")
        history = [row["to_status"] for row in self.repo.store.history(result["message_id"])]
        self.assertEqual(result["state_flow"], history)
        self.assertEqual(result["state_flow"], ["received", "stored", "displayed", "processed", "replying", "send_failed"])

    def test_unknown_scenario_raises_keyerror(self):
        with self.assertRaises(KeyError):
            self.runner.run("no-such-scenario")

    def test_scenarios_never_open_sockets(self):
        with patch.object(socket.socket, "connect", side_effect=AssertionError("sandbox must not open sockets")):
            for scenario_id in SCENARIO_IDS:
                self.assertEqual(self.run_scenario(scenario_id)["verdict"], "pass")

    def test_sandbox_does_not_use_demo_adapters_mock_transport(self):
        for scenario_id in SCENARIO_IDS:
            self.run_scenario(scenario_id)
        self.assertEqual([len(transport.requests) for transport in self.transports.values()], [0, 0],
                         "沙盘应使用自己的内存 MockTransport，不能调用演示适配器的 transport")

    def test_each_run_creates_one_synthetic_message_marked_demo(self):
        before = self.repo.store.count_messages()
        result = self.run_scenario("duplicate")
        self.assertEqual(self.repo.store.count_messages(), before + 1)
        message = self.repo.get_message(result["message_id"])
        self.assertIn("【演示】", message["content"]["text"])
        self.assertIn("沙盘", message["content"]["text"])

    def test_scenarios_leave_real_entry_and_contract_untouched(self):
        serve = read(ROOT / "src" / "runtime" / "serve.py")
        self.assertNotIn("sandbox", serve.lower())
        self.assertNotIn("scenarios", serve.lower())
        contract = json.loads(read(ROOT / "contracts" / "openapi.json"))
        self.assertEqual(len(contract["paths"]), 38)
        self.assertEqual(len(contract["components"]["schemas"]), 66)
        self.assertFalse(any("/demo/" in path for path in contract["paths"]))
        app_source = read(ROOT / "src" / "runtime" / "app.py")
        self.assertNotIn("/api/v1/demo/scenarios", app_source)
        client = read(ROOT / "web" / "src" / "api" / "client.js")
        self.assertNotIn("/demo/scenarios", client)

    def test_demo_module_registers_sandbox_routes_only_via_demo_registration(self):
        demo = read(ROOT / "src" / "runtime" / "demo.py")
        self.assertIn("/api/v1/demo/scenarios", demo)
        self.assertIn("/api/v1/demo/scenarios/{scenario_id}/run", demo)
        self.assertIn("SandboxRunner", demo)
        self.assertIn("list_scenarios", demo)


class SandboxFrontendTests(unittest.TestCase):
    def test_panel_component_mentions_required_sections(self):
        panel = read(ROOT / "web" / "src" / "components" / "SandboxPanel.vue")
        for token in ("可靠性演练", "预期行为", "实际结果", "状态流转", "重试", "退避", "Token 刷新",
                      "降级标志", "单测", "MockTransport", "零网络请求", "demo/scenarios", "runScenario",
                      "verdict", "degraded", "test_refs"):
            self.assertIn(token, panel)
        self.assertIn("合成事件", panel)

    def test_app_mounts_sandbox_only_in_demo_mode(self):
        app = read(ROOT / "web" / "src" / "App.vue")
        for token in ('import SandboxPanel from "./components/SandboxPanel.vue"',
                      'import { API_BASE } from "./config.js"',
                      "const demoMode = ref(false)", "async function probeDemoMode()",
                      "/demo/mode", "SANDBOX_VIEW", 'label: "可靠性演练"',
                      "demoMode.value ? [...BASE_VIEWS, SANDBOX_VIEW] : BASE_VIEWS",
                      "state.activeView === 'sandbox'", "<SandboxPanel", '@select="selectMessage"',
                      "probeDemoMode();"):
            self.assertIn(token, app)
        self.assertIn("demoMode && views.length > 8", app)
        self.assertIn("views.slice(6, 8)", app)

    def test_styles_define_sandbox_classes(self):
        styles = read(ROOT / "web" / "src" / "styles.css")
        for token in (".sandbox-page", ".sandbox-buttons", ".sandbox-result", ".sandbox-checks",
                      ".sandbox-steps", ".sandbox-metrics", ".sandbox-verdict", ".sandbox-flow"):
            self.assertIn(token, styles)

    def test_adr_0010_and_freeze_exist(self):
        adr = read(ROOT / "docs" / "design" / "adr" / "0010-reliability-sandbox.md")
        for token in ("PROD-22", "/api/v1/demo/scenarios", "无冻结契约增量", "继续"):
            self.assertIn(token, adr)
        features = json.loads(read(ROOT / ".harness" / "feature_list.json"))
        task = next(item for item in features["features"] if item["id"] == "PROD-22")
        self.assertTrue(task["verification"]["ready"])
        self.assertIn("tests.test_prod22_sandbox", " ".join(task["verification"]["commands"]))

    def test_sandbox_routes_are_session_protected(self):
        for path in ("/api/v1/demo/scenarios", "/api/v1/demo/scenarios/duplicate/run"):
            self.assertTrue(is_protected_path(path), path)


@unittest.skipUnless(HAS_WEB_FRAMEWORK, "解释器缺少 Web 框架测试客户端，跳过 HTTP 流程用例")
class SandboxHttpTests(unittest.TestCase):
    def setUp(self):
        from src.runtime.app import create_app
        from src.runtime.hub import EventHub

        self.repo, self.hub, self.demo, self.transports = build_runtime()
        self.addCleanup(self.repo.store.close)
        self.env = patch.dict(os.environ, {"UM_ADMIN_USERNAME": "sandbox-admin",
                                           "UM_ADMIN_PASSWORD": "placeholder-password"})
        self.env.start()
        self.addCleanup(self.env.stop)
        app = create_app(self.repo, self.hub, self.demo.outbox, self.demo.adapters,
                         ingress=self.demo.ingress, demo=self.demo)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        login = self.client.post("/api/v1/auth/login",
                                 json={"username": "sandbox-admin", "password": "placeholder-password"})
        self.assertEqual(login.status_code, 200)

    def test_scenarios_endpoint_lists_five(self):
        response = self.client.get("/api/v1/demo/scenarios")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["demo"])
        self.assertTrue(payload["synthetic"])
        self.assertEqual([item["id"] for item in payload["scenarios"]], list(SCENARIO_IDS))
        self.assertTrue(all(item["test_refs"] for item in payload["scenarios"]))

    def test_run_endpoint_for_all_scenarios(self):
        for scenario_id in SCENARIO_IDS:
            response = self.client.post(f"/api/v1/demo/scenarios/{scenario_id}/run", json={})
            self.assertEqual(response.status_code, 200, response.text)
            body = response.json()
            self.assertEqual(body["scenario"], scenario_id)
            self.assertEqual(body["verdict"], "pass")
            self.assertTrue(body["synthetic"])
            self.assertIn("state_flow", body)
            self.assertIn("degraded", body)
            self.assertIn("test_refs", body)

    def test_run_endpoint_unknown_scenario_404(self):
        self.assertEqual(self.client.post("/api/v1/demo/scenarios/nope/run", json={}).status_code, 404)

    def test_scenarios_require_session(self):
        from src.runtime.app import create_app

        anonymous = TestClient(create_app(self.repo, self.hub, self.demo.outbox, self.demo.adapters,
                                          ingress=self.demo.ingress, demo=self.demo))
        self.addCleanup(anonymous.close)
        self.assertEqual(anonymous.get("/api/v1/demo/scenarios").status_code, 401)
        self.assertEqual(anonymous.post("/api/v1/demo/scenarios/duplicate/run", json={}).status_code, 401)

    def test_real_entry_does_not_expose_sandbox_routes(self):
        from src.runtime.app import create_app

        real = TestClient(create_app(self.repo, self.hub, outbox=None, adapters={}))
        self.addCleanup(real.close)
        login = real.post("/api/v1/auth/login",
                          json={"username": "sandbox-admin", "password": "placeholder-password"})
        self.assertEqual(login.status_code, 200)
        self.assertEqual(real.get("/api/v1/demo/scenarios").status_code, 404)
        self.assertEqual(real.post("/api/v1/demo/scenarios/duplicate/run", json={}).status_code, 404)

    def test_reset_clears_sandbox_messages_and_ids_restart(self):
        self.assertEqual(self.client.post("/api/v1/demo/scenarios/duplicate/run", json={}).status_code, 200)
        self.assertEqual(self.repo.store.count_messages(), 1)
        reset = self.client.post("/api/v1/demo/reset", json={})
        self.assertEqual(reset.status_code, 200)
        self.assertEqual(self.repo.store.count_messages(), 0)
        again = self.client.post("/api/v1/demo/scenarios/duplicate/run", json={})
        self.assertEqual(again.status_code, 200)
        self.assertEqual(again.json()["message_id"], 1)

    def test_http_runs_never_touch_demo_adapter_transports(self):
        for scenario_id in SCENARIO_IDS:
            self.assertEqual(self.client.post(f"/api/v1/demo/scenarios/{scenario_id}/run", json={}).status_code, 200)
        self.assertEqual([len(t.requests) for t in self.transports.values()], [0, 0])

    def test_agent_can_run_sandbox(self):
        created = self.client.post("/api/v1/users", json={
            "username": "sandbox-agent", "password": "placeholder-password", "role": "agent", "display_name": "值班员",
        })
        self.assertEqual(created.status_code, 201)
        agent = TestClient(self.client.app)
        self.addCleanup(agent.close)
        self.assertEqual(agent.post("/api/v1/auth/login",
                                    json={"username": "sandbox-agent", "password": "placeholder-password"}).status_code, 200)
        self.assertEqual(agent.get("/api/v1/demo/scenarios").status_code, 200)
        self.assertEqual(agent.post("/api/v1/demo/scenarios/duplicate/run", json={}).status_code, 200)


if __name__ == "__main__":
    unittest.main()
