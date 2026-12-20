"""PROD-13 待办增强回归：截止时间 / 负责人 / 内部备注 / 超期筛选与到期提醒事件源。

全部离线用例：内存库 + Mock 装配，不连接真实平台、不向真实用户发送消息。
关键口径：
- 待办字段只存 ``todo_extensions`` 侧表，消息 status / version 不变；
- 内部备注只回待办视图，绝不进 outbox 载荷、不发往平台；
- 超期由服务端判定（``due_at`` 已过且仍 pending），并作为 ``todo_due`` 建议进入
  站内与桌面提醒共用的事件源；前端不自造截止时间。
"""

import json
import os
import re
import shutil
import subprocess
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.core import schema  # noqa: E402
from src.runtime.repo import RuntimeRepo  # noqa: E402
from src.runtime.stats import build_stats  # noqa: E402
from src.runtime.todo_ext import (  # noqa: E402
    MAX_ASSIGNEE_LEN,
    MAX_NOTE_LEN,
    TODO_DUE_SUGGESTION_KIND,
    TODO_PATCH_FIELDS,
    TodoExtError,
    TodoExtStore,
    clean_patch,
    is_overdue,
    parse_due_at,
)

try:
    from fastapi.testclient import TestClient
except ImportError:
    TestClient = None

HAS_WEB_FRAMEWORK = TestClient is not None
ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "contracts" / "openapi.json"
APP_PY = ROOT / "src" / "runtime" / "app.py"
MODULE = ROOT / "src" / "runtime" / "todo_ext.py"
CLIENT = ROOT / "web" / "src" / "api" / "client.js"
APP_VUE = ROOT / "web" / "src" / "App.vue"
TODO_VIEW = ROOT / "web" / "src" / "components" / "TodoCenter.vue"
CENTER = ROOT / "web" / "src" / "notify" / "center.js"
DESKTOP = ROOT / "web" / "src" / "notify" / "desktop.js"
ADMIN_USER = "p13-admin"
ADMIN_PASSWORD = "admin-pass-13"
AGENT_USER = "p13-agent"
AGENT_PASSWORD = "agent-pass-13"
INTERNAL_NOTE = "内部备注：等财务复核，禁止外发"


def read(path):
    return path.read_text(encoding="utf-8")


def _insert(repo, event_id, platform="dingtalk"):
    payload = schema.sample_inbound(platform, event_id)
    mid = repo.store.insert_inbound(payload)["message_id"]
    repo.store.update_status(mid, "received", "stored", 0, "ingest", "测试入库")
    return mid


def _advance(repo, mid, *targets):
    message = repo.get_message(mid)
    for target in targets:
        message = repo.store.update_status(
            mid, message["status"], target, message["version"], "test", "测试推进"
        )
    return message


def _past(hours=2):
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()


def _future(hours=2):
    return (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat()


def _todo_due(stats):
    return [item for item in stats["suggestions"] if item["kind"] == TODO_DUE_SUGGESTION_KIND]


class RecordingOutbox:
    """只记录受理，不发送：本文件不产生任何平台调用。"""

    def __init__(self):
        self.sent = []

    def send(self, message_id):
        self.sent.append(message_id)
        return {"ok": True, "reason": "离线用例不发送"}


class PatchValidationTests(unittest.TestCase):
    def test_only_three_contract_fields_are_accepted(self):
        self.assertEqual(TODO_PATCH_FIELDS, ("due_at", "assignee", "note"))
        self.assertEqual(clean_patch({"note": "x"}), {"note": "x"})
        for body in ({"status": "processed"}, {"due_at": None, "version": 3}, {}):
            with self.assertRaises(TodoExtError):
                clean_patch(body)
        with self.assertRaises(TodoExtError):
            clean_patch("not-an-object")

    def test_due_at_is_normalized_to_utc_and_requires_offset(self):
        self.assertIsNone(parse_due_at(None))
        self.assertEqual(parse_due_at("2027-01-10T18:00:00+08:00"), "2027-01-10T10:00:00+00:00")
        self.assertEqual(parse_due_at("2027-01-10T10:00:00Z"), "2027-01-10T10:00:00+00:00")
        for value in ("2027-01-10T18:00", "2027-01-10", "", "  ", "昨天", 123):
            with self.assertRaises(TodoExtError):
                parse_due_at(value)

    def test_assignee_and_note_length_and_type_limits(self):
        self.assertEqual(clean_patch({"assignee": "  duty  "})["assignee"], "duty")
        self.assertIsNone(clean_patch({"assignee": ""})["assignee"])
        self.assertIsNone(clean_patch({"note": ""})["note"])
        with self.assertRaises(TodoExtError):
            clean_patch({"assignee": "x" * (MAX_ASSIGNEE_LEN + 1)})
        with self.assertRaises(TodoExtError):
            clean_patch({"note": "x" * (MAX_NOTE_LEN + 1)})
        for body in ({"assignee": 7}, {"note": ["a"]}):
            with self.assertRaises(TodoExtError):
                clean_patch(body)

    def test_overdue_requires_pending_and_elapsed_deadline(self):
        self.assertTrue(is_overdue(_past(), "pending"))
        self.assertFalse(is_overdue(_future(), "pending"))
        self.assertFalse(is_overdue(_past(), "processed"))
        self.assertFalse(is_overdue(None, "pending"))


class ExtensionStoreTests(unittest.TestCase):
    def setUp(self):
        self.repo = RuntimeRepo(":memory:")
        self.addCleanup(self.repo.store.close)
        self.mid = _insert(self.repo, "evt-p13-store-1")
        self.store = self.repo.todo_ext

    def test_apply_merges_incrementally_and_keeps_unsubmitted_fields(self):
        self.store.apply(self.mid, {"due_at": parse_due_at(_past()), "note": INTERNAL_NOTE}, "tester")
        merged = self.store.apply(self.mid, {"assignee": "duty"}, "tester")
        self.assertEqual(merged["note"], INTERNAL_NOTE)
        self.assertEqual(merged["assignee"], "duty")
        self.assertIsNotNone(merged["due_at"])
        cleared = self.store.apply(self.mid, {"note": None}, "tester")
        self.assertIsNone(cleared["note"])
        self.assertEqual(cleared["assignee"], "duty")

    def test_overdue_ids_only_lists_elapsed_deadlines(self):
        other = _insert(self.repo, "evt-p13-store-2")
        self.store.apply(self.mid, {"due_at": parse_due_at(_past())}, "tester")
        self.store.apply(other, {"due_at": parse_due_at(_future())}, "tester")
        self.assertEqual(self.store.overdue_ids(), {self.mid})

    def test_decorate_adds_four_fields_and_keeps_original(self):
        self.store.apply(self.mid, {"due_at": parse_due_at(_past()), "assignee": "duty"}, "tester")
        item = {"message_id": self.mid, "platform": "dingtalk", "title": "标题",
                "status": "pending", "occurred_at": "2026-12-19T00:00:00+00:00"}
        decorated = self.store.decorate([item])[0]
        self.assertTrue(decorated["overdue"])
        self.assertEqual(decorated["assignee"], "duty")
        self.assertIsNone(decorated["note"])
        for key, value in item.items():
            self.assertEqual(decorated[key], value)
        self.assertEqual(item.get("overdue"), None, "不得改写入参")

    def test_missing_extension_defaults_to_empty_and_not_overdue(self):
        decorated = self.store.decorate([{"message_id": self.mid, "status": "pending"}])[0]
        self.assertEqual(decorated["due_at"], None)
        self.assertEqual(decorated["assignee"], None)
        self.assertEqual(decorated["note"], None)
        self.assertFalse(decorated["overdue"])

    def test_clear_all_removes_every_extension(self):
        self.store.apply(self.mid, {"note": INTERNAL_NOTE}, "tester")
        self.assertEqual(self.store.clear_all(), 1)
        self.assertEqual(self.store.get(self.mid)["note"], None)
        self.assertEqual(self.store.overdue_ids(), set())

    def test_module_never_touches_messages_table(self):
        text = read(MODULE)
        self.assertIn("todo_extensions", text)
        self.assertNotIn("UPDATE messages", text)
        self.assertNotIn("INSERT INTO messages", text)
        self.assertNotIn("update_status", text)


@unittest.skipUnless(HAS_WEB_FRAMEWORK, "需要 fastapi/httpx 才能跑 HTTP 用例")
class TodoHttpTests(unittest.TestCase):
    def setUp(self):
        from src.runtime.app import create_app
        from src.runtime.hub import EventHub

        self.repo = RuntimeRepo(":memory:")
        self.addCleanup(self.repo.store.close)
        self.env = patch.dict(os.environ, {
            "UM_ADMIN_USERNAME": ADMIN_USER, "UM_ADMIN_PASSWORD": ADMIN_PASSWORD,
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        self.outbox = RecordingOutbox()
        self.app = create_app(self.repo, EventHub(), outbox=self.outbox, adapters={})
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)
        login = self.client.post("/api/v1/auth/login", json={
            "username": ADMIN_USER, "password": ADMIN_PASSWORD,
        })
        self.assertEqual(login.status_code, 200, login.text)
        self.mid = _insert(self.repo, "evt-p13-http-1")

    def _patch(self, mid=None, **fields):
        return self.client.patch(f"/api/v1/todos/{mid or self.mid}", json=fields)

    def _items(self, **params):
        response = self.client.get("/api/v1/todos", params=params)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["items"]

    def test_list_todos_carries_extension_fields(self):
        self.assertEqual(self._patch(due_at=_past(), assignee=ADMIN_USER, note=INTERNAL_NOTE).status_code, 200)
        item = self._items()[0]
        self.assertEqual(item["assignee"], ADMIN_USER)
        self.assertEqual(item["note"], INTERNAL_NOTE)
        self.assertTrue(item["overdue"])
        self.assertTrue(item["due_at"].endswith("+00:00"))

    def test_patch_does_not_change_message_status_or_version(self):
        before = self.repo.get_message(self.mid)
        history_before = len(self.repo.store.history(self.mid))
        self.assertEqual(self._patch(due_at=_past(), note=INTERNAL_NOTE).status_code, 200)
        after = self.repo.get_message(self.mid)
        self.assertEqual((after["status"], after["version"]), (before["status"], before["version"]))
        self.assertEqual(len(self.repo.store.history(self.mid)), history_before,
                         "待办字段更新不得写状态流转历史")

    def test_overdue_filter_applies_before_limit(self):
        second = _insert(self.repo, "evt-p13-http-2")
        third = _insert(self.repo, "evt-p13-http-3")
        self._patch(second, due_at=_past())
        self._patch(third, due_at=_future())
        # 最新一条未超期：若先按 limit 截断再过滤就会漏掉真正超期的那条。
        self.assertEqual([i["message_id"] for i in self._items(overdue="true", limit=1)], [second])
        self.assertEqual([i["message_id"] for i in self._items(overdue="true")], [second])
        self.assertEqual(len(self._items()), 3)

    def test_processed_todo_is_no_longer_overdue(self):
        self._patch(due_at=_past())
        self.assertEqual([i["message_id"] for i in self._items(overdue="true")], [self.mid])
        _advance(self.repo, self.mid, "displayed", "processed")
        self.assertEqual(self._items(overdue="true"), [])
        item = [i for i in self._items() if i["message_id"] == self.mid][0]
        self.assertFalse(item["overdue"])
        self.assertIsNotNone(item["due_at"], "已处理仍保留截止时间供追溯")

    def test_assignee_must_be_an_enabled_account(self):
        created = self.client.post("/api/v1/users", json={
            "username": AGENT_USER, "password": AGENT_PASSWORD, "role": "agent",
        })
        self.assertEqual(created.status_code, 201, created.text)
        self.assertEqual(self._patch(assignee=AGENT_USER).status_code, 200)
        user_id = created.json()["user_id"]
        self.assertEqual(self.client.patch(f"/api/v1/users/{user_id}", json={"active": False}).status_code, 200)
        self.assertEqual(self._patch(assignee=AGENT_USER).status_code, 422)
        self.assertEqual(self._patch(assignee="ghost-user").status_code, 422)
        self.assertEqual(self._patch(assignee=None).status_code, 200)

    def test_invalid_payloads_are_rejected(self):
        for fields in ({"due_at": "2027-01-10T18:00"}, {"status": "processed"}, {},
                       {"note": "x" * (MAX_NOTE_LEN + 1)}):
            self.assertEqual(self._patch(**fields).status_code, 422, fields)
        self.assertEqual(self._patch(999999, note="x").status_code, 404)

    def test_non_todo_message_cannot_take_todo_fields(self):
        # received 尚未入库为 stored/displayed，todo_status 映射为 None，不是待办。
        payload = schema.sample_inbound("feishu", "evt-p13-http-raw")
        raw = self.repo.store.insert_inbound(payload)["message_id"]
        self.assertEqual(self.repo.get_message(raw)["status"], "received")
        response = self._patch(raw, note="x")
        self.assertEqual(response.status_code, 422)
        self.assertIn("不是待办", response.json()["message"])

    def test_endpoints_require_authentication(self):
        anonymous = TestClient(self.app)
        self.addCleanup(anonymous.close)
        self.assertEqual(anonymous.get("/api/v1/todos").status_code, 401)
        self.assertEqual(anonymous.patch(f"/api/v1/todos/{self.mid}", json={"note": "x"}).status_code, 401)

    def test_internal_note_never_enters_outbox_payload(self):
        self._patch(note=INTERNAL_NOTE, due_at=_past())
        response = self.client.post(f"/api/v1/messages/{self.mid}/reply", json={
            "text": "已收到，正在处理", "client_request_id": "p13-reply-0001",
        })
        self.assertEqual(response.status_code, 202, response.text)
        payload = self.repo.latest_outbox(self.mid)
        self.assertIsNotNone(payload)
        self.assertNotIn(INTERNAL_NOTE, json.dumps(payload, ensure_ascii=False))
        self.assertNotIn("todo_extensions", json.dumps(payload, ensure_ascii=False))
        detail = self.client.get(f"/api/v1/messages/{self.mid}").json()
        self.assertNotIn(INTERNAL_NOTE, json.dumps(detail, ensure_ascii=False))

    def test_update_writes_audit_without_message_body(self):
        self._patch(note=INTERNAL_NOTE)
        entries = self.client.get("/api/v1/audit", params={"action": "todo.update"}).json()["items"]
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["actor"], ADMIN_USER)
        self.assertEqual(entries[0]["object_id"], str(self.mid))
        self.assertEqual(entries[0]["result"], "ok")
        self.assertNotIn(INTERNAL_NOTE, json.dumps(entries, ensure_ascii=False))

    def test_stats_exposes_todo_due_alongside_pending_process(self):
        self._patch(due_at=_past())
        stats = self.client.get("/api/v1/stats").json()
        due = _todo_due(stats)
        self.assertEqual([item["message_id"] for item in due], [self.mid])
        self.assertEqual(set(due[0]), {"message_id", "platform", "status", "kind", "reason"})
        kinds = [item["kind"] for item in stats["suggestions"] if item["message_id"] == self.mid]
        self.assertEqual(sorted(kinds), sorted(["pending_process", TODO_DUE_SUGGESTION_KIND]))

    def test_stats_without_deadline_has_no_todo_due(self):
        self.assertEqual(_todo_due(self.client.get("/api/v1/stats").json()), [])
        self._patch(due_at=_future())
        self.assertEqual(_todo_due(self.client.get("/api/v1/stats").json()), [])

    def test_stats_read_does_not_change_status_or_version(self):
        self._patch(due_at=_past())
        before = self.repo.get_message(self.mid)
        self.client.get("/api/v1/stats")
        after = self.repo.get_message(self.mid)
        self.assertEqual((after["status"], after["version"]), (before["status"], before["version"]))

    def test_processed_todo_drops_out_of_reminder_source(self):
        self._patch(due_at=_past())
        self.assertEqual(len(_todo_due(self.client.get("/api/v1/stats").json())), 1)
        _advance(self.repo, self.mid, "displayed", "processed")
        self.assertEqual(_todo_due(self.client.get("/api/v1/stats").json()), [],
                         "已处理待办不得继续产生到期提醒")

    def test_overdue_filter_keeps_summary_as_full_population(self):
        second = _insert(self.repo, "evt-p13-http-sum")
        self._patch(second, due_at=_past())
        payload = self.client.get("/api/v1/todos", params={"overdue": "true"}).json()
        self.assertEqual(len(payload["items"]), 1)
        # 与 status 筛选同口径：summary 始终是全量统计，不随 items 筛选缩小。
        self.assertEqual(payload["summary"]["total"], 2)
        plain = self.client.get("/api/v1/todos", params={"status": "pending"}).json()
        self.assertEqual(payload["summary"], plain["summary"])


class ContractAndWiringTests(unittest.TestCase):
    def test_contract_registers_patch_route_and_schemas(self):
        contract = json.loads(read(CONTRACT))
        operation = contract["paths"]["/api/v1/todos/{messageId}"]["patch"]
        self.assertEqual(operation["operationId"], "updateTodo")
        self.assertEqual(set(operation["responses"]), {"200", "401", "404", "422"})
        schemas = contract["components"]["schemas"]
        self.assertEqual(set(schemas["TodoPatchRequest"]["properties"]), set(TODO_PATCH_FIELDS))
        self.assertFalse(schemas["TodoPatchRequest"]["additionalProperties"])
        self.assertEqual(set(schemas["TodoExtension"]["required"]),
                         {"message_id", *TODO_PATCH_FIELDS})

    def test_contract_registers_overdue_filter_and_item_fields(self):
        contract = json.loads(read(CONTRACT))
        params = {p["name"]: p for p in contract["paths"]["/api/v1/todos"]["get"]["parameters"]}
        self.assertEqual(params["overdue"]["schema"]["type"], "boolean")
        properties = contract["components"]["schemas"]["TodoItem"]["properties"]
        for field in (*TODO_PATCH_FIELDS, "overdue"):
            self.assertIn(field, properties)
        self.assertEqual(properties["overdue"]["type"], "boolean")
        self.assertIn(TODO_DUE_SUGGESTION_KIND,
                      contract["components"]["schemas"]["SuggestionItem"]["properties"]["kind"]["enum"])
        self.assertIn("todo.update",
                      contract["components"]["schemas"]["AuditLogEntry"]["properties"]["action"]["enum"])

    def test_message_contract_is_untouched(self):
        contract = json.loads(read(CONTRACT))
        properties = contract["components"]["schemas"]["UnifiedMessageBase"]["properties"]
        for field in (*TODO_PATCH_FIELDS, "overdue"):
            self.assertNotIn(field, properties)

    def test_backend_wires_side_table_route_and_audit(self):
        text = read(APP_PY)
        self.assertIn('@app.patch("/api/v1/todos/{message_id}")', text)
        self.assertIn("repo.todo_ext.apply(", text)
        self.assertIn("ACTION_TODO_UPDATE", text)
        self.assertIn("overdue=overdue", text)
        self.assertIn("已启用的账号用户名", text)

    def test_frontend_wires_client_view_and_reminder_source(self):
        client = read(CLIENT)
        self.assertIn('todo: "/api/v1/todos/{messageId}"', client)
        self.assertIn("updateTodo:", client)
        routes = set(re.findall(r"['\"](/api/v1/[^'\"]+)['\"]", client))
        self.assertFalse(routes - set(json.loads(read(CONTRACT))["paths"]))
        view = read(TODO_VIEW)
        for token in ("assignee", "内部备注", "datetime-local", "updateTodo",
                      'key: "overdue"', "todo.overdue", "不会随回复发往平台"):
            self.assertIn(token, view)
        app = read(APP_VUE)
        self.assertIn(':client="client"', app)
        self.assertIn('type: "todo.due"', app)

    def test_overdue_tab_is_server_backed_not_page_local(self):
        app = read(APP_VUE)
        self.assertIn('client.listTodos("?overdue=true")', app)
        self.assertIn(':overdue-todos="todoOverdue"', app)
        view = read(TODO_VIEW)
        self.assertIn("overdueTodos:", view)
        self.assertIn("overdue: props.overdueTodos.length", view)
        self.assertIn('if (filter.value === "overdue") return props.overdueTodos;', view)

    def test_validation_message_from_server_reaches_the_form(self):
        client = read(CLIENT)
        self.assertIn("(await response.json()).message", client)
        self.assertIn("detail || `请求失败 ${response.status}`", client)
        view = read(TODO_VIEW)
        self.assertIn('error.value = exc.message || "保存失败"', view)

    def test_both_reminder_channels_share_the_server_suggestion(self):
        center = read(CENTER)
        self.assertIn('export const TODO_DUE_SUGGESTION_KIND = "todo_due";', center)
        self.assertIn("item.kind === TODO_DUE_SUGGESTION_KIND", center)
        self.assertIn("key: `todo_due:${item.message_id}`", center)
        desktop = read(DESKTOP)
        self.assertIn('"todo.due": "todo_due"', desktop)
        self.assertIn('"todo_due": "待办超期"', desktop)
        self.assertIn('"todo_due": true', desktop)


class FrontendLogicTests(unittest.TestCase):
    """前端纯逻辑离线单测：待办超期与回执超期同分类不同 key，重复统计不重复提醒。"""

    def test_node_logic_tests_pass(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("未安装 node，跳过前端纯逻辑 node --test")
        targets = [ROOT / "web" / "src" / "notify" / "center.test.js",
                   ROOT / "web" / "src" / "notify" / "desktop.test.js",
                   ROOT / "web" / "src" / "settings" / "center.test.js"]
        proc = subprocess.run([node, "--test", *[str(path) for path in targets]], cwd=ROOT,
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=180)
        output = proc.stdout + proc.stderr
        self.assertEqual(proc.returncode, 0, output[-1500:])
        self.assertRegex(output, r"fail 0")

    def test_node_tests_cover_todo_due_dedupe_and_prefs(self):
        center = read(ROOT / "web" / "src" / "notify" / "center.test.js")
        self.assertIn("todo_due:7", center)
        self.assertIn("syncStats 返回本次新增条目", center)
        desktop = read(ROOT / "web" / "src" / "notify" / "desktop.test.js")
        self.assertIn("待办超期提醒可配置且权限拒绝时降级", desktop)
        settings = read(ROOT / "web" / "src" / "settings" / "center.test.js")
        self.assertIn("todo_due", settings)


MYSQL_URL = os.environ.get("UM_TEST_MYSQL_URL", "").strip()


@unittest.skipUnless(MYSQL_URL, "未设置 UM_TEST_MYSQL_URL，跳过真实 MySQL 方言对照")
class MySQLTodoExtParityTests(unittest.TestCase):
    """正式运行时是 MySQL：侧表建表、增量 upsert 与超期查询必须与 SQLite 同结果。

    会清空该测试库的 todo_extensions 表，请勿指向正式业务库。
    """

    def setUp(self):
        self.repo = RuntimeRepo(database_url=MYSQL_URL)
        self.addCleanup(self.repo.store.close)
        self.repo.todo_ext.clear_all()

    def test_side_table_upsert_and_overdue_query_match_sqlite(self):
        mid = _insert(self.repo, f"evt-p13-mysql-{datetime.now(timezone.utc).timestamp()}")
        self.repo.todo_ext.apply(mid, {"due_at": parse_due_at(_past()), "note": INTERNAL_NOTE}, "tester")
        merged = self.repo.todo_ext.apply(mid, {"assignee": "duty"}, "tester")
        self.assertEqual(merged["note"], INTERNAL_NOTE)
        self.assertIn(mid, self.repo.todo_ext.overdue_ids())
        decorated = self.repo.todo_ext.decorate([{"message_id": mid, "status": "pending"}])[0]
        self.assertTrue(decorated["overdue"])
        self.assertEqual(decorated["assignee"], "duty")


if __name__ == "__main__":
    unittest.main()