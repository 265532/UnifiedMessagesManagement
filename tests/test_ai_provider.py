"""PROD-06 AI 供应商管理模块离线单测（Mock 供应商 + 假 opener，不发起真实请求）。

覆盖：注册表与密钥存在性、运行时切换同进程生效、按场景默认、摘要可回溯 message_id、
三类故障（供应商异常/超时/缺密钥）与预算超限降级且主闭环不阻断、指标由 ai_calls 实算、
真实供应商通道的成功/HTTP 错误/超时三分支、四条增量路由的认证保护与 HTTP 流程。

口径：离线单测 + Mock 供应商，不是真实供应商实测；未申请真实供应商账号、未做真实发送。
路由流程用例在缺少 Web 框架测试客户端的解释器中跳过（沿用 QA-02 不硬依赖框架的约定）。
"""

import io
import json
import os
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.core import schema  # noqa: E402
from src.runtime.ai import MODELS, PROVIDERS, AiService, rule_based  # noqa: E402
from src.runtime.ai.registry import Registry  # noqa: E402
from src.runtime.ai.transport import make_client, mock_complete  # noqa: E402
from src.runtime.auth import is_protected_path  # noqa: E402
from src.runtime.repo import RuntimeRepo  # noqa: E402

try:
    from fastapi.testclient import TestClient
except ImportError:
    TestClient = None

HAS_WEB_FRAMEWORK = TestClient is not None
ROOT = Path(__file__).resolve().parents[1]


def build_repo():
    repo = RuntimeRepo(":memory:")
    result = repo.store.insert_inbound(schema.sample_inbound("dingtalk", "evt-ai-1"))
    return repo, result["message_id"]


class RegistryTests(unittest.TestCase):
    def test_registry_lists_providers_and_models(self):
        registry = Registry(env={})
        options = registry.provider_options()
        self.assertEqual(len(options), len(PROVIDERS))
        listed = {model["id"] for option in options for model in option["models"]}
        self.assertEqual(listed, set(MODELS))

    def test_key_present_reports_existence_only(self):
        registry = Registry(env={"DEEPSEEK_API_KEY": "placeholder-key"})
        self.assertTrue(registry.key_present("mock"))
        self.assertTrue(registry.key_present("deepseek"))
        self.assertFalse(registry.key_present("doubao"))
        self.assertNotIn("placeholder-key", json.dumps(registry.provider_options()))

    def test_set_active_takes_effect_in_same_process(self):
        registry = Registry(env={})
        before = registry.resolve("summary")
        after = registry.set_active("mock/pro")
        self.assertNotEqual(before, after)
        self.assertEqual(registry.resolve("summary"), "mock/pro")
        self.assertIs(registry.state()["restarted"], False)

    def test_scene_default_is_per_scene(self):
        registry = Registry(env={})
        registry.set_active("mock/pro", scene="summary")
        self.assertEqual(registry.state()["scene_defaults"], {"summary": "mock/pro"})
        self.assertEqual(registry.resolve("summary"), "mock/pro")

    def test_unknown_model_and_scene_rejected(self):
        registry = Registry(env={})
        with self.assertRaises(KeyError):
            registry.set_active("not/registered")
        with self.assertRaises(KeyError):
            registry.set_active("mock/fast", scene="unknown-scene")

    def test_budget_limit_guards_calls(self):
        registry = Registry(env={}, budget_limit=2)
        self.assertFalse(registry.budget_exceeded())
        registry.consume()
        registry.consume()
        self.assertTrue(registry.budget_exceeded())
        self.assertEqual(registry.state()["budget"], {"limit": 2, "used": 2, "exceeded": True})


class SummaryTests(unittest.TestCase):
    def setUp(self):
        self.repo, self.message_id = build_repo()
        self.addCleanup(self.repo.store.close)

    def service(self, client=None, registry=None):
        return AiService(self.repo, registry or Registry(env={}), client=client)

    def test_summary_traceable_to_message_id(self):
        result = self.service().summarize(self.message_id)
        self.assertEqual(result["message_id"], self.message_id)
        self.assertEqual(result["source"], "ai")
        self.assertFalse(result["degraded"])
        self.assertTrue(result["summary"].startswith("【摘要】"))

    def test_provider_error_degrades_without_blocking(self):
        before = self.repo.get_message(self.message_id)

        def boom(model_id, message):
            raise RuntimeError("provider_http_500")

        result = self.service(client=boom).summarize(self.message_id)
        self.assertTrue(result["degraded"])
        self.assertEqual(result["error_kind"], "provider_error")
        self.assertEqual(result["source"], "rule")
        self.assertEqual(result["summary"], rule_based(before))
        after = self.repo.get_message(self.message_id)
        self.assertEqual((after["status"], after["version"]), (before["status"], before["version"]))

    def test_timeout_degrades(self):
        def slow(model_id, message):
            raise TimeoutError("provider_timeout")

        result = self.service(client=slow).summarize(self.message_id)
        self.assertTrue(result["degraded"])
        self.assertEqual(result["error_kind"], "timeout")

    def test_missing_key_degrades(self):
        registry = Registry(env={})
        registry.set_active("deepseek/deepseek-chat")
        result = self.service(registry=registry).summarize(self.message_id)
        self.assertTrue(result["degraded"])
        self.assertEqual(result["error_kind"], "missing_key")
        self.assertEqual(result["provider"], "deepseek")

    def test_budget_exceeded_degrades(self):
        registry = Registry(env={}, budget_limit=1)
        service = self.service(registry=registry)
        first = service.summarize(self.message_id)
        second = service.summarize(self.message_id)
        self.assertFalse(first["degraded"])
        self.assertTrue(second["degraded"])
        self.assertEqual(second["error_kind"], "budget_exceeded")

    def test_metrics_recomputed_from_ai_calls(self):
        def boom(model_id, message):
            raise RuntimeError("provider_http_503")

        service = self.service()
        service.summarize(self.message_id)
        service.summarize(self.message_id)
        AiService(self.repo, Registry(env={}), client=boom).summarize(self.message_id)
        metrics = service.metrics()
        self.assertEqual(metrics["calls"], 3)
        self.assertEqual(metrics["degraded_calls"], 1)
        self.assertAlmostEqual(metrics["degrade_rate"], 1 / 3)
        self.assertAlmostEqual(metrics["success_rate"], 2 / 3)
        self.assertGreaterEqual(metrics["avg_latency_ms"], 0)

    def test_metrics_empty_table_is_zero_not_crash(self):
        metrics = self.service().metrics()
        self.assertEqual(metrics["calls"], 0)
        self.assertEqual(metrics["degrade_rate"], 0.0)

    def test_unknown_message_raises_keyerror(self):
        with self.assertRaises(KeyError):
            self.service().summarize(999999)


class TransportTests(unittest.TestCase):
    class FakeResponse:
        def __init__(self, payload):
            self.payload = payload

        def read(self):
            return json.dumps(self.payload).encode("utf-8")

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def message(self):
        return {"content": {"text": "生产库连接数告警，请值班同学确认"}}

    def test_mock_client_is_offline_and_deterministic(self):
        self.assertEqual(
            mock_complete("mock/fast", self.message()),
            "【摘要】生产库连接数告警，请值班同学确认",
        )
        self.assertTrue(mock_complete("mock/pro", self.message()).startswith("【摘要】"))

    def test_http_success_uses_env_key_and_bearer_header(self):
        seen = {}

        def opener(request, timeout=None):
            seen["url"] = request.full_url
            seen["auth"] = request.get_header("Authorization")
            seen["body"] = json.loads(request.data.decode("utf-8"))
            return TransportTests.FakeResponse({"choices": [{"message": {"content": "要点"}}]})

        registry = Registry(env={"DEEPSEEK_API_KEY": "placeholder-key"})
        client = make_client(registry, opener=opener)
        self.assertEqual(client("deepseek/deepseek-chat", self.message()), "要点")
        self.assertEqual(seen["auth"], "Bearer placeholder-key")
        self.assertEqual(seen["body"]["model"], "deepseek-chat")

    def test_missing_key_raises_before_any_request(self):
        def opener(request, timeout=None):
            raise AssertionError("缺密钥时不得发起请求")

        client = make_client(Registry(env={}), opener=opener)
        with self.assertRaises(KeyError):
            client("doubao/doubao-pro", self.message())

    def test_http_error_maps_to_runtime_error(self):
        def opener(request, timeout=None):
            raise urllib.error.HTTPError(request.full_url, 500, "boom", {}, io.BytesIO(b""))

        registry = Registry(env={"DOUBAO_API_KEY": "placeholder-key"})
        with self.assertRaises(RuntimeError):
            make_client(registry, opener=opener)("doubao/doubao-pro", self.message())

    def test_timeout_maps_to_timeout_error(self):
        def opener(request, timeout=None):
            raise urllib.error.URLError(TimeoutError("timed out"))

        registry = Registry(env={"DEEPSEEK_API_KEY": "placeholder-key"})
        with self.assertRaises(TimeoutError):
            make_client(registry, opener=opener)("deepseek/deepseek-chat", self.message())


class RouteWiringTests(unittest.TestCase):
    NEW_PATHS = (
        "/api/v1/ai/providers",
        "/api/v1/ai/active",
        "/api/v1/messages/{message_id}/summary",
        "/api/v1/ai/metrics",
    )

    def test_new_routes_are_session_protected(self):
        for path in self.NEW_PATHS:
            self.assertTrue(is_protected_path(path), path)

    def test_app_source_wires_four_contract_routes(self):
        source = (ROOT / "src" / "runtime" / "app.py").read_text(encoding="utf-8")
        for path in self.NEW_PATHS:
            self.assertIn(path, source)
        contract = json.loads((ROOT / "contracts" / "openapi.json").read_text(encoding="utf-8"))
        for path in ("/api/v1/ai/providers", "/api/v1/ai/active", "/api/v1/ai/metrics"):
            self.assertIn(path, contract["paths"])
        self.assertIn("/api/v1/messages/{messageId}/summary", contract["paths"])


@unittest.skipUnless(HAS_WEB_FRAMEWORK, "解释器缺少 Web 框架测试客户端，跳过 HTTP 流程用例")
class RouteFlowTests(unittest.TestCase):
    def setUp(self):
        from src.runtime.app import create_app
        from src.runtime.hub import EventHub

        self.repo, self.message_id = build_repo()
        self.addCleanup(self.repo.store.close)
        self.env = patch.dict(os.environ, {"UM_ADMIN_USERNAME": "ai-admin", "UM_ADMIN_PASSWORD": "placeholder-password"})
        self.env.start()
        self.addCleanup(self.env.stop)
        app = create_app(self.repo, EventHub(), outbox=None, adapters={})
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        login = self.client.post("/api/v1/auth/login", json={"username": "ai-admin", "password": "placeholder-password"})
        self.assertEqual(login.status_code, 200)

    def test_providers_switch_summary_metrics_flow(self):
        listed = self.client.get("/api/v1/ai/providers")
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(listed.json()["active"], "mock/fast")

        switched = self.client.put("/api/v1/ai/active", json={"provider": "mock", "model": "mock/pro"})
        self.assertEqual(switched.status_code, 200)
        self.assertEqual(switched.json()["active"], "mock/pro")
        self.assertIs(switched.json()["restarted"], False)

        summary = self.client.post(f"/api/v1/messages/{self.message_id}/summary")
        self.assertEqual(summary.status_code, 200)
        body = summary.json()
        self.assertEqual(body["message_id"], self.message_id)
        self.assertEqual(body["model"], "mock/pro")

        metrics = self.client.get("/api/v1/ai/metrics").json()
        self.assertEqual(metrics["calls"], 1)
        self.assertEqual(metrics["degraded_calls"], 0)

    def test_switch_rejects_unregistered_and_mismatched(self):
        self.assertEqual(
            self.client.put("/api/v1/ai/active", json={"provider": "mock", "model": "nope"}).status_code, 422)
        self.assertEqual(
            self.client.put("/api/v1/ai/active", json={"provider": "mock", "model": "deepseek/deepseek-chat"}).status_code,
            422)

    def test_summary_unknown_message_404(self):
        self.assertEqual(self.client.post("/api/v1/messages/999999/summary").status_code, 404)

    def test_ai_routes_require_session(self):
        from fastapi.testclient import TestClient

        from src.runtime.app import create_app
        from src.runtime.hub import EventHub

        anonymous = TestClient(create_app(self.repo, EventHub(), outbox=None, adapters={}))
        self.addCleanup(anonymous.close)
        self.assertEqual(anonymous.get("/api/v1/ai/providers").status_code, 401)
        self.assertEqual(anonymous.get("/api/v1/ai/metrics").status_code, 401)
        self.assertEqual(
            anonymous.put("/api/v1/ai/active", json={"provider": "mock", "model": "mock/pro"}).status_code, 401)
        self.assertEqual(anonymous.post(f"/api/v1/messages/{self.message_id}/summary").status_code, 401)


if __name__ == "__main__":
    unittest.main()