"""PROD-12 自定义回复模板库回归：reply_templates 表、CRUD/停用/排序、占位符与前端下拉接线。

全部离线用例：内存库（+ 可选 UM_TEST_MYSQL_URL 方言对照）+ Mock 装配，不连接真实平台。
验证规则见 .harness/feature_list.json PROD-12；契约增量依据 ADR-0007。
"""

import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.runtime.repo import RuntimeRepo  # noqa: E402
from src.runtime.templates import (  # noqa: E402
    DEFAULT_TEMPLATES,
    TemplateError,
    TemplateNotFound,
    TemplateStore,
    render_template,
)

try:
    from fastapi.testclient import TestClient
except ImportError:
    TestClient = None

HAS_WEB_FRAMEWORK = TestClient is not None
ROOT = Path(__file__).resolve().parents[1]
ADMIN_USER = "p12-admin"
ADMIN_PASSWORD = "admin-pass-12"


class TemplateStoreUnitTests(unittest.TestCase):
    def setUp(self):
        self.repo = RuntimeRepo(":memory:")
        self.addCleanup(self.repo.store.close)
        self.templates = TemplateStore(self.repo.store.conn, lock=self.repo.lock)

    def test_schema_seeds_three_default_templates_in_order(self):
        items = self.templates.list_templates()
        self.assertEqual([item["title"] for item in items], ["已收到", "处理中", "已完成"])
        self.assertEqual([item["position"] for item in items], [0, 1, 2])
        self.assertTrue(all(item["active"] for item in items))
        self.assertIn("{sender}", items[0]["body"])
        self.assertIn("{message_id}", items[1]["body"])
        self.assertEqual(len(DEFAULT_TEMPLATES), 3)

    def test_seeding_is_idempotent_and_respects_existing_rows(self):
        TemplateStore(self.repo.store.conn, lock=self.repo.lock)
        TemplateStore(self.repo.store.conn, lock=self.repo.lock)
        self.assertEqual(len(self.templates.list_templates()), 3)
        first = self.templates.list_templates()[0]
        self.templates.update_template(first["id"], active=False)
        TemplateStore(self.repo.store.conn, lock=self.repo.lock)
        self.assertEqual(len(self.templates.list_templates()), 3)
        self.assertFalse(self.templates.list_templates()[0]["active"])

    def test_create_appends_position_and_returns_public_fields(self):
        created = self.templates.create_template("新模板", "您好 {sender}，已收到 #{message_id}")
        self.assertEqual(created["title"], "新模板")
        self.assertEqual(created["position"], 3)
        self.assertIs(created["active"], True)
        self.assertEqual(
            set(created), {"id", "title", "body", "position", "active", "created_at", "updated_at"}
        )
        self.assertEqual([item["id"] for item in self.templates.list_templates()][-1], created["id"])

    def test_create_accepts_explicit_position_and_inactive(self):
        created = self.templates.create_template("置顶", "置顶模板", position=0, active=False)
        self.assertEqual(created["position"], 0)
        self.assertIs(created["active"], False)

    def test_create_validates_title_body_position_and_active(self):
        for kwargs in (
            {"title": "", "body": "正文"},
            {"title": "x" * 25, "body": "正文"},
            {"title": "标题", "body": "   "},
            {"title": "标题", "body": "x" * 501},
            {"title": "标题", "body": "正文", "position": -1},
            {"title": "标题", "body": "正文", "position": "0"},
            {"title": "标题", "body": "正文", "position": True},
            {"title": "标题", "body": "正文", "active": "yes"},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(TemplateError):
                    self.templates.create_template(**kwargs)
        self.assertEqual(len(self.templates.list_templates()), 3)

    def test_update_edits_title_body_position_and_active(self):
        target = self.templates.list_templates()[0]
        updated = self.templates.update_template(
            target["id"], title="已收到（新）", body="收到 {sender}", position=9, active=False
        )
        self.assertEqual(updated["title"], "已收到（新）")
        self.assertEqual(updated["body"], "收到 {sender}")
        self.assertEqual(updated["position"], 9)
        self.assertIs(updated["active"], False)
        self.assertGreaterEqual(updated["updated_at"], target["updated_at"])

    def test_update_unknown_template_and_validation(self):
        with self.assertRaises(TemplateNotFound):
            self.templates.update_template(999999, title="x")
        target = self.templates.list_templates()[0]
        for kwargs in ({}, {"title": ""}, {"body": " "}, {"position": -2}, {"active": 1}):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(TemplateError):
                    self.templates.update_template(target["id"], **kwargs)

    def test_reorder_sets_positions_and_returns_ordered_list(self):
        ids = [item["id"] for item in self.templates.list_templates()]
        reordered = self.templates.reorder([ids[2], ids[0], ids[1]])
        self.assertEqual([item["id"] for item in reordered], [ids[2], ids[0], ids[1]])
        self.assertEqual([item["position"] for item in reordered], [0, 1, 2])
        self.assertEqual([item["id"] for item in self.templates.list_templates()], [ids[2], ids[0], ids[1]])

    def test_reorder_rejects_invalid_permutations(self):
        ids = [item["id"] for item in self.templates.list_templates()]
        for bad in (
            ids[:2], ids + [999999], [ids[0], ids[0], ids[1]], "not-a-list", None,
            ids[:2] + [str(ids[2])], ids[:2] + [True],
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(TemplateError):
                    self.templates.reorder(bad)
        self.assertEqual([item["id"] for item in self.templates.list_templates()], ids)

    def test_render_template_replaces_known_placeholders(self):
        self.assertEqual(
            render_template("已收到，{sender}，问题 #{message_id}", sender="张三", message_id=42),
            "已收到，张三，问题 #42",
        )
        self.assertEqual(render_template("{messageId}", sender="", message_id=7), "7")
        self.assertEqual(render_template("未知 {foo} 与 {sender}", sender="李四"), "未知 {foo} 与 李四")
        self.assertEqual(render_template("缺省 [{sender}][{message_id}]"), "缺省 [][]")
        self.assertEqual(render_template(None, sender="x"), "")

    def test_only_soft_delete_no_hard_delete_and_inactive_rows_remain_listed(self):
        target = self.templates.list_templates()[1]
        self.templates.update_template(target["id"], active=False)
        listed = self.templates.list_templates()
        self.assertEqual(len(listed), 3, "停用是软删：行仍保留供管理端查看")
        self.assertEqual([item["active"] for item in listed], [True, False, True])
        self.assertFalse(hasattr(self.templates, "delete_template"))
        source = (ROOT / "src" / "runtime" / "templates.py").read_text(encoding="utf-8")
        self.assertNotIn("DELETE FROM reply_templates", source)
        self.assertIn("active", source)


@unittest.skipUnless(HAS_WEB_FRAMEWORK, "需要 fastapi/httpx 才能跑 HTTP 用例")
class TemplateHttpTests(unittest.TestCase):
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
        self.app = create_app(self.repo, EventHub(), outbox=None, adapters={})
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)
        login = self.client.post("/api/v1/auth/login", json={
            "username": ADMIN_USER, "password": ADMIN_PASSWORD,
        })
        self.assertEqual(login.status_code, 200, login.text)

    def _new_client(self):
        client = TestClient(self.app)
        self.addCleanup(client.close)
        return client

    def _agent_client(self, username="p12-agent", password="agent-pass-12"):
        created = self.client.post("/api/v1/users", json={"username": username, "password": password})
        self.assertEqual(created.status_code, 201, created.text)
        agent = self._new_client()
        login = agent.post("/api/v1/auth/login", json={"username": username, "password": password})
        self.assertEqual(login.status_code, 200, login.text)
        return agent

    def _items(self):
        response = self.client.get("/api/v1/reply-templates")
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["items"]

    def test_list_returns_seeded_templates_for_logged_in_users(self):
        response = self.client.get("/api/v1/reply-templates")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["total"], 3)
        self.assertEqual([item["title"] for item in body["items"]], ["已收到", "处理中", "已完成"])
        agent = self._agent_client()
        self.assertEqual(agent.get("/api/v1/reply-templates").status_code, 200)
        anonymous = self._new_client()
        self.assertEqual(anonymous.get("/api/v1/reply-templates").status_code, 401)

    def test_admin_can_create_template(self):
        response = self.client.post("/api/v1/reply-templates", json={
            "title": "催办", "body": "{sender} 您好，问题 #{message_id} 正在加急处理。",
        })
        self.assertEqual(response.status_code, 201, response.text)
        created = response.json()
        self.assertEqual(created["position"], 3)
        self.assertEqual(len(self._items()), 4)
        self.assertEqual(self._items()[-1]["title"], "催办")

    def test_create_validation_and_unknown_fields(self):
        for payload in (
            {"title": "x", "body": "正文", "unknown": 1},
            {"title": "", "body": "正文"},
            {"title": "标题", "body": ""},
            {"title": "标题", "body": "正文", "position": -1},
            {"title": "标题", "body": "正文", "active": "yes"},
            {"title": "标题"},
            {},
        ):
            with self.subTest(payload=payload):
                response = self.client.post("/api/v1/reply-templates", json=payload)
                self.assertEqual(response.status_code, 422, response.text)
                self.assertEqual(response.json()["code"], "validation_error")

    def test_agent_cannot_create_edit_disable_or_reorder_templates(self):
        agent = self._agent_client()
        ids = [item["id"] for item in self._items()]
        calls = (
            ("POST", "/api/v1/reply-templates", {"title": "越权", "body": "正文"}),
            ("PATCH", f"/api/v1/reply-templates/{ids[0]}", {"title": "越权"}),
            ("PATCH", f"/api/v1/reply-templates/{ids[0]}", {"active": False}),
            ("PUT", "/api/v1/reply-templates/order", {"ids": list(reversed(ids))}),
        )
        for method, path, body in calls:
            with self.subTest(method=method, path=path, body=body):
                response = agent.request(method, path, json=body)
                self.assertEqual(response.status_code, 403, response.text)
                self.assertEqual(response.json()["code"], "forbidden")
        self.assertEqual([item["title"] for item in self._items()], ["已收到", "处理中", "已完成"])

    def test_admin_can_edit_disable_and_reenable_template(self):
        target = self._items()[0]
        edited = self.client.patch(f"/api/v1/reply-templates/{target['id']}", json={
            "title": "已收到（改）", "body": "收到，{sender}，马上处理 #{message_id}",
        })
        self.assertEqual(edited.status_code, 200, edited.text)
        self.assertEqual(edited.json()["title"], "已收到（改）")
        disabled = self.client.patch(f"/api/v1/reply-templates/{target['id']}", json={"active": False})
        self.assertEqual(disabled.status_code, 200)
        self.assertIs(disabled.json()["active"], False)
        listed = self._items()
        self.assertEqual(listed[0]["title"], "已收到（改）")
        self.assertIs(listed[0]["active"], False)
        enabled = self.client.patch(f"/api/v1/reply-templates/{target['id']}", json={"active": True})
        self.assertEqual(enabled.status_code, 200)
        self.assertIs(enabled.json()["active"], True)

    def test_patch_not_found_and_validation(self):
        missing = self.client.patch("/api/v1/reply-templates/999999", json={"title": "x"})
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(missing.json()["code"], "not_found")
        target = self._items()[0]
        for payload in (
            {}, {"title": ""}, {"body": " "}, {"position": -1}, {"active": "no"},
            {"unknown": 1}, {"title": "x" * 25},
        ):
            with self.subTest(payload=payload):
                response = self.client.patch(f"/api/v1/reply-templates/{target['id']}", json=payload)
                self.assertEqual(response.status_code, 422, response.text)
                self.assertEqual(response.json()["code"], "validation_error")

    def test_admin_can_reorder_templates(self):
        ids = [item["id"] for item in self._items()]
        response = self.client.put("/api/v1/reply-templates/order", json={"ids": [ids[2], ids[0], ids[1]]})
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual([item["id"] for item in body["items"]], [ids[2], ids[0], ids[1]])
        self.assertEqual([item["position"] for item in body["items"]], [0, 1, 2])
        self.assertEqual([item["id"] for item in self._items()], [ids[2], ids[0], ids[1]])

    def test_reorder_validation(self):
        ids = [item["id"] for item in self._items()]
        for payload in (
            {"ids": ids[:2]},
            {"ids": ids + [999999]},
            {"ids": [ids[0], ids[0], ids[1]]},
            {"ids": "bad"},
            {"ids": ids, "extra": 1},
            {},
        ):
            with self.subTest(payload=payload):
                response = self.client.put("/api/v1/reply-templates/order", json=payload)
                self.assertEqual(response.status_code, 422, response.text)
                self.assertEqual(response.json()["code"], "validation_error")

    def test_non_object_bodies_return_422(self):
        for content in (b'"x"', b"[1]", b"42", b"null"):
            with self.subTest(content=content):
                response = self.client.post(
                    "/api/v1/reply-templates", content=content,
                    headers={"Content-Type": "application/json"},
                )
                self.assertEqual(response.status_code, 422)
        response = self.client.patch(
            "/api/v1/reply-templates/1", content=b"[]", headers={"Content-Type": "application/json"}
        )
        self.assertEqual(response.status_code, 422)

    def test_template_changes_are_audited(self):
        created = self.client.post("/api/v1/reply-templates", json={"title": "审计模板", "body": "正文"})
        self.assertEqual(created.status_code, 201)
        tid = created.json()["id"]
        self.assertEqual(self.client.patch(
            f"/api/v1/reply-templates/{tid}", json={"active": False}).status_code, 200)
        ids = [item["id"] for item in self._items()]
        self.assertEqual(self.client.put(
            "/api/v1/reply-templates/order", json={"ids": list(reversed(ids))}).status_code, 200)
        for action, expected in (
            ("template.create", "created"), ("template.update", "updated"), ("template.reorder", "ok")
        ):
            page = self.client.get("/api/v1/audit", params={"action": action}).json()
            self.assertEqual(page["total"], 1, action)
            self.assertEqual(page["items"][0]["result"], expected)
            self.assertEqual(page["items"][0]["actor"], ADMIN_USER)


class TemplateContractAndFrontendTests(unittest.TestCase):
    def setUp(self):
        self.spec = json.loads((ROOT / "contracts" / "openapi.json").read_text(encoding="utf-8"))
        self.client_js = (ROOT / "web" / "src" / "api" / "client.js").read_text(encoding="utf-8")
        self.reply_vue = (
            ROOT / "web" / "src" / "components" / "ConversationReply.vue"
        ).read_text(encoding="utf-8")
        self.app_source = (ROOT / "src" / "runtime" / "app.py").read_text(encoding="utf-8")
        self.templates_source = (ROOT / "src" / "runtime" / "templates.py").read_text(encoding="utf-8")

    def test_openapi_declares_template_routes_and_schemas(self):
        paths = self.spec["paths"]
        for path in ("/api/v1/reply-templates", "/api/v1/reply-templates/order",
                     "/api/v1/reply-templates/{templateId}"):
            self.assertIn(path, paths)
        self.assertIn("get", paths["/api/v1/reply-templates"])
        self.assertIn("post", paths["/api/v1/reply-templates"])
        self.assertIn("put", paths["/api/v1/reply-templates/order"])
        self.assertIn("patch", paths["/api/v1/reply-templates/{templateId}"])
        self.assertIn("403", paths["/api/v1/reply-templates"]["post"]["responses"])
        self.assertIn("403", paths["/api/v1/reply-templates/order"]["put"]["responses"])
        self.assertIn("403", paths["/api/v1/reply-templates/{templateId}"]["patch"]["responses"])
        schemas = self.spec["components"]["schemas"]
        for name in ("ReplyTemplate", "ReplyTemplateList", "ReplyTemplateCreateRequest",
                     "ReplyTemplateUpdateRequest", "ReplyTemplateOrderRequest"):
            self.assertIn(name, schemas)
        self.assertIn("Templates", [tag["name"] for tag in self.spec["tags"]])

    def test_template_audit_actions_registered_in_openapi_enum(self):
        enum = self.spec["components"]["schemas"]["AuditLogEntry"]["properties"]["action"]["enum"]
        for action in ("template.create", "template.update", "template.reorder"):
            self.assertIn(action, enum)

    def test_client_exposes_template_methods_and_routes_are_in_contract(self):
        for method in ("listTemplates", "createTemplate", "updateTemplate", "reorderTemplates"):
            self.assertIn(method, self.client_js)
        import re
        routes = set(re.findall(r"['\"](/api/v1/[^'\"]+)['\"]", self.client_js))
        for route in routes:
            self.assertIn(route, self.spec["paths"], f"client 路由未登记契约: {route}")
        self.assertIn("/api/v1/reply-templates", routes)

    def test_reply_box_uses_server_templates_and_placeholder_rendering(self):
        self.assertIn("listTemplates", self.reply_vue)
        self.assertIn("renderTemplate", self.reply_vue)
        self.assertIn("<select", self.reply_vue)
        self.assertIn("activeTemplates", self.reply_vue)
        self.assertNotIn("TEMPLATE_LABELS", self.reply_vue, "前端硬编码短标签已移除")
        self.assertNotIn("已收到，正在核实处理中，稍后回复您。", self.reply_vue, "前端硬编码模板已移除")
        helper = (ROOT / "web" / "src" / "reply" / "templates.js").read_text(encoding="utf-8")
        for token in ("{sender}", "{message_id}", "{messageId}", "renderTemplate", "activeTemplates"):
            self.assertIn(token, helper)

    def test_app_wires_template_store_and_routes(self):
        self.assertIn("TemplateStore(", self.app_source)
        self.assertIn("/api/v1/reply-templates/order", self.app_source)
        self.assertIn("templates.reorder(", self.app_source)
        self.assertIn("reply_templates", self.templates_source)
        self.assertIn("render_template", self.templates_source)

    def test_node_helper_tests_pass(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("未安装 node，跳过前端纯逻辑 node --test")
        proc = subprocess.run(
            [node, "--test", str(ROOT / "web" / "src" / "reply" / "templates.test.js")],
            cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
        self.assertEqual(proc.returncode, 0, (proc.stdout + proc.stderr)[-1500:])


MYSQL_URL = os.environ.get("UM_TEST_MYSQL_URL", "").strip()


@unittest.skipUnless(MYSQL_URL, "未设置 UM_TEST_MYSQL_URL，跳过真实 MySQL 方言对照")
class MySQLTemplateParityTests(unittest.TestCase):
    """正式运行时是 MySQL：reply_templates 建表/种子/CRUD/排序必须与 SQLite 同结果。

    会清空该测试库的 reply_templates 表，请勿指向正式业务库。
    """

    def setUp(self):
        from src.core.db import Database

        admin = Database(database_url=MYSQL_URL)
        admin.execute("DROP TABLE IF EXISTS reply_templates")
        admin.close()
        self.repo = RuntimeRepo(database_url=MYSQL_URL)
        self.addCleanup(self.repo.store.close)
        self.assertTrue(self.repo.store.conn.is_mysql)
        self.templates = TemplateStore(self.repo.store.conn, lock=self.repo.lock)

    def test_mysql_template_seed_crud_and_reorder(self):
        items = self.templates.list_templates()
        self.assertEqual([t["title"] for t in items], ["已收到", "处理中", "已完成"])
        created = self.templates.create_template("MySQL 模板", "你好 {sender} #{message_id}")
        self.assertEqual(created["position"], 3)
        self.templates.update_template(created["id"], title="MySQL 模板2", active=False)
        self.assertFalse(self.templates.get_template(created["id"])["active"])
        ids = [t["id"] for t in self.templates.list_templates()]
        reordered = self.templates.reorder(list(reversed(ids)))
        self.assertEqual([t["id"] for t in reordered], list(reversed(ids)))
        self.assertEqual(self.templates.list_templates()[0]["title"], "MySQL 模板2")


if __name__ == "__main__":
    unittest.main()
