"""PROD-20 AI 值班参谋（处置建议卡）离线单测。

覆盖：规则分类/紧急度/建议动作/回复草稿/待办条目、每条 message_id 回链与 rule/ai 来源、
PROD-06 四类降级（预算超限/缺密钥/超时/供应商异常）、只读不改消息状态与 version、
采纳草稿/采纳待办只记采纳、采纳率由 advice_cards 表实算、三条 ADR-0008 增量路由的认证与
HTTP 流程、契约与前端接线（AdviceCard / ConversationReply / client.js）。

口径：离线单测 + Mock 供应商，不发起真实请求；不是真实供应商/真实平台实测。
"""

import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.core import schema  # noqa: E402
from src.runtime.advisor import (  # noqa: E402
    URGENCY_LABELS,
    AdviceError,
    AdviceNotFound,
    AdvisorService,
    build_rule_actions,
    build_rule_draft,
    build_rule_todo,
    classify,
    clear_advice_cards,
    rule_analysis,
    urgency_of,
)
from src.runtime.ai import AiService  # noqa: E402
from src.runtime.ai.registry import Registry  # noqa: E402
from src.runtime.auth import is_protected_path  # noqa: E402
from src.runtime.repo import RuntimeRepo  # noqa: E402

try:
    from fastapi.testclient import TestClient
except ImportError:  # pragma: no cover - 与其它任务一致的纯标准库降级
    TestClient = None

HAS_WEB_FRAMEWORK = TestClient is not None
ROOT = Path(__file__).resolve().parents[1]

HIGH_TEXT = "报销单发票校验失败，麻烦今天下班前给个结论，尽快回复。"
MEDIUM_TEXT = "明天上午需要确认新的值班表安排，麻烦看一下。"
LOW_TEXT = "有空的时候看一下这份材料。"


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def build_repo(text: str = HIGH_TEXT, platform: str = "dingtalk", event_id: str = "evt-p20-1"):
    repo = RuntimeRepo(":memory:")
    payload = schema.sample_inbound(platform, event_id)
    payload["content"]["text"] = text
    payload["sender"]["display_name"] = "财务小张"
    mid = repo.store.insert_inbound(payload)["message_id"]
    repo.store.update_status(mid, "received", "stored", 0, "ingest", "测试入库")
    return repo, mid


def snapshot_message(repo, message_id):
    message = repo.get_message(message_id)
    return {
        "status": message["status"],
        "version": message["version"],
        "history": int(repo.store.conn.execute(
            "SELECT COUNT(*) AS n FROM message_status_history WHERE message_id = ?", (message_id,)
        ).fetchone()["n"]),
        "outbox": int(repo.store.conn.execute("SELECT COUNT(*) AS n FROM outbox_events").fetchone()["n"]),
    }


class RuleEngineTests(unittest.TestCase):
    def test_category_rules_cover_five_buckets(self):
        self.assertEqual(classify("这笔报销的发票有问题"), "财务报销")
        self.assertEqual(classify("新同事账号权限还没开通"), "账号权限")
        self.assertEqual(classify("系统报错无法登录，错误码 0x80070005"), "故障报修")
        self.assertEqual(classify("客户要来咨询合同和报价"), "客户咨询")
        self.assertEqual(classify("今天下午开会"), "其他")
        self.assertEqual(classify(""), "其他")

    def test_urgency_high_medium_low(self):
        self.assertEqual(urgency_of("客户投诉，立刻处理！"), ("high", "高"))
        self.assertEqual(urgency_of("麻烦今天下班前给结论"), ("high", "高"))
        self.assertEqual(urgency_of("明天需要确认一下"), ("medium", "中"))
        self.assertEqual(urgency_of("有空看看这份材料"), ("low", "低"))
        self.assertEqual(urgency_of(""), ("low", "低"))
        self.assertEqual(set(URGENCY_LABELS), {"high", "medium", "low"})

    def test_rule_actions_depend_on_category_and_urgency(self):
        finance = build_rule_actions("财务报销", "high")
        account = build_rule_actions("账号权限", "high")
        slow = build_rule_actions("财务报销", "low")
        self.assertEqual(len(finance), 3)
        self.assertNotEqual(finance[1], account[1])
        self.assertNotEqual(finance[2], slow[2])
        self.assertIn("财务", finance[1])
        self.assertIn("30 分钟", finance[2])

    def test_rule_draft_is_reply_ready_and_mentions_deadline(self):
        message = {"message_id": 7, "content": {"text": HIGH_TEXT}}
        draft = build_rule_draft(message, "high")
        self.assertIn("您好", draft)
        self.assertIn("30 分钟", draft)
        self.assertIn("报销", draft)
        self.assertNotIn("【摘要】", draft)
        medium = build_rule_draft(message, "medium")
        self.assertIn("今天内", medium)

    def test_rule_todo_and_analysis_carry_message_id(self):
        message = {"message_id": 7, "content": {"text": HIGH_TEXT}}
        todos = build_rule_todo(message, "财务报销", "high")
        self.assertEqual(todos[0]["message_id"], 7)
        self.assertEqual(todos[0]["source"], "rule")
        self.assertIn("财务报销", todos[0]["title"])
        analysis = rule_analysis("财务报销", "high")
        self.assertIn("规则式研判", analysis)
        self.assertIn("财务报销", analysis)
        self.assertIn("高", analysis)


class AdvisorServiceTests(unittest.TestCase):
    def setUp(self):
        self.repo, self.message_id = build_repo()
        self.addCleanup(self.repo.store.close)

    def service(self, client=None, registry=None):
        registry = registry if registry is not None else Registry(env={})
        ai = AiService(self.repo, registry, client=client)
        return AdvisorService(self.repo, ai), registry

    def test_generate_returns_card_with_backlinks_and_sources(self):
        service, _ = self.service()
        card = service.generate(self.message_id)
        for key in ("advice_id", "message_id", "created_at", "source", "degraded", "error_kind",
                    "provider", "model", "latency_ms", "category", "urgency", "urgency_label",
                    "analysis", "suggested_actions", "reply_draft", "todo_items",
                    "adopted_draft", "adopted_todo", "adopted_at"):
            self.assertIn(key, card)
        self.assertEqual(card["message_id"], self.message_id)
        self.assertEqual(card["category"], "财务报销")
        self.assertEqual(card["urgency"], "high")
        self.assertEqual(card["urgency_label"], "高")
        # 默认 Mock 供应商成功 → 研判来源 ai；规则侧条目全部 rule 且带 message_id 回链
        self.assertFalse(card["degraded"])
        self.assertEqual(card["source"], "ai")
        self.assertEqual(card["error_kind"], "")
        self.assertEqual(card["analysis"]["source"], "ai")
        self.assertEqual(card["analysis"]["message_id"], self.message_id)
        self.assertIn("【摘要】", card["analysis"]["text"])
        self.assertGreaterEqual(len(card["suggested_actions"]), 2)
        for item in card["suggested_actions"]:
            self.assertEqual(item["message_id"], self.message_id)
            self.assertEqual(item["source"], "rule")
            self.assertTrue(item["text"])
        self.assertEqual(card["reply_draft"]["message_id"], self.message_id)
        self.assertEqual(card["reply_draft"]["source"], "rule")
        self.assertIn("您好", card["reply_draft"]["text"])
        self.assertGreaterEqual(len(card["todo_items"]), 1)
        for item in card["todo_items"]:
            self.assertEqual(item["message_id"], self.message_id)
            self.assertEqual(item["source"], "rule")
        self.assertFalse(card["adopted_draft"])
        self.assertFalse(card["adopted_todo"])
        self.assertIsNone(card["adopted_at"])

    def test_generate_is_read_only_does_not_touch_state_version_outbox(self):
        before = snapshot_message(self.repo, self.message_id)
        service, _ = self.service()
        service.generate(self.message_id)
        self.assertEqual(snapshot_message(self.repo, self.message_id), before)

    def test_generate_unknown_message_raises_keyerror(self):
        service, _ = self.service()
        with self.assertRaises(KeyError):
            service.generate(999999)

    def test_budget_exceeded_degrades_to_rule_analysis(self):
        service, registry = self.service(registry=Registry(env={}, budget_limit=0))
        card = service.generate(self.message_id)
        self.assertTrue(card["degraded"])
        self.assertEqual(card["error_kind"], "budget_exceeded")
        self.assertEqual(card["source"], "rule")
        self.assertEqual(card["analysis"]["source"], "rule")
        self.assertIn("【规则式研判】", card["analysis"]["text"])
        self.assertEqual(registry.state()["budget"]["used"], 1)
        for item in card["suggested_actions"] + [card["reply_draft"]] + card["todo_items"]:
            self.assertEqual(item["source"], "rule")
            self.assertEqual(item["message_id"], self.message_id)

    def test_missing_key_degrades_to_rule(self):
        registry = Registry(env={})
        registry.set_active("deepseek/deepseek-chat")
        service, _ = self.service(registry=registry)
        card = service.generate(self.message_id)
        self.assertTrue(card["degraded"])
        self.assertEqual(card["error_kind"], "missing_key")
        self.assertEqual(card["analysis"]["source"], "rule")
        self.assertEqual(card["provider"], "deepseek")

    def test_timeout_degrades_to_rule(self):
        def slow(_model_id, _message):
            raise TimeoutError("provider_timeout")

        service, _ = self.service(client=slow)
        card = service.generate(self.message_id)
        self.assertTrue(card["degraded"])
        self.assertEqual(card["error_kind"], "timeout")
        self.assertEqual(card["source"], "rule")
        self.assertIn("【规则式研判】", card["analysis"]["text"])

    def test_provider_error_degrades_to_rule(self):
        def boom(_model_id, _message):
            raise RuntimeError("provider_http_500")

        service, _ = self.service(client=boom)
        card = service.generate(self.message_id)
        self.assertTrue(card["degraded"])
        self.assertEqual(card["error_kind"], "provider_error")
        self.assertEqual(card["analysis"]["source"], "rule")

    def test_client_keyerror_and_blank_output_also_degrade(self):
        def key_error(_model_id, _message):
            raise KeyError("missing_key")

        service, _ = self.service(client=key_error)
        self.assertEqual(service.generate(self.message_id)["error_kind"], "missing_key")

        def blank(_model_id, _message):
            return "   "

        service, _ = self.service(client=blank)
        card = service.generate(self.message_id)
        self.assertTrue(card["degraded"])
        self.assertEqual(card["error_kind"], "provider_error")
        self.assertIn("【规则式研判】", card["analysis"]["text"])

    def test_each_generate_is_persisted_with_incrementing_id(self):
        service, _ = self.service()
        first = service.generate(self.message_id)
        second = service.generate(self.message_id)
        self.assertGreater(second["advice_id"], first["advice_id"])
        self.assertEqual(service.get(first["advice_id"])["advice_id"], first["advice_id"])
        self.assertEqual(service.metrics()["generated"], 2)

    def test_adopt_draft_marks_card_only(self):
        service, _ = self.service()
        before = snapshot_message(self.repo, self.message_id)
        card = service.generate(self.message_id)
        adopted = service.adopt(card["advice_id"], "draft", actor="duty-admin")
        self.assertTrue(adopted["adopted_draft"])
        self.assertFalse(adopted["adopted_todo"])
        self.assertIsNotNone(adopted["adopted_at"])
        self.assertEqual(adopted["reply_draft"]["text"], card["reply_draft"]["text"])
        # 采纳只是记录：不改消息状态/version、不写 outbox/状态历史
        self.assertEqual(snapshot_message(self.repo, self.message_id), before)
        self.assertEqual(service.get(card["advice_id"])["adopted_draft"], True)

    def test_adopt_todo_then_draft_accumulates(self):
        service, _ = self.service()
        card = service.generate(self.message_id)
        service.adopt(card["advice_id"], "todo", actor="duty-admin")
        both = service.adopt(card["advice_id"], "draft", actor="duty-admin")
        self.assertTrue(both["adopted_draft"])
        self.assertTrue(both["adopted_todo"])
        metrics = service.metrics()
        self.assertEqual(metrics["adopted"], 1)
        self.assertEqual(metrics["draft_adopted"], 1)
        self.assertEqual(metrics["todo_adopted"], 1)

    def test_adopt_rejects_invalid_kind_and_unknown_id(self):
        service, _ = self.service()
        card = service.generate(self.message_id)
        with self.assertRaises(AdviceError):
            service.adopt(card["advice_id"], "reply")
        with self.assertRaises(AdviceError):
            service.adopt(card["advice_id"], None)
        with self.assertRaises(AdviceNotFound):
            service.adopt(999999, "draft")
        with self.assertRaises(AdviceNotFound):
            service.get(999999)

    def test_metrics_are_recomputed_from_advice_cards(self):
        service, registry = self.service(registry=Registry(env={}, budget_limit=1))
        empty = service.metrics()
        self.assertEqual(empty["generated"], 0)
        self.assertEqual(empty["adoption_rate"], 0.0)
        self.assertEqual(empty["adopted"], 0)
        self.assertEqual(empty["degraded_generated"], 0)

        ai_card = service.generate(self.message_id)       # 第 1 次成功（ai）
        rule_card = service.generate(self.message_id)     # 第 2 次预算超限 → rule
        self.assertFalse(ai_card["degraded"])
        self.assertTrue(rule_card["degraded"])
        self.assertEqual(rule_card["error_kind"], "budget_exceeded")

        service.adopt(ai_card["advice_id"], "draft", actor="duty-admin")
        metrics = service.metrics()
        self.assertEqual(metrics["generated"], 2)
        self.assertEqual(metrics["adopted"], 1)
        self.assertEqual(metrics["draft_adopted"], 1)
        self.assertEqual(metrics["todo_adopted"], 0)
        self.assertAlmostEqual(metrics["adoption_rate"], 0.5)
        self.assertEqual(metrics["ai_generated"], 1)
        self.assertEqual(metrics["rule_generated"], 1)
        self.assertEqual(metrics["degraded_generated"], 1)

        service.adopt(rule_card["advice_id"], "todo", actor="duty-admin")
        metrics = service.metrics()
        self.assertEqual(metrics["adopted"], 2)
        self.assertEqual(metrics["todo_adopted"], 1)
        self.assertAlmostEqual(metrics["adoption_rate"], 1.0)
        # 重复采纳不重复计数
        service.adopt(rule_card["advice_id"], "todo", actor="duty-admin")
        self.assertEqual(service.metrics()["adopted"], 2)
        self.assertEqual(service.metrics()["todo_adopted"], 1)

    def test_adoption_rate_is_zero_safe_and_cleared_by_demo_reset_helper(self):
        service, _ = self.service()
        service.generate(self.message_id)
        self.assertEqual(service.metrics()["generated"], 1)
        cleared = clear_advice_cards(self.repo.store.conn, lock=self.repo.lock)
        self.assertEqual(cleared, 1)
        metrics = service.metrics()
        self.assertEqual(metrics["generated"], 0)
        self.assertEqual(metrics["adoption_rate"], 0.0)
        self.assertEqual(metrics["adopted"], 0)

    def test_registry_budget_counts_advisor_calls(self):
        service, registry = self.service()
        service.generate(self.message_id)
        service.generate(self.message_id)
        self.assertEqual(registry.state()["budget"]["used"], 2)


class AdvisorContractTests(unittest.TestCase):
    NEW_PATHS = (
        "/api/v1/messages/{messageId}/advice",
        "/api/v1/advice/{adviceId}/adopt",
        "/api/v1/ai/advice-metrics",
    )

    def test_new_routes_are_session_protected(self):
        for path in self.NEW_PATHS:
            self.assertTrue(is_protected_path(path), path)

    def test_contract_registers_three_routes_and_five_schemas(self):
        contract = json.loads(read(ROOT / "contracts" / "openapi.json"))
        paths = contract["paths"]
        # PROD-21 经 ADR-0009 再增 4 路径 / 6 schema（34 → 38、60 → 66）；PROD-20 的 3 路由仍在。
        self.assertEqual(len(paths), 38)
        self.assertEqual(len(contract["components"]["schemas"]), 66)
        self.assertEqual(set(paths["/api/v1/messages/{messageId}/advice"]), {"post"})
        self.assertEqual(set(paths["/api/v1/advice/{adviceId}/adopt"]), {"post"})
        self.assertEqual(set(paths["/api/v1/ai/advice-metrics"]), {"get"})
        for schema_name in ("AdviceItem", "AdviceTodoItem", "AdviceCard", "AdviceAdoptRequest", "AdviceMetrics"):
            self.assertIn(schema_name, contract["components"]["schemas"])
        card = contract["components"]["schemas"]["AdviceCard"]
        for field in ("advice_id", "message_id", "analysis", "suggested_actions", "reply_draft",
                      "todo_items", "adopted_draft", "adopted_todo", "adopted_at"):
            self.assertIn(field, card["properties"])
        self.assertEqual(card["properties"]["urgency"]["enum"], ["high", "medium", "low"])
        self.assertEqual(card["properties"]["source"]["enum"], ["rule", "ai"])
        adopt = contract["components"]["schemas"]["AdviceAdoptRequest"]
        self.assertEqual(adopt["properties"]["kind"]["enum"], ["draft", "todo"])
        metrics = contract["components"]["schemas"]["AdviceMetrics"]
        self.assertIn("adoption_rate", metrics["properties"])

    def test_app_source_wires_three_routes(self):
        source = read(ROOT / "src" / "runtime" / "app.py")
        self.assertIn('/api/v1/messages/{message_id}/advice', source)
        self.assertIn('/api/v1/advice/{advice_id}/adopt', source)
        self.assertIn('/api/v1/ai/advice-metrics', source)
        self.assertIn("AdvisorService", source)
        self.assertIn("advisor.generate(message_id)", source)
        self.assertIn("advisor.adopt(", source)
        self.assertIn("advisor.metrics()", source)

    def test_client_exposes_advice_methods_and_routes(self):
        client = read(ROOT / "web" / "src" / "api" / "client.js")
        contract = json.loads(read(ROOT / "contracts" / "openapi.json"))
        for route in self.NEW_PATHS:
            self.assertIn(f'"{route}"', client)
            self.assertIn(route, contract["paths"])
        for method in ("adviseMessage:", "adoptAdvice:", "adviceMetrics:"):
            self.assertIn(method, client)
        self.assertIn("{adviceId}", client)
        # 既有 PROD-06 方法保留
        for token in ("summarize:", "aiMetrics:", "listAiProviders:"):
            self.assertIn(token, client)

    def test_advice_card_and_reply_integration(self):
        card = read(ROOT / "web" / "src" / "components" / "AdviceCard.vue")
        self.assertIn("处置建议", card)
        self.assertIn("生成处置建议", card)
        self.assertIn("采纳草稿到回复框", card)
        self.assertIn("转为待办备注", card)
        self.assertIn("message_id", card)
        self.assertIn("adoptAdvice", card)
        self.assertIn("adviseMessage", card)
        self.assertIn("adviceMetrics", card)
        self.assertIn("updateTodo", card)
        self.assertIn("AI 不会自动发送", card)
        # 建议卡绝不调用发送/确认/处理/重试等会改状态的接口
        for forbidden in ("client.reply(", "client.confirm(", "client.process(", "client.retry("):
            self.assertNotIn(forbidden, card)
        reply = read(ROOT / "web" / "src" / "components" / "ConversationReply.vue")
        self.assertIn('import AdviceCard from "./AdviceCard.vue"', reply)
        self.assertIn("<AdviceCard", reply)
        self.assertIn('@use-draft="applyAdviceDraft"', reply)
        self.assertIn("function applyAdviceDraft(value)", reply)
        self.assertIn("text.value = value;", reply)
        app = read(ROOT / "web" / "src" / "App.vue")
        self.assertIn('@select="selectMessage"', app)
        styles = read(ROOT / "web" / "src" / "styles.css")
        for token in (".advice-card", ".advice-src", ".advice-block", ".advice-metrics"):
            self.assertIn(token, styles)

    def test_advisor_source_never_sends_or_changes_state(self):
        source = read(ROOT / "src" / "runtime" / "advisor.py")
        self.assertIn("adoption_rate", source)
        self.assertIn("advice", source.lower())
        for forbidden in ("accept_reply", "confirm_ack", "update_status", "INSERT INTO outbox",
                          "INSERT INTO messages", "client.reply", "send_message"):
            self.assertNotIn(forbidden, source)
        self.assertIn("不发送", source)

    def test_adr_0008_and_verification_freeze_exist(self):
        adr = read(ROOT / "docs" / "design" / "adr" / "0008-ai-duty-advisor.md")
        for token in ("PROD-20", "/api/v1/messages/{messageId}/advice",
                      "/api/v1/advice/{adviceId}/adopt", "/api/v1/ai/advice-metrics", "继续下一步"):
            self.assertIn(token, adr)
        features = json.loads(read(ROOT / ".harness" / "feature_list.json"))
        task = next(item for item in features["features"] if item["id"] == "PROD-20")
        self.assertTrue(task["verification"]["ready"])
        self.assertIn("tests.test_prod20_advisor", " ".join(task["verification"]["commands"]))


@unittest.skipUnless(HAS_WEB_FRAMEWORK, "解释器缺少 Web 框架测试客户端，跳过 HTTP 流程用例")
class AdvisorHttpTests(unittest.TestCase):
    def setUp(self):
        from src.runtime.app import create_app
        from src.runtime.hub import EventHub

        self.repo, self.message_id = build_repo()
        self.addCleanup(self.repo.store.close)
        self.env = patch.dict(os.environ, {"UM_ADMIN_USERNAME": "adv-admin", "UM_ADMIN_PASSWORD": "placeholder-password"})
        self.env.start()
        self.addCleanup(self.env.stop)
        app = create_app(self.repo, EventHub(), outbox=None, adapters={})
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        login = self.client.post("/api/v1/auth/login", json={"username": "adv-admin", "password": "placeholder-password"})
        self.assertEqual(login.status_code, 200)

    def test_advice_generate_adopt_metrics_flow(self):
        generated = self.client.post(f"/api/v1/messages/{self.message_id}/advice")
        self.assertEqual(generated.status_code, 200)
        card = generated.json()
        self.assertEqual(card["message_id"], self.message_id)
        self.assertEqual(card["category"], "财务报销")
        self.assertIn(card["analysis"]["source"], ("ai", "rule"))
        advice_id = card["advice_id"]

        metrics = self.client.get("/api/v1/ai/advice-metrics").json()
        self.assertEqual(metrics["generated"], 1)
        self.assertEqual(metrics["adopted"], 0)
        self.assertEqual(metrics["adoption_rate"], 0.0)

        adopted = self.client.post(f"/api/v1/advice/{advice_id}/adopt", json={"kind": "draft"})
        self.assertEqual(adopted.status_code, 200)
        self.assertTrue(adopted.json()["adopted_draft"])
        self.assertFalse(adopted.json()["adopted_todo"])

        todo = self.client.post(f"/api/v1/advice/{advice_id}/adopt", json={"kind": "todo"})
        self.assertEqual(todo.status_code, 200)
        self.assertTrue(todo.json()["adopted_todo"])

        metrics = self.client.get("/api/v1/ai/advice-metrics").json()
        self.assertEqual(metrics["generated"], 1)
        self.assertEqual(metrics["adopted"], 1)
        self.assertEqual(metrics["draft_adopted"], 1)
        self.assertEqual(metrics["todo_adopted"], 1)
        self.assertAlmostEqual(metrics["adoption_rate"], 1.0)

    def test_http_advice_does_not_change_message(self):
        before = snapshot_message(self.repo, self.message_id)
        card = self.client.post(f"/api/v1/messages/{self.message_id}/advice").json()
        self.client.post(f"/api/v1/advice/{card['advice_id']}/adopt", json={"kind": "draft"})
        self.client.post(f"/api/v1/advice/{card['advice_id']}/adopt", json={"kind": "todo"})
        self.assertEqual(snapshot_message(self.repo, self.message_id), before)

    def test_advice_unknown_message_404(self):
        self.assertEqual(self.client.post("/api/v1/messages/999999/advice").status_code, 404)

    def test_adopt_validation_and_404(self):
        card = self.client.post(f"/api/v1/messages/{self.message_id}/advice").json()
        self.assertEqual(
            self.client.post(f"/api/v1/advice/{card['advice_id']}/adopt", json={"kind": "reply"}).status_code, 422)
        self.assertEqual(
            self.client.post(f"/api/v1/advice/{card['advice_id']}/adopt", json={}).status_code, 422)
        self.assertEqual(
            self.client.post(f"/api/v1/advice/{card['advice_id']}/adopt", json={"kind": "draft", "x": 1}).status_code, 422)
        self.assertEqual(self.client.post("/api/v1/advice/999999/adopt", json={"kind": "draft"}).status_code, 404)

    def test_degraded_advice_via_http_when_budget_exhausted(self):
        from src.runtime.app import create_app
        from src.runtime.hub import EventHub

        registry = Registry(env={}, budget_limit=0)
        ai = AiService(self.repo, registry)
        app = create_app(self.repo, EventHub(), outbox=None, adapters={}, ai=ai)
        client = TestClient(app)
        self.addCleanup(client.close)
        client.post("/api/v1/auth/login", json={"username": "adv-admin", "password": "placeholder-password"})
        card = client.post(f"/api/v1/messages/{self.message_id}/advice").json()
        self.assertTrue(card["degraded"])
        self.assertEqual(card["error_kind"], "budget_exceeded")
        self.assertEqual(card["analysis"]["source"], "rule")
        self.assertIn("【规则式研判】", card["analysis"]["text"])

    def test_routes_require_session(self):
        from src.runtime.app import create_app
        from src.runtime.hub import EventHub

        anonymous = TestClient(create_app(self.repo, EventHub(), outbox=None, adapters={}))
        self.addCleanup(anonymous.close)
        self.assertEqual(anonymous.post(f"/api/v1/messages/{self.message_id}/advice").status_code, 401)
        self.assertEqual(anonymous.post("/api/v1/advice/1/adopt", json={"kind": "draft"}).status_code, 401)
        self.assertEqual(anonymous.get("/api/v1/ai/advice-metrics").status_code, 401)

    def test_agent_role_can_generate_and_adopt(self):
        created = self.client.post("/api/v1/users", json={
            "username": "adv-agent", "password": "placeholder-password", "role": "agent", "display_name": "值班员",
        })
        self.assertEqual(created.status_code, 201)
        agent = TestClient(self.client.app)
        self.addCleanup(agent.close)
        login = agent.post("/api/v1/auth/login", json={"username": "adv-agent", "password": "placeholder-password"})
        self.assertEqual(login.status_code, 200)
        generated = agent.post(f"/api/v1/messages/{self.message_id}/advice")
        self.assertEqual(generated.status_code, 200)
        adopted = agent.post(f"/api/v1/advice/{generated.json()['advice_id']}/adopt", json={"kind": "draft"})
        self.assertEqual(adopted.status_code, 200)
        self.assertTrue(adopted.json()["adopted_draft"])


if __name__ == "__main__":
    unittest.main()
