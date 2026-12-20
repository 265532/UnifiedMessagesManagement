"""PROD-24 问消息（自然语言检索问答）离线单测。

覆盖：自然语言解析（平台/状态/日期/关键词）→ 结构化筛选 → 复用 F-01 服务端搜索 → 只读摘要回答；
每条结论带 message_id 回链；PROD-06 四类降级 → 退化为关键词搜索（丢弃结构化条件）；空结果；
只读（不改消息/不写 outbox/审计/ai_calls）；沿用会话权限（agent 可用、匿名 401）；契约与前端接线。

口径：离线单测 + TestClient + Mock 供应商；不是真实模型/真实平台实测。
"""

import json
import os
import sys
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.core import schema  # noqa: E402
from src.runtime.ai import AiService  # noqa: E402
from src.runtime.ai.registry import Registry  # noqa: E402
from src.runtime.ask import (  # noqa: E402
    AskError,
    AskService,
    MAX_CONCLUSIONS,
    MAX_REFERENCES,
    parse_question,
    rule_answer,
)
from src.runtime.auth import is_protected_path  # noqa: E402
from src.runtime.repo import RuntimeRepo  # noqa: E402

try:
    from fastapi.testclient import TestClient
except ImportError:  # pragma: no cover
    TestClient = None

HAS_WEB_FRAMEWORK = TestClient is not None
ROOT = Path(__file__).resolve().parents[1]
TODAY = date(2026, 12, 20)
NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


_SEQ = 0


def seed(repo, text, sender, occurred, platform="dingtalk", status="stored"):
    global _SEQ
    _SEQ += 1
    payload = schema.sample_inbound(platform, f"evt-p24-{_SEQ}")
    payload["content"]["text"] = text
    payload["sender"]["display_name"] = sender
    payload["occurred_at"] = occurred
    mid = repo.store.insert_inbound(payload)["message_id"]
    repo.store.update_status(mid, "received", "stored", 0, "ingest", "测试入库")
    current = repo.get_message(mid)
    if status != "stored":
        from src.core.state_machine import can_transition

        # 仅用合法路径推进到目标状态（测试夹具）
        paths = {
            "displayed": ["stored→displayed"], "processed": ["stored→displayed", "displayed→processed"],
            "replying": ["stored→displayed", "displayed→processed", "processed→replying"],
            "replied": ["stored→displayed", "displayed→processed", "processed→replying", "replying→replied"],
            "confirmed": ["stored→displayed", "displayed→processed", "processed→replying", "replying→replied",
                          "replied→confirmed"],
            "send_failed": ["stored→displayed", "displayed→processed", "processed→replying", "replying→send_failed"],
            "dead": ["stored→displayed", "displayed→processed", "processed→replying", "replying→send_failed",
                     "send_failed→dead"],
        }
        for step in paths[status]:
            source, target = step.split("→")
            if can_transition(source, target):
                current = repo.store.update_status(mid, source, target, current["version"], "tester", "fixture")
    return mid


def build_repo():
    repo = RuntimeRepo(":memory:")
    ids = {
        "m1": seed(repo, "报销单发票校验失败，请今天下班前给结论", "财务小张", "2026-12-19T09:30:00+08:00"),
        "m2": seed(repo, "客户咨询合同报价与演示安排", "客户经理", "2026-12-19T14:20:00+08:00", platform="feishu"),
        "m3": seed(repo, "昨天的发票还没收到，麻烦催一下", "财务小张", "2026-12-19T16:00:00+08:00",
                   platform="feishu", status="replied"),
        "m4": seed(repo, "三楼打印机报错 0x80070005", "行政小王", "2026-12-18T10:00:00+08:00", status="confirmed"),
        "m5": seed(repo, "发票已收到，谢谢", "客户经理", "2026-12-20T09:00:00+08:00", platform="feishu"),
        "m6": seed(repo, "明天的会议改到三点", "行政小王", "2026-12-20T11:00:00+08:00"),
    }
    return repo, ids


def snapshot(repo):
    rows = repo.store.conn.execute("SELECT id, status, version FROM messages ORDER BY id").fetchall()
    history = int(repo.store.conn.execute("SELECT COUNT(*) AS n FROM message_status_history").fetchone()["n"])
    outbox = int(repo.store.conn.execute("SELECT COUNT(*) AS n FROM outbox_events").fetchone()["n"])
    return [(int(row["id"]), row["status"], int(row["version"])) for row in rows], history, outbox


class ParseQuestionTests(unittest.TestCase):
    def test_platform_detection(self):
        self.assertEqual(parse_question("昨天飞书关于发票的消息有哪些？", TODAY)["platform"], "feishu")
        self.assertEqual(parse_question("今天钉钉有哪些消息", TODAY)["platform"], "dingtalk")
        self.assertEqual(parse_question("feishu 上的客户咨询", TODAY)["platform"], "feishu")
        self.assertIsNone(parse_question("最近有什么消息", TODAY)["platform"])

    def test_status_detection(self):
        self.assertEqual(parse_question("今天待处理的钉钉消息", TODAY)["status"], "stored")
        self.assertEqual(parse_question("已确认的消息有哪些？", TODAY)["status"], "confirmed")
        self.assertEqual(parse_question("已回复的飞书消息", TODAY)["status"], "replied")
        self.assertEqual(parse_question("失败的消息", TODAY)["status"], "send_failed")
        self.assertEqual(parse_question("死信有几条", TODAY)["status"], "dead")
        self.assertIsNone(parse_question("最近的发票消息", TODAY)["status"])

    def test_today_and_yesterday(self):
        today_q = parse_question("今天关于发票的消息", TODAY)
        self.assertEqual(today_q["date_from"], "2026-12-20")
        self.assertEqual(today_q["date_to"], "2026-12-20")
        self.assertEqual(today_q["keyword"], "发票")
        yesterday = parse_question("昨天飞书关于发票的投诉有哪些？", TODAY)
        self.assertEqual(yesterday["date_from"], "2026-12-19")
        self.assertEqual(yesterday["date_to"], "2026-12-19")
        self.assertEqual(yesterday["platform"], "feishu")
        self.assertEqual(yesterday["keyword"], "发票")
        self.assertEqual(yesterday["keywords"], ["发票", "投诉"])

    def test_recent_days_and_week_and_explicit_dates(self):
        recent = parse_question("最近 3 天关于打印机的消息", TODAY)
        self.assertEqual((recent["date_from"], recent["date_to"]), ("2026-12-18", "2026-12-20"))
        self.assertEqual(recent["keyword"], "打印机")
        week = parse_question("最近一周的报销消息", TODAY)
        self.assertEqual((week["date_from"], week["date_to"]), ("2026-12-14", "2026-12-20"))
        self.assertEqual(week["keyword"], "报销")
        explicit = parse_question("2026-12-18 的发票消息", TODAY)
        self.assertEqual((explicit["date_from"], explicit["date_to"]), ("2026-12-18", "2026-12-18"))
        self.assertEqual(explicit["keyword"], "发票")
        ranged = parse_question("2026-12-18 到 2026-12-19 的失败消息", TODAY)
        self.assertEqual((ranged["date_from"], ranged["date_to"]), ("2026-12-18", "2026-12-19"))
        self.assertEqual(ranged["status"], "send_failed")

    def test_question_without_keyword_has_none(self):
        parsed = parse_question("今天待处理的钉钉消息", TODAY)
        self.assertIsNone(parsed["keyword"])
        self.assertEqual(parsed["keywords"], [])
        self.assertIsNone(parse_question("", TODAY)["keyword"])

    def test_plain_keyword_question(self):
        parsed = parse_question("发票", TODAY)
        self.assertEqual(parsed["keyword"], "发票")
        self.assertIsNone(parsed["platform"])
        self.assertIsNone(parsed["date_from"])


class AskServiceTests(unittest.TestCase):
    def setUp(self):
        self.repo, self.ids = build_repo()
        self.addCleanup(self.repo.store.close)

    def service(self, client=None, registry=None):
        registry = registry if registry is not None else Registry(env={})
        ai = AiService(self.repo, registry, client=client)
        return AskService(self.repo, ai), registry

    def ask(self, question, **kwargs):
        service, registry = self.service(**kwargs)
        return service.ask(question, now=NOW)

    def test_structured_search_returns_answer_and_message_links(self):
        result = self.ask("昨天飞书关于发票的消息有哪些？")
        self.assertEqual(result["question"], "昨天飞书关于发票的消息有哪些？")
        self.assertEqual(result["filters"]["platform"], "feishu")
        self.assertEqual(result["filters"]["date_from"], "2026-12-19")
        self.assertEqual(result["filters"]["date_to"], "2026-12-19")
        self.assertEqual(result["filters"]["keyword"], "发票")
        self.assertEqual(result["search_mode"], "structured")
        self.assertEqual(result["filters_used"], result["filters"])
        self.assertEqual(result["matched"], 1)
        self.assertEqual([ref["message_id"] for ref in result["references"]], [self.ids["m3"]])
        self.assertEqual([item["message_id"] for item in result["conclusions"]], [self.ids["m3"]])
        self.assertIn("发票", result["conclusions"][0]["text"])
        self.assertEqual(result["answer"]["source"], "ai")
        self.assertFalse(result["answer"]["degraded"])
        self.assertTrue(result["answer"]["text"])
        self.assertIn("【摘要】", result["answer"]["text"])
        ref = result["references"][0]
        for field in ("message_id", "platform", "sender_name", "status", "occurred_at", "content_excerpt"):
            self.assertIn(field, ref)
        self.assertEqual(ref["platform"], "feishu")
        self.assertEqual(ref["status"], "replied")

    def test_structured_filters_platform_status_date(self):
        today = self.ask("今天待处理的钉钉消息")
        self.assertEqual(today["filters"]["platform"], "dingtalk")
        self.assertEqual(today["filters"]["status"], "stored")
        self.assertEqual((today["filters"]["date_from"], today["filters"]["date_to"]), ("2026-12-20", "2026-12-20"))
        self.assertEqual(today["matched"], 1)
        self.assertEqual([r["message_id"] for r in today["references"]], [self.ids["m6"]])
        confirmed = self.ask("已确认的消息有哪些？")
        self.assertEqual(confirmed["filters"]["status"], "confirmed")
        self.assertEqual([r["message_id"] for r in confirmed["references"]], [self.ids["m4"]])
        recent = self.ask("最近 3 天关于打印机的消息")
        self.assertEqual(recent["matched"], 1)
        self.assertEqual(recent["references"][0]["message_id"], self.ids["m4"])

    def test_keyword_only_question(self):
        result = self.ask("发票")
        self.assertEqual(result["search_mode"], "keyword")
        self.assertEqual(result["filters"]["keyword"], "发票")
        self.assertIsNone(result["filters"]["platform"])
        self.assertEqual(result["matched"], 3)
        ids = sorted(ref["message_id"] for ref in result["references"])
        self.assertEqual(ids, sorted([self.ids["m1"], self.ids["m3"], self.ids["m5"]]))
        self.assertTrue(all(item["message_id"] in ids for item in result["conclusions"]))

    def test_today_keyword_search(self):
        result = self.ask("今天关于发票的消息")
        self.assertEqual(result["matched"], 1)
        self.assertEqual(result["references"][0]["message_id"], self.ids["m5"])

    def test_no_match_returns_empty_conclusions_and_guidance(self):
        result = self.ask("火星基地的消息")
        self.assertEqual(result["matched"], 0)
        self.assertEqual(result["references"], [])
        self.assertEqual(result["conclusions"], [])
        self.assertIn("没有找到", result["answer"]["text"])

    def test_ask_is_read_only(self):
        before = snapshot(self.repo)
        self.ask("昨天飞书关于发票的消息有哪些？")
        self.ask("今天待处理的钉钉消息")
        self.assertEqual(snapshot(self.repo), before)
        self.assertEqual(int(self.repo.store.conn.execute("SELECT COUNT(*) AS n FROM ai_calls").fetchone()["n"]), 0,
                         "提问不应写入 ai_calls（不改 PROD-06 摘要指标）")

    def test_validation_errors(self):
        service, _ = self.service()
        with self.assertRaises(AskError):
            service.ask("")
        with self.assertRaises(AskError):
            service.ask("   ")
        with self.assertRaises(AskError):
            service.ask("x" * 201)
        with self.assertRaises(AskError):
            service.ask(None)

    def test_budget_exceeded_falls_back_to_keyword_search(self):
        service, registry = self.service(registry=Registry(env={}, budget_limit=0))
        result = service.ask("昨天飞书关于发票的消息有哪些？", now=NOW)
        self.assertTrue(result["answer"]["degraded"])
        self.assertEqual(result["answer"]["error_kind"], "budget_exceeded")
        self.assertEqual(result["answer"]["source"], "rule")
        self.assertEqual(result["search_mode"], "keyword_fallback")
        # 降级：丢弃平台/日期，只按关键词「发票」检索 → 3 条（含 dingtalk 与今天）
        self.assertEqual(result["matched"], 3)
        self.assertEqual(result["filters_used"]["keyword"], "发票")
        self.assertIsNone(result["filters_used"]["platform"])
        self.assertIsNone(result["filters_used"]["date_from"])
        ids = sorted(ref["message_id"] for ref in result["references"])
        self.assertEqual(ids, sorted([self.ids["m1"], self.ids["m3"], self.ids["m5"]]))
        self.assertIn("退化为关键词搜索", result["answer"]["text"])
        self.assertEqual(registry.state()["budget"]["used"], 1)

    def test_missing_key_falls_back_to_keyword_search(self):
        registry = Registry(env={})
        registry.set_active("deepseek/deepseek-chat")
        service, _ = self.service(registry=registry)
        result = service.ask("今天待处理的钉钉消息", now=NOW)
        self.assertEqual(result["answer"]["error_kind"], "missing_key")
        self.assertEqual(result["answer"]["source"], "rule")
        self.assertEqual(result["search_mode"], "keyword_fallback")
        # 无关键词 → 退化为无关键词过滤（全量）；仍返回 references 且带 message_id
        self.assertEqual(result["matched"], 6)
        self.assertIsNone(result["filters_used"]["keyword"])
        self.assertTrue(result["references"])
        self.assertTrue(all(ref["message_id"] > 0 for ref in result["references"]))

    def test_timeout_and_provider_error_fall_back(self):
        def slow(_model_id, _message):
            raise TimeoutError("provider_timeout")

        service, _ = self.service(client=slow)
        result = service.ask("昨天飞书关于发票的消息有哪些？", now=NOW)
        self.assertEqual(result["answer"]["error_kind"], "timeout")
        self.assertEqual(result["search_mode"], "keyword_fallback")
        self.assertEqual(result["matched"], 3)

        def boom(_model_id, _message):
            raise RuntimeError("provider_http_500")

        service, _ = self.service(client=boom)
        result = service.ask("昨天飞书关于发票的消息有哪些？", now=NOW)
        self.assertEqual(result["answer"]["error_kind"], "provider_error")
        self.assertEqual(result["answer"]["source"], "rule")
        self.assertEqual(result["search_mode"], "keyword_fallback")

    def test_blank_model_output_degrades(self):
        service, _ = self.service(client=lambda _model_id, _message: "   ")
        result = service.ask("昨天飞书关于发票的消息有哪些？", now=NOW)
        self.assertTrue(result["answer"]["degraded"])
        self.assertEqual(result["answer"]["error_kind"], "provider_error")
        self.assertEqual(result["search_mode"], "keyword_fallback")

    def test_references_and_conclusions_are_truncated(self):
        for index in range(12):
            seed(self.repo, f"批量问消息 {index}", "批量", "2026-12-19T10:00:00+08:00")
        result = self.ask("批量问")
        self.assertEqual(result["matched"], 12)
        self.assertEqual(len(result["references"]), MAX_REFERENCES)
        self.assertEqual(len(result["conclusions"]), MAX_CONCLUSIONS)
        self.assertTrue(all(isinstance(item["message_id"], int) for item in result["conclusions"]))

    def test_rule_answer_mentions_filters_and_counts(self):
        text = rule_answer({"platform": "feishu", "keyword": "发票"}, 2, [{"message_id": 7, "content_text": "发票还没收到"}])
        self.assertIn("飞书", text)
        self.assertIn("关键词「发票」", text)
        self.assertIn("2 条", text)
        self.assertIn("#7", text)
        empty = rule_answer({"keyword": "不存在"}, 0, [], degraded=True)
        self.assertIn("退化为关键词搜索", empty)
        self.assertIn("没有找到", empty)

    def test_ask_source_never_writes_or_sends(self):
        source = read(ROOT / "src" / "runtime" / "ask.py")
        self.assertIn("message_id", source)
        self.assertIn("ask", source.lower())
        for forbidden in ("accept_reply", "confirm_ack", "update_status(", "INSERT INTO outbox",
                          "INSERT INTO messages", "INSERT INTO audit", "INSERT INTO ai_calls", "client.reply"):
            self.assertNotIn(forbidden, source)
        self.assertNotIn("CREATE TABLE", source, "问消息不新增数据表")


class AskContractTests(unittest.TestCase):
    def test_ask_route_is_session_protected(self):
        self.assertTrue(is_protected_path("/api/v1/ask"))

    def test_contract_registers_ask_path_and_six_schemas(self):
        contract = json.loads(read(ROOT / "contracts" / "openapi.json"))
        paths = contract["paths"]
        self.assertEqual(len(paths), 50)
        self.assertEqual(len(contract["components"]["schemas"]), 93)
        self.assertEqual(set(paths["/api/v1/ask"]), {"post"})
        schemas = contract["components"]["schemas"]
        for name in ("AskRequest", "AskFilters", "AskAnswer", "AskConclusion", "AskReference", "AskResult"):
            self.assertIn(name, schemas)
        self.assertEqual(schemas["AskRequest"]["properties"]["question"]["maxLength"], 200)
        self.assertEqual(schemas["AskResult"]["properties"]["search_mode"]["enum"],
                         ["structured", "keyword", "keyword_fallback"])
        for field in ("question", "filters", "filters_used", "search_mode", "matched", "answer",
                      "conclusions", "references", "created_at"):
            self.assertIn(field, schemas["AskResult"]["properties"])
        self.assertEqual(schemas["AskConclusion"]["required"], ["message_id", "text"])
        self.assertEqual(schemas["AskFilters"]["required"],
                         ["platform", "status", "date_from", "date_to", "keyword"])
        self.assertIn("keyword_fallback", json.dumps(paths["/api/v1/ask"], ensure_ascii=False))

    def test_app_source_wires_ask_service_and_route(self):
        source = read(ROOT / "src" / "runtime" / "app.py")
        for token in ("AskService", "/api/v1/ask", "ask.ask(", "AskError", "ask = AskService(repo, ai)"):
            self.assertIn(token, source)

    def test_client_exposes_ask_method(self):
        client = read(ROOT / "web" / "src" / "api" / "client.js")
        self.assertIn('ask: "/api/v1/ask"', client)
        self.assertIn("ask: (question) =>", client)
        self.assertIn("body: { question }", client)

    def test_ask_panel_and_view_wiring(self):
        panel = read(ROOT / "web" / "src" / "components" / "AskPanel.vue")
        for token in ("问消息", "自然语言检索问答", "结构化筛选", "关键词搜索", "退化为关键词搜索", "只读",
                      "message_id", "AI 回答", "规则式回答", "emit(\"select\"", "ask(", "conclusions", "references"):
            self.assertIn(token, panel)
        app = read(ROOT / "web" / "src" / "App.vue")
        for token in ('import AskPanel from "./components/AskPanel.vue"', 'label: "问消息"', "ASK_VIEW",
                      "state.activeView === 'ask'", "<AskPanel", "views[9]", "views[10]"):
            self.assertIn(token, app)
        styles = read(ROOT / "web" / "src" / "styles.css")
        for token in (".ask-page", ".ask-form", ".ask-answer", ".ask-conclusions", ".ask-references"):
            self.assertIn(token, styles)

    def test_adr_0012_and_freeze_exist(self):
        adr = read(ROOT / "docs" / "design" / "adr" / "0012-ask-messages.md")
        for token in ("PROD-24", "/api/v1/ask", "keyword_fallback", "继续下一步"):
            self.assertIn(token, adr)
        features = json.loads(read(ROOT / ".harness" / "feature_list.json"))
        task = next(item for item in features["features"] if item["id"] == "PROD-24")
        self.assertTrue(task["verification"]["ready"])
        self.assertIn("tests.test_prod24_ask", " ".join(task["verification"]["commands"]))


@unittest.skipUnless(HAS_WEB_FRAMEWORK, "解释器缺少 Web 框架测试客户端，跳过 HTTP 流程用例")
class AskHttpTests(unittest.TestCase):
    def setUp(self):
        from src.runtime.app import create_app
        from src.runtime.hub import EventHub

        self.repo, self.ids = build_repo()
        self.addCleanup(self.repo.store.close)
        self.env = patch.dict(os.environ, {"UM_ADMIN_USERNAME": "ask-admin", "UM_ADMIN_PASSWORD": "placeholder-password"})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.app = create_app(self.repo, EventHub(), outbox=None, adapters={})
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)
        login = self.client.post("/api/v1/auth/login", json={"username": "ask-admin", "password": "placeholder-password"})
        self.assertEqual(login.status_code, 200)

    def test_admin_ask_flow(self):
        response = self.client.post("/api/v1/ask", json={"question": "发票"})
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["filters"]["keyword"], "发票")
        self.assertEqual(body["search_mode"], "keyword")
        self.assertEqual(body["matched"], 3)
        self.assertEqual(body["answer"]["source"], "ai")
        self.assertTrue(body["conclusions"])
        self.assertTrue(all("message_id" in item for item in body["conclusions"]))
        self.assertEqual({item["message_id"] for item in body["references"]},
                         {self.ids["m1"], self.ids["m3"], self.ids["m5"]})
        self.assertIn("created_at", body)

    def test_admin_ask_structured_flow(self):
        response = self.client.post("/api/v1/ask", json={"question": "昨天飞书关于发票的消息有哪些？"})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["search_mode"], "structured")
        self.assertEqual(body["matched"], 1)
        self.assertEqual(body["references"][0]["message_id"], self.ids["m3"])
        self.assertEqual(body["conclusions"][0]["message_id"], self.ids["m3"])

    def test_validation_422(self):
        for payload in ({}, {"question": ""}, {"question": "   "}, {"question": "x" * 201},
                        {"question": 123}, {"question": "发票", "extra": 1}):
            self.assertEqual(self.client.post("/api/v1/ask", json=payload).status_code, 422, str(payload))
        self.assertEqual(self.client.post("/api/v1/ask", content="{bad", headers={"Content-Type": "application/json"}).status_code, 422)

    def test_ask_is_read_only_over_http(self):
        before = snapshot(self.repo)
        self.client.post("/api/v1/ask", json={"question": "发票"})
        self.assertEqual(snapshot(self.repo), before)
        self.assertEqual(self.client.get("/api/v1/messages/1").json()["status"], "stored")

    def test_routes_require_session(self):
        from src.runtime.app import create_app
        from src.runtime.hub import EventHub

        anonymous = TestClient(create_app(self.repo, EventHub(), outbox=None, adapters={}))
        self.addCleanup(anonymous.close)
        self.assertEqual(anonymous.post("/api/v1/ask", json={"question": "发票"}).status_code, 401)

    def test_agent_can_ask_with_same_session_policy(self):
        made = self.client.post("/api/v1/users", json={
            "username": "ask-agent", "password": "placeholder-password", "role": "agent", "display_name": "值班员",
        })
        self.assertEqual(made.status_code, 201)
        agent = TestClient(self.app)
        self.addCleanup(agent.close)
        self.assertEqual(agent.post("/api/v1/auth/login", json={"username": "ask-agent", "password": "placeholder-password"}).status_code, 200)
        response = agent.post("/api/v1/ask", json={"question": "今天待处理的钉钉消息"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["matched"], 1)
        self.assertEqual(response.json()["references"][0]["message_id"], self.ids["m6"])


if __name__ == "__main__":
    unittest.main()
