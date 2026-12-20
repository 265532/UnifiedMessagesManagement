"""PROD-23 规则自动化中心（无代码规则）离线单测。

覆盖：条件（平台/关键词/发送人/类型/时段，含跨零点）与动作（打标/待办/通知/星标）、
预览只读、启停、命中计数（rule_hits 实算）、幂等执行、内部标记回链、审计动作（rule.create/update/run）、
只做内部动作（不改消息状态/version/outbox、不回复/不确认）、HTTP 流程与角色鉴权、契约与前端接线。

口径：离线单测 + TestClient；不是真实平台联调。
"""

import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.core import schema  # noqa: E402
from src.runtime.audit import (  # noqa: E402
    ACTION_RULE_CREATE,
    ACTION_RULE_RUN,
    ACTION_RULE_UPDATE,
    ACTIONS,
)
from src.runtime.auth import is_protected_path  # noqa: E402
from src.runtime.repo import RuntimeRepo  # noqa: E402
from src.runtime.rules import (  # noqa: E402
    RuleError,
    RuleNotFound,
    RuleStore,
    clean_actions,
    clean_conditions,
    clear_rules,
    message_matches,
    message_view,
)

try:
    from fastapi.testclient import TestClient
except ImportError:  # pragma: no cover
    TestClient = None

HAS_WEB_FRAMEWORK = TestClient is not None
ROOT = Path(__file__).resolve().parents[1]


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


_SEQ = 0


def seed(repo, text, sender, occurred, platform="dingtalk", message_type="text", seq=None):
    global _SEQ
    _SEQ += 1
    payload = schema.sample_inbound(platform, f"evt-p23-{_SEQ}")
    payload["content"]["text"] = text
    payload["sender"]["display_name"] = sender
    payload["occurred_at"] = occurred
    payload["message_type"] = message_type
    mid = repo.store.insert_inbound(payload)["message_id"]
    repo.store.update_status(mid, "received", "stored", 0, "ingest", "测试入库")
    return mid


def build_repo():
    repo = RuntimeRepo(":memory:")
    ids = {
        "m1": seed(repo, "报销单发票校验失败，请今天下班前给结论", "财务小张", "2026-12-20T09:30:00+08:00"),
        "m2": seed(repo, "新同事账号权限还没有开通", "HR 小李", "2026-12-20T14:20:00+08:00", platform="feishu"),
        "m3": seed(repo, "三楼打印机报错，错误码 0x80070005", "行政小王", "2026-12-20T23:10:00+08:00"),
        "m4": seed(repo, "客户咨询合同报价与演示安排", "客户经理", "2026-12-21T02:10:00+08:00", platform="feishu"),
    }
    # m2 设为 file 类型（直接改 payload，仅用于类型条件分支）
    repo.store.conn.execute(
        "UPDATE messages SET payload_json = json_set(payload_json, '$.message_type', 'file') WHERE id = ?",
        (ids["m2"],),
    )
    repo.store.conn.commit()
    return repo, ids


def rule_payload(**overrides):
    payload = {
        "name": "报销打标",
        "conditions": {"keyword": "报销"},
        "actions": {"tag": "财务报销", "star": True},
    }
    payload.update(overrides)
    return payload


def snapshot_messages(repo):
    rows = repo.store.conn.execute("SELECT id, status, version FROM messages ORDER BY id").fetchall()
    history = int(repo.store.conn.execute("SELECT COUNT(*) AS n FROM message_status_history").fetchone()["n"])
    outbox = int(repo.store.conn.execute("SELECT COUNT(*) AS n FROM outbox_events").fetchone()["n"])
    return [(int(row["id"]), row["status"], int(row["version"])) for row in rows], history, outbox


class ConditionTests(unittest.TestCase):
    def message(self, **overrides):
        base = {
            "message_id": 1, "platform": "dingtalk", "message_type": "text",
            "occurred_at": "2026-12-20T09:30:00+08:00",
            "content": {"text": "报销单发票校验失败，请今天下班前给结论"},
            "sender": {"display_name": "财务小张"},
        }
        base.update(overrides)
        return base

    def test_clean_conditions_accepts_all_five_dimensions(self):
        cleaned = clean_conditions({
            "platform": "feishu", "keyword": " 发票 ", "sender": "财务",
            "message_type": "text", "time_from": "09:00", "time_to": "18:00",
        })
        self.assertEqual(cleaned["platform"], "feishu")
        self.assertEqual(cleaned["keyword"], "发票")
        self.assertEqual(cleaned["sender"], "财务")
        self.assertEqual(cleaned["message_type"], "text")
        self.assertEqual(cleaned["time_from"], "09:00")
        self.assertEqual(cleaned["time_to"], "18:00")

    def test_clean_conditions_rejects_invalid(self):
        for raw in ({}, {"keyword": "  "}, {"platform": "wechat"}, {"time_from": "9:00"},
                    {"time_to": "24:00"}, {"keyword": "x" * 81}, {"unknown": 1}, "not-a-dict"):
            with self.assertRaises(RuleError, msg=str(raw)):
                clean_conditions(raw)

    def test_clean_actions_accepts_four_kinds(self):
        self.assertEqual(clean_actions({"tag": " 财务报销 ", "todo": True, "notify": True, "star": True}),
                         {"tag": "财务报销", "todo": True, "notify": True, "star": True})
        self.assertEqual(clean_actions({"star": True}), {"star": True})
        self.assertEqual(clean_actions({"tag": "x"}), {"tag": "x"})

    def test_clean_actions_rejects_invalid(self):
        for raw in ({}, {"tag": ""}, {"tag": "x" * 21}, {"todo": "yes"}, {"star": 1},
                    {"unknown": True}, "nope"):
            with self.assertRaises(RuleError, msg=str(raw)):
                clean_actions(raw)

    def test_platform_and_keyword_matching(self):
        self.assertTrue(message_matches(self.message(), {"platform": "dingtalk"}))
        self.assertFalse(message_matches(self.message(), {"platform": "feishu"}))
        self.assertTrue(message_matches(self.message(), {"keyword": "发票"}))
        self.assertFalse(message_matches(self.message(), {"keyword": "打印机"}))
        upper = self.message(content={"text": "VPN 证书过期，请尽快恢复"})
        self.assertTrue(message_matches(upper, {"keyword": "vpn"}), "关键词应忽略大小写")
        self.assertTrue(message_matches(upper, {"keyword": "VPN"}))

    def test_sender_and_message_type_matching(self):
        self.assertTrue(message_matches(self.message(), {"sender": "财务"}))
        self.assertFalse(message_matches(self.message(), {"sender": "行政"}))
        self.assertTrue(message_matches(self.message(), {"message_type": "text"}))
        self.assertFalse(message_matches(self.message(), {"message_type": "file"}))

    def test_time_window_matching_and_overnight(self):
        msg = self.message()
        self.assertTrue(message_matches(msg, {"time_from": "09:00", "time_to": "10:00"}))
        self.assertFalse(message_matches(msg, {"time_from": "10:00", "time_to": "18:00"}))
        self.assertTrue(message_matches(msg, {"time_from": "09:30"}))
        self.assertTrue(message_matches(msg, {"time_to": "09:30"}))
        evening = self.message(occurred_at="2026-12-20T23:10:00+08:00")
        night = self.message(occurred_at="2026-12-21T02:10:00+08:00")
        self.assertTrue(message_matches(evening, {"time_from": "22:00", "time_to": "06:00"}))
        self.assertTrue(message_matches(night, {"time_from": "22:00", "time_to": "06:00"}))
        self.assertFalse(message_matches(msg, {"time_from": "22:00", "time_to": "06:00"}))
        self.assertFalse(message_matches(self.message(occurred_at="bad"), {"time_from": "09:00"}))

    def test_combined_conditions_all_must_match(self):
        msg = self.message()
        self.assertTrue(message_matches(msg, {"platform": "dingtalk", "keyword": "报销", "sender": "财务"}))
        self.assertFalse(message_matches(msg, {"platform": "feishu", "keyword": "报销", "sender": "财务"}))
        self.assertFalse(message_matches(msg, {"platform": "dingtalk", "keyword": "报销", "sender": "行政"}))

    def test_message_view_has_backlink_fields(self):
        view = message_view(self.message())
        self.assertEqual(view["message_id"], 1)
        self.assertEqual(view["platform"], "dingtalk")
        self.assertEqual(view["sender_name"], "财务小张")
        self.assertEqual(view["message_type"], "text")
        self.assertIn("报销", view["content_excerpt"])


class RuleStoreTests(unittest.TestCase):
    def setUp(self):
        self.repo, self.ids = build_repo()
        self.addCleanup(self.repo.store.close)
        self.store = RuleStore(self.repo)

    def test_create_and_list_rule(self):
        created = self.store.create(rule_payload(), actor="admin")
        self.assertGreaterEqual(created["rule_id"], 1)
        self.assertEqual(created["name"], "报销打标")
        self.assertTrue(created["enabled"])
        self.assertEqual(created["conditions"], {"keyword": "报销"})
        self.assertEqual(created["actions"], {"tag": "财务报销", "star": True})
        self.assertEqual(created["hit_count"], 0)
        self.assertEqual(created["created_by"], "admin")
        listed = self.store.list()
        self.assertEqual(listed["total"], 1)
        self.assertEqual(listed["items"][0]["rule_id"], created["rule_id"])
        self.assertEqual(self.store.get(created["rule_id"])["name"], "报销打标")

    def test_create_rejects_invalid_payloads(self):
        with self.assertRaises(RuleError):
            self.store.create({"name": "", "conditions": {"keyword": "x"}, "actions": {"star": True}})
        with self.assertRaises(RuleError):
            self.store.create({"name": "x", "conditions": {}, "actions": {"star": True}})
        with self.assertRaises(RuleError):
            self.store.create({"name": "x", "conditions": {"keyword": "a"}, "actions": {}})
        with self.assertRaises(RuleError):
            self.store.create({"name": "x", "conditions": {"keyword": "a"}, "actions": {"star": True}, "enabled": "yes"})

    def test_preview_is_read_only_and_lists_matches(self):
        rule = self.store.create(rule_payload())
        preview = self.store.preview(rule["rule_id"])
        self.assertEqual(preview["rule_id"], rule["rule_id"])
        self.assertEqual(preview["rule_name"], "报销打标")
        self.assertEqual(preview["matched_count"], 1)
        self.assertEqual([item["message_id"] for item in preview["matches"]], [self.ids["m1"]])
        self.assertIn("报销", preview["matches"][0]["content_excerpt"])
        # 只读：不写命中/标记/审计
        self.assertEqual(self.store.marks()["total"], 0)
        self.assertEqual(self.store.get(rule["rule_id"])["hit_count"], 0)
        rows = self.repo.store.conn.execute("SELECT COUNT(*) AS n FROM rule_hits").fetchone()["n"]
        self.assertEqual(int(rows), 0)

    def test_run_writes_hits_and_marks(self):
        rule = self.store.create(rule_payload())
        result = self.store.run(rule["rule_id"], actor="admin")
        self.assertEqual(result["matched"], 1)
        self.assertEqual(result["new_hits"], 1)
        self.assertEqual(result["hit_count"], 1)
        self.assertEqual(result["applied"], 1)
        self.assertEqual(self.store.get(rule["rule_id"])["hit_count"], 1)
        marks = self.store.marks()
        self.assertEqual(marks["total"], 1)
        mark = marks["items"][0]
        self.assertEqual(mark["message_id"], self.ids["m1"])
        self.assertEqual(mark["rule_id"], rule["rule_id"])
        self.assertEqual(mark["rule_name"], "报销打标")
        self.assertEqual(mark["tag"], "财务报销")
        self.assertTrue(mark["starred"])
        self.assertFalse(mark["todo"])
        self.assertFalse(mark["notify"])

    def test_run_is_idempotent(self):
        rule = self.store.create(rule_payload())
        first = self.store.run(rule["rule_id"], actor="admin")
        second = self.store.run(rule["rule_id"], actor="admin")
        self.assertEqual(first["new_hits"], 1)
        self.assertEqual(second["new_hits"], 0)
        self.assertEqual(second["matched"], 1)
        self.assertEqual(second["hit_count"], 1)
        self.assertEqual(self.store.marks()["total"], 1)
        rows = self.repo.store.conn.execute("SELECT COUNT(*) AS n FROM rule_hits").fetchone()["n"]
        self.assertEqual(int(rows), 1)

    def test_run_marks_all_four_actions(self):
        rule = self.store.create({
            "name": "四动作",
            "conditions": {"keyword": "打印机"},
            "actions": {"tag": "故障报修", "todo": True, "notify": True, "star": True},
        })
        self.store.run(rule["rule_id"], actor="admin")
        mark = self.store.marks()["items"][0]
        self.assertEqual(mark["message_id"], self.ids["m3"])
        self.assertEqual(mark["tag"], "故障报修")
        self.assertTrue(mark["todo"])
        self.assertTrue(mark["notify"])
        self.assertTrue(mark["starred"])

    def test_run_does_not_change_message_state_version_or_outbox(self):
        before = snapshot_messages(self.repo)
        rule = self.store.create(rule_payload())
        self.store.preview(rule["rule_id"])
        self.store.run(rule["rule_id"], actor="admin")
        self.assertEqual(snapshot_messages(self.repo), before)

    def test_condition_dimensions_against_real_messages(self):
        # 平台
        feishu = self.store.create({"name": "飞书", "conditions": {"platform": "feishu"}, "actions": {"star": True}})
        self.store.run(feishu["rule_id"], actor="admin")
        ids = [item["message_id"] for item in self.store.marks()["items"]]
        self.assertEqual(sorted(ids), sorted([self.ids["m2"], self.ids["m4"]]))
        # 发送人
        sender = self.store.create({"name": "财务", "conditions": {"sender": "财务"}, "actions": {"tag": "财务"}})
        self.assertEqual(self.store.preview(sender["rule_id"])["matched_count"], 1)
        # 消息类型
        file_rule = self.store.create({"name": "文件", "conditions": {"message_type": "file"}, "actions": {"star": True}})
        self.assertEqual([m["message_id"] for m in self.store.preview(file_rule["rule_id"])["matches"]], [self.ids["m2"]])
        # 时段（跨零点）
        night = self.store.create({"name": "夜间", "conditions": {"time_from": "22:00", "time_to": "06:00"},
                                   "actions": {"notify": True}})
        matched = sorted(item["message_id"] for item in self.store.preview(night["rule_id"])["matches"])
        self.assertEqual(matched, sorted([self.ids["m3"], self.ids["m4"]]))
        # 组合条件
        combo = self.store.create({"name": "组合", "conditions": {"platform": "dingtalk", "keyword": "报错", "time_from": "22:00", "time_to": "23:59"},
                                   "actions": {"todo": True}})
        self.assertEqual([m["message_id"] for m in self.store.preview(combo["rule_id"])["matches"]], [self.ids["m3"]])

    def test_preview_caps_matches_at_limit(self):
        for index in range(55):
            seed(self.repo, f"批量关键词消息 {index}", "批量", "2026-12-20T12:00:00+08:00")
        rule = self.store.create({"name": "批量", "conditions": {"keyword": "批量关键词"}, "actions": {"star": True}})
        preview = self.store.preview(rule["rule_id"])
        self.assertEqual(preview["matched_count"], 55)
        self.assertEqual(len(preview["matches"]), 50)

    def test_update_enable_disable_and_conditions(self):
        rule = self.store.create(rule_payload())
        paused = self.store.update(rule["rule_id"], {"enabled": False}, actor="admin")
        self.assertFalse(paused["enabled"])
        self.assertFalse(self.store.get(rule["rule_id"])["enabled"])
        resumed = self.store.update(rule["rule_id"], {"enabled": True}, actor="admin")
        self.assertTrue(resumed["enabled"])
        changed = self.store.update(rule["rule_id"], {"conditions": {"keyword": "打印机"}, "actions": {"todo": True}},
                                    actor="ops")
        self.assertEqual(changed["conditions"], {"keyword": "打印机"})
        self.assertEqual(changed["actions"], {"todo": True})
        self.assertEqual(changed["updated_by"], "ops")
        self.assertEqual([m["message_id"] for m in self.store.preview(rule["rule_id"])["matches"]], [self.ids["m3"]])

    def test_update_rejects_invalid(self):
        rule = self.store.create(rule_payload())
        for payload in ({}, {"unknown": 1}, {"enabled": "yes"}, {"name": ""}, {"conditions": {}}, {"actions": {}}):
            with self.assertRaises(RuleError, msg=str(payload)):
                self.store.update(rule["rule_id"], payload, actor="admin")

    def test_unknown_rule_raises_not_found(self):
        for call in (lambda: self.store.get(999), lambda: self.store.preview(999),
                     lambda: self.store.run(999), lambda: self.store.update(999, {"enabled": False})):
            with self.assertRaises(RuleNotFound):
                call()

    def test_clear_rules_for_demo_reset(self):
        rule = self.store.create(rule_payload())
        self.store.run(rule["rule_id"], actor="admin")
        cleared = clear_rules(self.repo.store.conn, lock=self.repo.lock)
        self.assertEqual(cleared, 1)
        self.assertEqual(self.store.list()["total"], 0)
        self.assertEqual(self.store.marks()["total"], 0)
        rows = self.repo.store.conn.execute("SELECT COUNT(*) AS n FROM rule_hits").fetchone()["n"]
        self.assertEqual(int(rows), 0)

    def test_two_rules_can_mark_same_message(self):
        first = self.store.create(rule_payload())
        second = self.store.create({"name": "星级", "conditions": {"keyword": "报销"}, "actions": {"star": True, "notify": True}})
        self.store.run(first["rule_id"], actor="admin")
        self.store.run(second["rule_id"], actor="admin")
        marks = self.store.marks()["items"]
        self.assertEqual(len(marks), 2)
        self.assertEqual({m["rule_id"] for m in marks}, {first["rule_id"], second["rule_id"]})
        self.assertEqual(self.store.get(first["rule_id"])["hit_count"], 1)
        self.assertEqual(self.store.get(second["rule_id"])["hit_count"], 1)

    def test_rules_source_only_does_internal_actions(self):
        source = read(ROOT / "src" / "runtime" / "rules.py")
        for token in ("hit_count", "rule_hits", "rule_marks", "只做内部", "打标"):
            self.assertIn(token, source)
        for forbidden in ("accept_reply", "confirm_ack", "update_status(", "INSERT INTO outbox",
                          "INSERT INTO messages", "client.reply", "send_message", "release_reply"):
            self.assertNotIn(forbidden, source)
        self.assertIn(ACTION_RULE_CREATE, ACTIONS)
        self.assertIn(ACTION_RULE_UPDATE, ACTIONS)
        self.assertIn(ACTION_RULE_RUN, ACTIONS)


class RuleContractTests(unittest.TestCase):
    NEW_PATHS = ("/api/v1/rules", "/api/v1/rules/{ruleId}", "/api/v1/rules/{ruleId}/preview",
                 "/api/v1/rules/{ruleId}/run", "/api/v1/rules/marks")

    def test_new_routes_are_session_protected(self):
        for path in self.NEW_PATHS:
            self.assertTrue(is_protected_path(path), path)

    def test_contract_registers_five_paths_and_eleven_schemas(self):
        contract = json.loads(read(ROOT / "contracts" / "openapi.json"))
        paths = contract["paths"]
        self.assertEqual(len(paths), 50)
        self.assertEqual(len(contract["components"]["schemas"]), 93)
        self.assertEqual(set(paths["/api/v1/rules"]), {"get", "post"})
        self.assertEqual(set(paths["/api/v1/rules/{ruleId}"]), {"patch"})
        self.assertEqual(set(paths["/api/v1/rules/{ruleId}/preview"]), {"post"})
        self.assertEqual(set(paths["/api/v1/rules/{ruleId}/run"]), {"post"})
        self.assertEqual(set(paths["/api/v1/rules/marks"]), {"get"})
        schemas = contract["components"]["schemas"]
        for name in ("RuleConditions", "RuleActions", "Rule", "RuleCreateRequest", "RuleUpdateRequest",
                     "RuleList", "RuleMatch", "RulePreview", "RuleRunResult", "RuleMark", "RuleMarkList"):
            self.assertIn(name, schemas)
        self.assertEqual(schemas["RuleConditions"]["minProperties"], 1)
        self.assertEqual(schemas["RuleActions"]["minProperties"], 1)
        self.assertEqual(schemas["Rule"]["properties"]["conditions"]["$ref"], "#/components/schemas/RuleConditions")
        self.assertIn("hit_count", schemas["Rule"]["properties"])
        enum = schemas["AuditLogEntry"]["properties"]["action"]["enum"]
        for action in ("rule.create", "rule.update", "rule.run"):
            self.assertIn(action, enum)

    def test_app_source_wires_rule_routes_and_audit(self):
        source = read(ROOT / "src" / "runtime" / "app.py")
        for path in ("/api/v1/rules", "/api/v1/rules/{rule_id}", "/api/v1/rules/{rule_id}/preview",
                     "/api/v1/rules/{rule_id}/run", "/api/v1/rules/marks"):
            self.assertIn(path, source)
        for token in ("RuleStore", "rules.preview(", "rules.run(", "ACTION_RULE_CREATE",
                      "ACTION_RULE_UPDATE", "ACTION_RULE_RUN"):
            self.assertIn(token, source)

    def test_client_exposes_rule_methods(self):
        client = read(ROOT / "web" / "src" / "api" / "client.js")
        contract = json.loads(read(ROOT / "contracts" / "openapi.json"))
        for route in self.NEW_PATHS:
            self.assertIn(f'"{route}"', client)
            self.assertIn(route, contract["paths"])
        for method in ("listRules:", "createRule:", "updateRule:", "previewRule:", "runRule:",
                       "listRuleMarks:", "listAudit:"):
            self.assertIn(method, client)

    def test_rule_center_frontend_wiring(self):
        panel = read(ROOT / "web" / "src" / "components" / "RuleCenter.vue")
        for token in ("规则自动化", "新建规则", "预览", "执行规则", "启用", "停用", "命中",
                      "打标", "生成待办", "内部通知", "加星标", "审计", "只做内部动作",
                      "不自动回复", "不自动确认", "listRules", "createRule", "updateRule",
                      "previewRule", "runRule", "listRuleMarks", "listAudit"):
            self.assertIn(token, panel)
        app = read(ROOT / "web" / "src" / "App.vue")
        for token in ('import RuleCenter from "./components/RuleCenter.vue"',
                      'label: "规则自动化"', "RULE_VIEW", "state.activeView === 'rules'",
                      "<RuleCenter", "views[8]"):
            self.assertIn(token, app)
        self.assertNotIn("const view = views[action.index];", app)
        styles = read(ROOT / "web" / "src" / "styles.css")
        for token in (".rule-page", ".rule-form", ".rule-list", ".rule-matches", ".rule-marks", ".rule-audits"):
            self.assertIn(token, styles)

    def test_adr_0011_and_freeze_exist(self):
        adr = read(ROOT / "docs" / "design" / "adr" / "0011-rule-automation.md")
        for token in ("PROD-23", "/api/v1/rules", "rule.create", "继续下一步"):
            self.assertIn(token, adr)
        features = json.loads(read(ROOT / ".harness" / "feature_list.json"))
        task = next(item for item in features["features"] if item["id"] == "PROD-23")
        self.assertTrue(task["verification"]["ready"])
        self.assertIn("tests.test_prod23_rules", " ".join(task["verification"]["commands"]))


@unittest.skipUnless(HAS_WEB_FRAMEWORK, "解释器缺少 Web 框架测试客户端，跳过 HTTP 流程用例")
class RuleHttpTests(unittest.TestCase):
    def setUp(self):
        from src.runtime.app import create_app
        from src.runtime.hub import EventHub

        self.repo, self.ids = build_repo()
        self.addCleanup(self.repo.store.close)
        self.env = patch.dict(os.environ, {"UM_ADMIN_USERNAME": "rule-admin", "UM_ADMIN_PASSWORD": "placeholder-password"})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.app = create_app(self.repo, EventHub(), outbox=None, adapters={})
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)
        login = self.client.post("/api/v1/auth/login", json={"username": "rule-admin", "password": "placeholder-password"})
        self.assertEqual(login.status_code, 200)

    def _create(self, **overrides):
        response = self.client.post("/api/v1/rules", json=rule_payload(**overrides))
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_create_preview_run_marks_and_audit_flow(self):
        created = self._create()
        self.assertEqual(created["hit_count"], 0)
        self.assertEqual(created["created_by"], "rule-admin")
        listed = self.client.get("/api/v1/rules")
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(listed.json()["total"], 1)

        preview = self.client.post(f"/api/v1/rules/{created['rule_id']}/preview")
        self.assertEqual(preview.status_code, 200)
        self.assertEqual(preview.json()["matched_count"], 1)
        self.assertEqual(preview.json()["matches"][0]["message_id"], self.ids["m1"])
        # 预览只读：无命中、无标记、无 rule.run 审计
        self.assertEqual(self.client.get("/api/v1/rules").json()["items"][0]["hit_count"], 0)
        self.assertEqual(self.client.get("/api/v1/rules/marks").json()["total"], 0)
        self.assertEqual(self.client.get("/api/v1/audit", params={"action": "rule.run"}).json()["total"], 0)

        run = self.client.post(f"/api/v1/rules/{created['rule_id']}/run")
        self.assertEqual(run.status_code, 200)
        self.assertEqual(run.json()["matched"], 1)
        self.assertEqual(run.json()["new_hits"], 1)
        self.assertEqual(run.json()["hit_count"], 1)
        again = self.client.post(f"/api/v1/rules/{created['rule_id']}/run")
        self.assertEqual(again.json()["new_hits"], 0)
        self.assertEqual(again.json()["hit_count"], 1)

        marks = self.client.get("/api/v1/rules/marks").json()
        self.assertEqual(marks["total"], 1)
        mark = marks["items"][0]
        self.assertEqual(mark["message_id"], self.ids["m1"])
        self.assertEqual(mark["tag"], "财务报销")
        self.assertTrue(mark["starred"])
        self.assertEqual(mark["rule_name"], "报销打标")

        audits = self.client.get("/api/v1/audit", params={"action": "rule.run"}).json()["items"]
        self.assertEqual(len(audits), 2, "两次 run 各留一条审计")
        self.assertEqual(audits[0]["action"], "rule.run")
        self.assertEqual(audits[0]["actor"], "rule-admin")
        self.assertEqual(audits[0]["object_id"], str(created["rule_id"]))
        self.assertIn("matched=1", audits[0]["result"])
        created_audits = self.client.get("/api/v1/audit", params={"action": "rule.create"}).json()["items"]
        self.assertEqual(created_audits[0]["object_id"], str(created["rule_id"]))

    def test_patch_enables_disables_and_audits(self):
        created = self._create()
        paused = self.client.patch(f"/api/v1/rules/{created['rule_id']}", json={"enabled": False})
        self.assertEqual(paused.status_code, 200)
        self.assertFalse(paused.json()["enabled"])
        self.assertEqual(self.client.get("/api/v1/rules").json()["items"][0]["enabled"], False)
        updated = self.client.patch(f"/api/v1/rules/{created['rule_id']}", json={
            "name": "新名字", "conditions": {"keyword": "打印机"}, "actions": {"todo": True, "notify": True},
            "enabled": True,
        })
        self.assertEqual(updated.status_code, 200)
        self.assertTrue(updated.json()["enabled"])
        self.assertEqual(updated.json()["name"], "新名字")
        audits = self.client.get("/api/v1/audit", params={"action": "rule.update"}).json()["items"]
        self.assertEqual(len(audits), 2)
        self.assertEqual(audits[0]["object_id"], str(created["rule_id"]))

    def test_run_only_internal_no_message_or_outbox_change(self):
        before = snapshot_messages(self.repo)
        created = self._create()
        self.client.post(f"/api/v1/rules/{created['rule_id']}/preview")
        self.client.post(f"/api/v1/rules/{created['rule_id']}/run")
        self.assertEqual(snapshot_messages(self.repo), before)
        detail = self.client.get(f"/api/v1/messages/{self.ids['m1']}").json()
        self.assertEqual(detail["status"], "stored")

    def test_validation_422(self):
        bad_payloads = [
            {"name": "x", "conditions": {}, "actions": {"star": True}},
            {"name": "x", "conditions": {"keyword": "a"}, "actions": {}},
            {"name": "", "conditions": {"keyword": "a"}, "actions": {"star": True}},
            {"name": "x", "conditions": {"platform": "wechat"}, "actions": {"star": True}},
            {"name": "x", "conditions": {"keyword": "a"}, "actions": {"star": True}, "extra": 1},
            {"name": "x", "conditions": {"keyword": "a"}, "actions": {"tag": "x" * 21}},
            {"name": "x", "conditions": {"keyword": "a"}, "actions": {"star": True}, "enabled": "yes"},
        ]
        for payload in bad_payloads:
            self.assertEqual(self.client.post("/api/v1/rules", json=payload).status_code, 422, str(payload))
        created = self._create()
        self.assertEqual(self.client.patch(f"/api/v1/rules/{created['rule_id']}", json={}).status_code, 422)
        self.assertEqual(self.client.patch(f"/api/v1/rules/{created['rule_id']}", json={"nope": 1}).status_code, 422)
        self.assertEqual(self.client.patch(f"/api/v1/rules/{created['rule_id']}", json={"enabled": 1}).status_code, 422)
        self.assertEqual(self.client.post("/api/v1/rules", content="{not json", headers={"Content-Type": "application/json"}).status_code, 422)

    def test_unknown_rule_404(self):
        self.assertEqual(self.client.patch("/api/v1/rules/999", json={"enabled": False}).status_code, 404)
        self.assertEqual(self.client.post("/api/v1/rules/999/preview").status_code, 404)
        self.assertEqual(self.client.post("/api/v1/rules/999/run").status_code, 404)

    def test_routes_require_session(self):
        from src.runtime.app import create_app
        from src.runtime.hub import EventHub

        anonymous = TestClient(create_app(self.repo, EventHub(), outbox=None, adapters={}))
        self.addCleanup(anonymous.close)
        self.assertEqual(anonymous.get("/api/v1/rules").status_code, 401)
        self.assertEqual(anonymous.post("/api/v1/rules", json=rule_payload()).status_code, 401)
        self.assertEqual(anonymous.patch("/api/v1/rules/1", json={"enabled": False}).status_code, 401)
        self.assertEqual(anonymous.post("/api/v1/rules/1/preview").status_code, 401)
        self.assertEqual(anonymous.post("/api/v1/rules/1/run").status_code, 401)
        self.assertEqual(anonymous.get("/api/v1/rules/marks").status_code, 401)

    def test_agent_can_read_preview_and_marks_but_not_write(self):
        created = self._create()
        self.client.post(f"/api/v1/rules/{created['rule_id']}/run")
        made = self.client.post("/api/v1/users", json={
            "username": "rule-agent", "password": "placeholder-password", "role": "agent", "display_name": "值班员",
        })
        self.assertEqual(made.status_code, 201)
        agent = TestClient(self.app)
        self.addCleanup(agent.close)
        self.assertEqual(agent.post("/api/v1/auth/login", json={"username": "rule-agent", "password": "placeholder-password"}).status_code, 200)
        self.assertEqual(agent.get("/api/v1/rules").status_code, 200)
        self.assertEqual(agent.post(f"/api/v1/rules/{created['rule_id']}/preview").status_code, 200)
        self.assertEqual(agent.get("/api/v1/rules/marks").status_code, 200)
        self.assertEqual(agent.post("/api/v1/rules", json=rule_payload()).status_code, 403)
        self.assertEqual(agent.patch(f"/api/v1/rules/{created['rule_id']}", json={"enabled": False}).status_code, 403)
        self.assertEqual(agent.post(f"/api/v1/rules/{created['rule_id']}/run").status_code, 403)
        self.assertEqual(agent.get("/api/v1/audit").status_code, 403)


if __name__ == "__main__":
    unittest.main()
