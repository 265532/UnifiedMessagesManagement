"""PROD-10 操作审计日志回归：追加式 audit_log、五要素、admin-only 查询与动作/日期过滤。

全部离线用例：内存库（+ 可选 UM_TEST_MYSQL_URL 方言对照）+ Mock 装配，不连接真实平台。
验证规则见 .harness/feature_list.json PROD-10；契约增量依据 ADR-0007。
"""

import json
import os
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.core import schema  # noqa: E402
from src.runtime.audit import (  # noqa: E402
    ACTION_AI_ACTIVE,
    ACTION_LOGIN,
    ACTION_LOGOUT,
    ACTION_MESSAGE_CONFIRM,
    ACTION_MESSAGE_PROCESS,
    ACTION_MESSAGE_REPLY,
    ACTION_MESSAGE_RETRY,
    ACTION_USER_CREATE,
    ACTION_USER_UPDATE,
    ACTIONS,
    AuditError,
    AuditLog,
)
from src.runtime.repo import RuntimeRepo  # noqa: E402

try:
    from fastapi.testclient import TestClient
except ImportError:
    TestClient = None

HAS_WEB_FRAMEWORK = TestClient is not None
ROOT = Path(__file__).resolve().parents[1]
ADMIN_USER = "p10-admin"
ADMIN_PASSWORD = "admin-pass-10"


def _insert_stored(repo, event_id, text="审计样本"):
    payload = schema.sample_inbound("dingtalk", event_id)
    payload["content"]["text"] = text
    mid = repo.store.insert_inbound(payload)["message_id"]
    repo.store.update_status(mid, "received", "stored", 0, "ingest", "测试入库")
    return mid


def _advance(repo, mid, *targets):
    message = repo.store.get_message(mid)
    for target in targets:
        message = repo.store.update_status(
            mid, message["status"], target, message["version"], "test", "测试推进"
        )
    return message


class AuditLogUnitTests(unittest.TestCase):
    def setUp(self):
        self.repo = RuntimeRepo(":memory:")
        self.addCleanup(self.repo.store.close)
        self.audit = AuditLog(self.repo.store.conn, lock=self.repo.lock)

    def test_record_persists_five_elements_and_returns_public_entry(self):
        entry = self.audit.record("admin-a", ACTION_LOGIN, object_id=7, result="ok")
        self.assertEqual(
            set(entry), {"id", "occurred_at", "actor", "action", "object_id", "result"}
        )
        self.assertEqual(entry["actor"], "admin-a")
        self.assertEqual(entry["action"], ACTION_LOGIN)
        self.assertEqual(entry["object_id"], "7")
        self.assertEqual(entry["result"], "ok")
        self.assertTrue(entry["occurred_at"])
        row = self.repo.store.conn.execute(
            "SELECT * FROM audit_log WHERE id = ?", (entry["id"],)
        ).fetchone()
        self.assertEqual(row["actor"], "admin-a")

    def test_record_rejects_invalid_action_and_defaults_anonymous_actor(self):
        for bad in ("", "UPPER", "with space", "x", "a" * 60, "a-b"):
            with self.subTest(action=bad):
                with self.assertRaises(AuditError):
                    self.audit.record("admin", bad)
        entry = self.audit.record("", "auth.logout")
        self.assertEqual(entry["actor"], "anonymous")
        entry = self.audit.record(None, "auth.logout", object_id=None)
        self.assertIsNone(entry["object_id"])

    def test_record_clips_oversize_values_to_column_bounds(self):
        entry = self.audit.record("u" * 100, ACTION_AI_ACTIVE, object_id="m" * 100, result="r" * 40)
        self.assertEqual(len(entry["actor"]), 64)
        self.assertEqual(len(entry["object_id"]), 64)
        self.assertEqual(len(entry["result"]), 24)

    def test_list_entries_is_newest_first_with_total_and_offset_paging(self):
        ids = [self.audit.record("admin", ACTION_LOGIN, object_id=i)["id"] for i in range(5)]
        page = self.audit.list_entries(limit=2)
        self.assertEqual(page["total"], 5)
        self.assertEqual([item["id"] for item in page["items"]], [ids[4], ids[3]])
        second = self.audit.list_entries(limit=2, offset=2)
        self.assertEqual([item["id"] for item in second["items"]], [ids[2], ids[1]])
        self.assertEqual(second["total"], 5)
        tail = self.audit.list_entries(limit=10, offset=4)
        self.assertEqual([item["id"] for item in tail["items"]], [ids[0]])

    def test_action_filter_is_exact(self):
        self.audit.record("admin", ACTION_LOGIN)
        self.audit.record("admin", ACTION_USER_CREATE, object_id=2)
        self.audit.record("admin", ACTION_USER_CREATE, object_id=3)
        page = self.audit.list_entries(action=ACTION_USER_CREATE)
        self.assertEqual(page["total"], 2)
        self.assertEqual({item["object_id"] for item in page["items"]}, {"2", "3"})
        self.assertEqual(self.audit.list_entries(action="message")["total"], 0)

    def test_date_range_filter_is_inclusive_and_combines_with_action(self):
        for stamp, action in (
            ("2026-11-19T08:00:00+00:00", ACTION_LOGIN),
            ("2026-11-20T23:59:59+00:00", ACTION_USER_CREATE),
            ("2026-11-21T00:00:00+00:00", ACTION_USER_CREATE),
        ):
            with patch("src.runtime.audit._now_iso", return_value=stamp):
                self.audit.record("admin", action)
        page = self.audit.list_entries(date_from="2026-11-19", date_to="2026-11-20")
        self.assertEqual(page["total"], 2)
        self.assertEqual({item["action"] for item in page["items"]}, {ACTION_LOGIN, ACTION_USER_CREATE})
        only = self.audit.list_entries(
            action=ACTION_USER_CREATE, date_from="2026-11-21", date_to="2026-11-21"
        )
        self.assertEqual(only["total"], 1)
        self.assertEqual(only["items"][0]["action"], ACTION_USER_CREATE)
        self.assertEqual(self.audit.list_entries(date_from="2026-11-22")["total"], 0)
        self.assertEqual(self.audit.list_entries(date_to="2026-11-18")["total"], 0)

    def test_limit_is_clamped(self):
        for i in range(3):
            self.audit.record("admin", ACTION_LOGIN, object_id=i)
        self.assertEqual(len(self.audit.list_entries(limit=0)["items"]), 1)
        self.assertEqual(len(self.audit.list_entries(limit=999)["items"]), 3)
        self.assertEqual(len(self.audit.list_entries(limit=-5)["items"]), 1)

    def test_append_only_surface_has_no_update_or_delete(self):
        source = (ROOT / "src" / "runtime" / "audit.py").read_text(encoding="utf-8")
        self.assertNotIn("UPDATE audit_log", source)
        self.assertNotIn("DELETE FROM audit_log", source)
        self.assertFalse(hasattr(self.audit, "update"))
        self.assertFalse(hasattr(self.audit, "delete"))
        first = self.audit.record("admin", ACTION_LOGIN, object_id=1)
        second = self.audit.record("admin", ACTION_LOGIN, object_id=1)
        self.assertGreater(second["id"], first["id"])
        rows = self.repo.store.conn.execute("SELECT COUNT(*) AS n FROM audit_log").fetchone()["n"]
        self.assertEqual(rows, 2, "同内容也追加新行，不覆盖既有记录")

    def test_audit_rows_store_no_message_body_or_password_material(self):
        self.audit.record("admin", ACTION_MESSAGE_REPLY, object_id=42, result="accepted")
        row = self.repo.store.conn.execute(
            "SELECT occurred_at, actor, action, object_id, result FROM audit_log"
        ).fetchone()
        dumped = json.dumps(dict(row), ensure_ascii=False)
        for forbidden in ("P10-正文", "password", "secret", "cookie"):
            self.assertNotIn(forbidden, dumped)
        self.assertEqual(set(row.keys()), {"occurred_at", "actor", "action", "object_id", "result"})


@unittest.skipUnless(HAS_WEB_FRAMEWORK, "需要 fastapi/httpx 才能跑 HTTP 用例")
class AuditHttpTests(unittest.TestCase):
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

        class _NoopOutbox:
            def send(self, message_id):
                return {"ok": True, "reason": "noop"}

        self.app = create_app(self.repo, EventHub(), outbox=_NoopOutbox(), adapters={})
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)
        self.login_response = self.client.post("/api/v1/auth/login", json={
            "username": ADMIN_USER, "password": ADMIN_PASSWORD,
        })
        self.assertEqual(self.login_response.status_code, 200, self.login_response.text)

    def _audit(self, **params):
        response = self.client.get("/api/v1/audit", params=params)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def _new_client(self):
        client = TestClient(self.app)
        self.addCleanup(client.close)
        return client

    def _agent(self, username="p10-agent", password="agent-pass-10"):
        created = self.client.post("/api/v1/users", json={"username": username, "password": password})
        self.assertEqual(created.status_code, 201, created.text)
        agent = self._new_client()
        login = agent.post("/api/v1/auth/login", json={"username": username, "password": password})
        self.assertEqual(login.status_code, 200, login.text)
        return created.json(), agent

    def test_login_success_and_failure_are_audited(self):
        page = self._audit(action=ACTION_LOGIN)
        self.assertGreaterEqual(page["total"], 1)
        ok_entry = page["items"][0]
        self.assertEqual(ok_entry["actor"], ADMIN_USER)
        self.assertEqual(ok_entry["result"], "ok")
        self.assertEqual(ok_entry["object_id"], str(self.login_response.json()["user_id"]))

        anon = self._new_client()
        failed = anon.post("/api/v1/auth/login", json={"username": "p10-ghost", "password": "wrong-pass-10"})
        self.assertEqual(failed.status_code, 401)
        page = self._audit(action=ACTION_LOGIN)
        self.assertEqual(page["items"][0]["result"], "failed")
        self.assertEqual(page["items"][0]["actor"], "p10-ghost")
        self.assertIsNone(page["items"][0]["object_id"])

    def test_logout_is_audited(self):
        client = self._new_client()
        login = client.post("/api/v1/auth/login", json={"username": ADMIN_USER, "password": ADMIN_PASSWORD})
        self.assertEqual(login.status_code, 200)
        self.assertEqual(client.post("/api/v1/auth/logout").status_code, 200)
        page = self._audit(action=ACTION_LOGOUT)
        self.assertEqual(page["total"], 1)
        self.assertEqual(page["items"][0]["actor"], ADMIN_USER)
        self.assertEqual(page["items"][0]["result"], "ok")

    def test_message_process_reply_retry_confirm_are_audited(self):
        mid = _insert_stored(self.repo, "evt-p10-http-1", text="P10-审计流程正文")
        version = self.client.get(f"/api/v1/messages/{mid}").json()["version"]
        processed = self.client.post(f"/api/v1/messages/{mid}/process", json={"version": version})
        self.assertEqual(processed.status_code, 200, processed.text)
        page = self._audit(action=ACTION_MESSAGE_PROCESS)
        self.assertEqual(page["items"][0]["object_id"], str(mid))
        self.assertEqual(page["items"][0]["result"], "ok")

        request_id = "crid-p10-reply-0001"
        reply = self.client.post(f"/api/v1/messages/{mid}/reply", json={
            "text": "P10-私密回复正文-不入审计", "client_request_id": request_id,
        })
        self.assertEqual(reply.status_code, 202, reply.text)
        page = self._audit(action=ACTION_MESSAGE_REPLY)
        self.assertEqual(page["items"][0]["object_id"], str(mid))
        self.assertEqual(page["items"][0]["result"], "accepted")

        message = self.repo.store.get_message(mid)
        _advance(self.repo, mid, "replied")
        confirmed = self.client.post(f"/api/v1/messages/{mid}/confirm", json={
            "receipt": {"ok": True, "client_request_id": request_id},
        })
        self.assertEqual(confirmed.status_code, 200, confirmed.text)
        page = self._audit(action=ACTION_MESSAGE_CONFIRM)
        self.assertEqual(page["items"][0]["object_id"], str(mid))
        self.assertEqual(page["items"][0]["result"], "confirmed")

        retry_mid = _insert_stored(self.repo, "evt-p10-http-2", text="P10-重试样本")
        _advance(self.repo, retry_mid, "displayed", "processed", "replying", "send_failed")
        retried = self.client.post(f"/api/v1/messages/{retry_mid}/retry")
        self.assertEqual(retried.status_code, 202, retried.text)
        page = self._audit(action=ACTION_MESSAGE_RETRY)
        self.assertEqual(page["items"][0]["object_id"], str(retry_mid))
        self.assertEqual(page["items"][0]["result"], "accepted")
        self.assertEqual(message["status"], "replying")

    def test_ai_switch_and_user_changes_are_audited(self):
        switched = self.client.put("/api/v1/ai/active", json={"provider": "mock", "model": "mock/pro"})
        self.assertEqual(switched.status_code, 200, switched.text)
        page = self._audit(action=ACTION_AI_ACTIVE)
        self.assertEqual(page["items"][0]["object_id"], "mock/pro")
        self.assertEqual(page["items"][0]["result"], "ok")

        created = self.client.post("/api/v1/users", json={
            "username": "p10-new", "password": "agent-pass-10", "role": "agent",
        })
        self.assertEqual(created.status_code, 201, created.text)
        page = self._audit(action=ACTION_USER_CREATE)
        self.assertEqual(page["items"][0]["object_id"], str(created.json()["user_id"]))
        self.assertEqual(page["items"][0]["result"], "created")

        updated = self.client.patch(f"/api/v1/users/{created.json()['user_id']}", json={"active": False})
        self.assertEqual(updated.status_code, 200)
        page = self._audit(action=ACTION_USER_UPDATE)
        self.assertEqual(page["items"][0]["object_id"], str(created.json()["user_id"]))
        self.assertEqual(page["items"][0]["result"], "updated")

    def test_audit_query_is_admin_only(self):
        anonymous = self._new_client()
        self.assertEqual(anonymous.get("/api/v1/audit").status_code, 401)
        _, agent = self._agent()
        forbidden = agent.get("/api/v1/audit")
        self.assertEqual(forbidden.status_code, 403)
        self.assertEqual(forbidden.json()["code"], "forbidden")
        self.assertEqual(self.client.get("/api/v1/audit").status_code, 200)

    def test_audit_filters_and_validation(self):
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        self.client.post("/api/v1/users", json={"username": "p10-filter", "password": "agent-pass-10"})
        only_create = self._audit(action=ACTION_USER_CREATE)
        self.assertEqual(only_create["total"], 1)
        self.assertEqual(only_create["items"][0]["actor"], ADMIN_USER)
        today_page = self._audit(date_from=today, date_to=today)
        self.assertGreaterEqual(today_page["total"], 1)
        self.assertEqual(self._audit(date_from="2001-01-01", date_to="2001-01-02")["total"], 0)
        self.assertEqual(self._audit(date_from="2999-01-01")["total"], 0)
        for params in (
            {"date_from": "2026-13-01"},
            {"date_to": "2026/11/20"},
            {"date_from": "2026-11-30", "date_to": "2026-11-01"},
            {"action": "not.registered"},
        ):
            with self.subTest(params=params):
                response = self.client.get("/api/v1/audit", params=params)
                self.assertEqual(response.status_code, 422, response.text)
                self.assertEqual(response.json()["code"], "validation_error")

    def test_audit_pagination_shape_and_no_sensitive_material(self):
        self.client.post("/api/v1/users", json={
            "username": "p10-secret-user", "password": "Secret-Pass-P10-不写审计",
        })
        mid = _insert_stored(self.repo, "evt-p10-http-3", text="P10-正文-秘密口令测试")
        reply = self.client.post(f"/api/v1/messages/{mid}/reply", json={
            "text": "P10-回复正文-不应出现在审计", "client_request_id": "crid-p10-secret-0001",
        })
        self.assertEqual(reply.status_code, 202, reply.text)

        page = self._audit(limit=200)
        self.assertGreaterEqual(page["total"], 3)
        self.assertEqual(len(page["items"]), page["total"])
        for item in page["items"]:
            self.assertEqual(set(item), {"id", "occurred_at", "actor", "action", "object_id", "result"})
        dumped = json.dumps(page, ensure_ascii=False)
        for forbidden in ("P10-回复正文-不应出现在审计", "P10-正文-秘密口令测试",
                          "Secret-Pass-P10-不写审计", "password"):
            self.assertNotIn(forbidden, dumped)

        paged = self._audit(limit=2, offset=1)
        self.assertEqual(paged["total"], page["total"])
        self.assertEqual(len(paged["items"]), min(2, page["total"] - 1))
        self.assertEqual(paged["items"][0]["id"], page["items"][1]["id"])
        self.assertEqual(self._audit(limit=9999)["total"], page["total"])

    def test_agent_login_is_audited_with_agent_actor(self):
        _, _agent = self._agent(username="p10-audited-agent")
        page = self._audit(action=ACTION_LOGIN)
        actors = [item["actor"] for item in page["items"]]
        self.assertIn("p10-audited-agent", actors)
        entry = next(item for item in page["items"] if item["actor"] == "p10-audited-agent")
        self.assertEqual(entry["result"], "ok")

    def test_failed_reply_is_audited_with_result(self):
        mid = _insert_stored(self.repo, "evt-p10-http-4")
        first = self.client.post(f"/api/v1/messages/{mid}/reply", json={
            "text": "第一次", "client_request_id": "crid-p10-dup-0001",
        })
        self.assertEqual(first.status_code, 202, first.text)
        conflict = self.client.post(f"/api/v1/messages/{mid}/reply", json={
            "text": "第二次", "client_request_id": "crid-p10-dup-0002",
        })
        self.assertEqual(conflict.status_code, 409, conflict.text)
        page = self._audit(action=ACTION_MESSAGE_REPLY)
        self.assertEqual(page["items"][0]["result"], "conflict")
        self.assertEqual(page["items"][0]["object_id"], str(mid))

        # 同一 client_request_id 的 outbox 已存在 → DuplicateReply 分支同样入审计
        dup_mid = _insert_stored(self.repo, "evt-p10-http-5")
        version = self.client.get(f"/api/v1/messages/{dup_mid}").json()["version"]
        processed = self.client.post(f"/api/v1/messages/{dup_mid}/process", json={"version": version})
        self.assertEqual(processed.status_code, 200, processed.text)
        self.repo.store.add_outbox_event(dup_mid, "crid-p10-dup-0003", {"dummy": True})
        duplicate = self.client.post(f"/api/v1/messages/{dup_mid}/reply", json={
            "text": "重复请求", "client_request_id": "crid-p10-dup-0003",
        })
        self.assertEqual(duplicate.status_code, 409, duplicate.text)
        self.assertEqual(duplicate.json()["code"], "duplicate_reply")
        page = self._audit(action=ACTION_MESSAGE_REPLY)
        self.assertEqual(page["items"][0]["result"], "duplicate")
        self.assertEqual(page["items"][0]["object_id"], str(dup_mid))


class AuditContractAndWiringTests(unittest.TestCase):
    def setUp(self):
        self.spec = json.loads((ROOT / "contracts" / "openapi.json").read_text(encoding="utf-8"))
        self.app_source = (ROOT / "src" / "runtime" / "app.py").read_text(encoding="utf-8")
        self.audit_source = (ROOT / "src" / "runtime" / "audit.py").read_text(encoding="utf-8")

    def test_openapi_declares_admin_only_audit_route_and_schemas(self):
        operation = self.spec["paths"]["/api/v1/audit"]["get"]
        self.assertIn("403", operation["responses"])
        params = {p["name"] for p in operation["parameters"]}
        self.assertTrue({"action", "date_from", "date_to", "limit", "offset"} <= params)
        schemas = self.spec["components"]["schemas"]
        self.assertIn("AuditLogEntry", schemas)
        self.assertIn("AuditLogPage", schemas)
        self.assertIn("Audit", [tag["name"] for tag in self.spec["tags"]])

    def test_app_wires_audit_log_and_records_required_actions(self):
        self.assertIn("AuditLog(", self.app_source)
        self.assertIn("audit.record(", self.app_source)
        for action in ("ACTION_LOGIN", "ACTION_MESSAGE_REPLY", "ACTION_MESSAGE_RETRY",
                       "ACTION_MESSAGE_CONFIRM", "ACTION_AI_ACTIVE", "ACTION_USER_CREATE",
                       "ACTION_USER_UPDATE"):
            self.assertIn(action, self.app_source)
        self.assertIn("require_admin(request)", self.app_source)
        self.assertIn("/api/v1/audit", self.app_source)

    def test_audit_module_defines_append_only_table_and_actions(self):
        self.assertIn("audit_log", self.audit_source)
        self.assertIn("INSERT INTO audit_log", self.audit_source)
        self.assertIn("SELECT", self.audit_source)
        for action in ACTIONS:
            self.assertIn(action, self.audit_source)
        self.assertIn("occurred_at", self.audit_source)


MYSQL_URL = os.environ.get("UM_TEST_MYSQL_URL", "").strip()


@unittest.skipUnless(MYSQL_URL, "未设置 UM_TEST_MYSQL_URL，跳过真实 MySQL 方言对照")
class MySQLAuditParityTests(unittest.TestCase):
    """正式运行时是 MySQL：audit_log 建表、写入、过滤与分页必须与 SQLite 同结果。

    会清空该测试库的 audit_log 表，请勿指向正式业务库。
    """

    def setUp(self):
        from src.core.db import Database

        admin = Database(database_url=MYSQL_URL)
        admin.execute("DROP TABLE IF EXISTS audit_log")
        admin.close()
        self.repo = RuntimeRepo(database_url=MYSQL_URL)
        self.addCleanup(self.repo.store.close)
        self.assertTrue(self.repo.store.conn.is_mysql)
        self.audit = AuditLog(self.repo.store.conn, lock=self.repo.lock)

    def test_mysql_audit_write_filter_and_paging(self):
        first = self.audit.record("mysql-admin", ACTION_LOGIN, object_id=1, result="ok")
        self.audit.record("mysql-admin", ACTION_USER_CREATE, object_id=2, result="created")
        self.audit.record("mysql-admin", ACTION_USER_CREATE, object_id=3, result="created")
        self.assertEqual(first["actor"], "mysql-admin")
        page = self.audit.list_entries(action=ACTION_USER_CREATE, limit=1, offset=1)
        self.assertEqual(page["total"], 2)
        self.assertEqual(len(page["items"]), 1)
        self.assertEqual(page["items"][0]["object_id"], "2")
        self.assertEqual(self.audit.list_entries(action=ACTION_LOGIN)["items"][0]["object_id"], "1")


if __name__ == "__main__":
    unittest.main()
