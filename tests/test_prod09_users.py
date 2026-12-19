"""PROD-09 多用户与角色回归：users 表、口令摘要、admin/agent 越权 403、会话撤销与引导账号。

全部离线用例：内存库（+ 可选 UM_TEST_MYSQL_URL 方言对照）+ Mock 装配，不连接真实平台。
验证规则见 .harness/feature_list.json PROD-09；契约增量依据 ADR-0007。
"""

import hashlib
import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.core import schema  # noqa: E402
from src.runtime.auth import SessionStore  # noqa: E402
from src.runtime.repo import RuntimeRepo  # noqa: E402
from src.runtime.users import (  # noqa: E402
    ROLES,
    UserConflict,
    UserError,
    UserNotFound,
    UserStore,
    hash_password,
)

try:
    from fastapi.testclient import TestClient
except ImportError:
    TestClient = None

HAS_WEB_FRAMEWORK = TestClient is not None
ROOT = Path(__file__).resolve().parents[1]
ADMIN_USER = "p09-boss"
ADMIN_PASSWORD = "boss-password-09"


def _new_repo():
    return RuntimeRepo(":memory:")


def _insert_stored(repo, event_id):
    payload = schema.sample_inbound("dingtalk", event_id)
    mid = repo.store.insert_inbound(payload)["message_id"]
    repo.store.update_status(mid, "received", "stored", 0, "ingest", "测试入库")
    return mid


class UserStoreUnitTests(unittest.TestCase):
    """UserStore：口令摘要、角色、启停、改密与 last-admin 保护。"""

    def setUp(self):
        self.repo = _new_repo()
        self.addCleanup(self.repo.store.close)
        self.users = UserStore(self.repo.store.conn, lock=self.repo.lock)

    def _create(self, username="agent-one", password="agent-pass-09", role="agent", **kwargs):
        return self.users.create_user(username, password, role=role, **kwargs)

    def test_hash_password_is_sha256_and_plaintext_is_not_stored(self):
        self.assertEqual(hash_password("secret"), hashlib.sha256(b"secret").hexdigest())
        user = self._create()
        row = self.repo.store.conn.execute(
            "SELECT password_hash FROM users WHERE id = ?", (user["user_id"],)
        ).fetchone()
        self.assertEqual(row["password_hash"], hash_password("agent-pass-09"))
        self.assertNotIn("agent-pass-09", row["password_hash"])
        self.assertNotIn("password", user)
        self.assertNotIn("password_hash", user)

    def test_public_view_and_list_never_expose_password_material(self):
        self._create()
        listed = self.users.list_users()
        self.assertEqual(len(listed), 1)
        self.assertEqual(
            set(listed[0]),
            {"user_id", "username", "display_name", "role", "active", "created_at", "updated_at"},
        )
        self.assertEqual(listed[0]["username"], "agent-one")
        self.assertEqual(listed[0]["role"], "agent")
        self.assertIs(listed[0]["active"], True)

    def test_create_user_defaults_to_agent_role_and_username_display_name(self):
        user = self.users.create_user("agent-two", "agent-pass-09")
        self.assertEqual(user["role"], "agent")
        self.assertEqual(user["display_name"], "agent-two")
        self.assertEqual(self.users.create_user("admin-two", "admin-pass-09", role="admin")["role"], "admin")

    def test_duplicate_username_is_conflict(self):
        self._create()
        with self.assertRaises(UserConflict):
            self._create()

    def test_create_validates_username_password_display_name_and_role(self):
        bad_payloads = [
            ("", "agent-pass-09", "agent", None),
            ("has space", "agent-pass-09", "agent", None),
            ("x" * 40, "agent-pass-09", "agent", None),
            ("ok-name", "short", "agent", None),
            ("ok-name", "agent-pass-09", "superuser", None),
            ("ok-name", "agent-pass-09", "agent", "   "),
        ]
        for username, password, role, display in bad_payloads:
            with self.subTest(username=username, password=password, role=role, display=display):
                with self.assertRaises(UserError):
                    self.users.create_user(username, password, role=role, display_name=display)
        self.assertEqual(self.users.list_users(), [])

    def test_authenticate_accepts_only_correct_active_credentials(self):
        user = self._create()
        self.assertEqual(self.users.authenticate("agent-one", "agent-pass-09")["user_id"], user["user_id"])
        self.assertIsNone(self.users.authenticate("agent-one", "wrong-password"))
        self.assertIsNone(self.users.authenticate("nobody", "agent-pass-09"))
        self.assertIsNone(self.users.authenticate("agent-one", ""))

    def test_disable_blocks_authentication_until_enabled_again(self):
        user = self._create()
        disabled = self.users.update_user(user["user_id"], active=False)
        self.assertIs(disabled["active"], False)
        self.assertIsNone(self.users.authenticate("agent-one", "agent-pass-09"))
        enabled = self.users.update_user(user["user_id"], active=True)
        self.assertIs(enabled["active"], True)
        self.assertIsNotNone(self.users.authenticate("agent-one", "agent-pass-09"))

    def test_password_change_invalidates_old_password(self):
        user = self._create()
        self.users.update_user(user["user_id"], password="brand-new-pass-09")
        self.assertIsNone(self.users.authenticate("agent-one", "agent-pass-09"))
        self.assertIsNotNone(self.users.authenticate("agent-one", "brand-new-pass-09"))

    def test_role_and_display_name_updates_are_persisted(self):
        user = self._create()
        updated = self.users.update_user(user["user_id"], role="admin", display_name="值班管理员")
        self.assertEqual(updated["role"], "admin")
        self.assertEqual(updated["display_name"], "值班管理员")
        self.assertEqual(self.users.get_user(user["user_id"])["role"], "admin")

    def test_cannot_disable_or_demote_the_last_active_admin(self):
        admin = self.users.create_user("root-admin", "root-pass-09", role="admin")
        for patch_body in ({"active": False}, {"role": "agent"}):
            with self.subTest(patch_body=patch_body):
                with self.assertRaises(UserError):
                    self.users.update_user(admin["user_id"], **patch_body)
        self.assertEqual(self.users.get_user(admin["user_id"])["role"], "admin")
        self.assertIs(self.users.get_user(admin["user_id"])["active"], True)

    def test_admin_change_allowed_when_another_active_admin_exists(self):
        first = self.users.create_user("root-admin", "root-pass-09", role="admin")
        second = self.users.create_user("root-admin-2", "root-pass-10", role="admin")
        updated = self.users.update_user(first["user_id"], active=False)
        self.assertIs(updated["active"], False)
        # 只剩 second 一个 active admin 时不能再降级/停用它
        with self.assertRaises(UserError):
            self.users.update_user(second["user_id"], role="agent")
        # 恢复 first 后，降级 second 才被允许
        self.users.update_user(first["user_id"], active=True)
        updated_second = self.users.update_user(second["user_id"], role="agent")
        self.assertEqual(updated_second["role"], "agent")

    def test_inactive_admin_does_not_count_for_last_admin_guard(self):
        admin = self.users.create_user("root-admin", "root-pass-09", role="admin")
        other = self.users.create_user("root-admin-2", "root-pass-10", role="admin")
        self.users.update_user(other["user_id"], active=False)
        with self.assertRaises(UserError):
            self.users.update_user(admin["user_id"], active=False)

    def test_update_requires_fields_and_known_user(self):
        user = self._create()
        with self.assertRaises(UserError):
            self.users.update_user(user["user_id"])
        with self.assertRaises(UserNotFound):
            self.users.update_user(999999, display_name="不存在")
        with self.assertRaises(UserError):
            self.users.update_user(user["user_id"], active="yes")
        with self.assertRaises(UserError):
            self.users.update_user(user["user_id"], password="short")

    def test_provision_bootstrap_admin_is_idempotent_and_never_overrides(self):
        created = self.users.provision_bootstrap_admin("bootstrap-admin", hash_password("boot-pass-09"))
        self.assertEqual(created["role"], "admin")
        self.assertEqual(created["username"], "bootstrap-admin")
        # 再次调用：已有同名行 → 返回 None，不覆盖（即便传入不同摘要）
        self.assertIsNone(self.users.provision_bootstrap_admin("bootstrap-admin", hash_password("other")))
        self.assertIsNotNone(self.users.authenticate("bootstrap-admin", "boot-pass-09"))
        self.assertIsNone(self.users.authenticate("bootstrap-admin", "other"))
        # 已存在时给普通角色账号供电也不会被提权
        self._create(username="agent-one")
        self.assertIsNone(self.users.provision_bootstrap_admin("agent-one", hash_password("boot-pass-09")))
        self.assertEqual(self.users.get_by_username("agent-one")["role"], "agent")

    def test_roles_constant_is_admin_and_agent_only(self):
        self.assertEqual(ROLES, ("admin", "agent"))


class SessionRoleUnitTests(unittest.TestCase):
    def setUp(self):
        self.clock = {"now": 1_000_000.0}
        self.sessions = SessionStore(clock=lambda: self.clock["now"], idle_minutes=30)

    def test_session_carries_role_and_user_id(self):
        token, _ = self.sessions.create("agent-x", "值班员", role="agent", user_id=7)
        record = self.sessions.get(token)
        self.assertEqual(record["role"], "agent")
        self.assertEqual(record["user_id"], 7)
        self.assertEqual(record["username"], "agent-x")
        self.assertEqual(record["display_name"], "值班员")

    def test_legacy_two_argument_create_defaults_to_admin(self):
        token, _ = self.sessions.create("legacy-admin", "legacy-admin")
        self.assertEqual(self.sessions.get(token)["role"], "admin")
        self.assertEqual(self.sessions.get(token)["user_id"], 1)

    def test_drop_user_only_revokes_that_users_sessions(self):
        agent_token, _ = self.sessions.create("agent-x", "值班员", role="agent", user_id=7)
        admin_token, _ = self.sessions.create("admin-x", "管理员", role="admin", user_id=1)
        self.assertEqual(self.sessions.drop_user(7), 1)
        self.assertIsNone(self.sessions.get(agent_token))
        self.assertIsNotNone(self.sessions.get(admin_token))
        self.assertEqual(self.sessions.drop_user(7), 0)


@unittest.skipUnless(HAS_WEB_FRAMEWORK, "需要 fastapi/httpx 才能跑 HTTP 用例")
class UserHttpTests(unittest.TestCase):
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
        login = self.client.post("/api/v1/auth/login", json={
            "username": ADMIN_USER, "password": ADMIN_PASSWORD,
        })
        self.assertEqual(login.status_code, 200, login.text)
        self.admin_id = login.json()["user_id"]

    def _login(self, username, password):
        client = TestClient(self.app)
        self.addCleanup(client.close)
        response = client.post("/api/v1/auth/login", json={"username": username, "password": password})
        return client, response

    def _create(self, username="agent-one", password="agent-pass-09", role="agent", display_name=None):
        body = {"username": username, "password": password, "role": role}
        if display_name is not None:
            body["display_name"] = display_name
        response = self.client.post("/api/v1/users", json=body)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    # --- 引导账号与登录 ---------------------------------------------------
    def test_env_bootstrap_admin_login_returns_admin_role_and_persists_admin_row(self):
        me = self.client.get("/api/v1/auth/me")
        self.assertEqual(me.status_code, 200)
        body = me.json()
        self.assertEqual(body["role"], "admin")
        self.assertEqual(body["username"], ADMIN_USER)
        self.assertIsInstance(body["user_id"], int)
        self.assertNotIn("password", json.dumps(body))
        listed = self.client.get("/api/v1/users").json()["items"]
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]["username"], ADMIN_USER)
        self.assertEqual(listed[0]["role"], "admin")
        self.assertEqual(listed[0]["active"], True)
        # 落库的是 SHA-256 摘要，不是明文
        row = self.repo.store.conn.execute(
            "SELECT password_hash FROM users WHERE username = ?", (ADMIN_USER,)
        ).fetchone()
        self.assertEqual(row["password_hash"], hashlib.sha256(ADMIN_PASSWORD.encode()).hexdigest())

    def test_env_admin_password_sha256_variant_logs_in(self):
        digest_env = patch.dict(os.environ, {
            "UM_ADMIN_USERNAME": "sha-admin", "UM_ADMIN_PASSWORD_SHA256": hash_password("sha-pass-09"),
            "UM_ADMIN_PASSWORD": "",
        })
        digest_env.start()
        self.addCleanup(digest_env.stop)
        from src.runtime.app import create_app
        from src.runtime.hub import EventHub

        repo = RuntimeRepo(":memory:")
        self.addCleanup(repo.store.close)
        app = create_app(repo, EventHub(), outbox=None, adapters={})
        client = TestClient(app)
        self.addCleanup(client.close)
        login = client.post("/api/v1/auth/login", json={"username": "sha-admin", "password": "sha-pass-09"})
        self.assertEqual(login.status_code, 200, login.text)
        self.assertEqual(login.json()["role"], "admin")
        self.assertEqual(client.get("/api/v1/auth/me").json()["role"], "admin")

    def test_wrong_password_and_unknown_user_return_401(self):
        self.assertEqual(
            self.client.post("/api/v1/auth/login", json={"username": ADMIN_USER, "password": "nope"}).status_code, 401
        )
        self.assertEqual(
            self.client.post("/api/v1/auth/login", json={"username": "nobody", "password": "whatever-09"}).status_code,
            401,
        )

    def test_user_management_requires_authentication(self):
        anonymous = TestClient(self.app)
        self.addCleanup(anonymous.close)
        for method, path, body in (
            ("GET", "/api/v1/users", None),
            ("POST", "/api/v1/users", {"username": "x-user", "password": "agent-pass-09"}),
            ("PATCH", f"/api/v1/users/{self.admin_id}", {"active": False}),
        ):
            with self.subTest(method=method, path=path):
                response = anonymous.request(method, path, json=body)
                self.assertEqual(response.status_code, 401)
                self.assertEqual(response.json()["code"], "unauthorized")

    # --- 用户管理与角色权限 -------------------------------------------------
    def test_admin_can_create_agent_and_agent_session_has_agent_role(self):
        created = self._create()
        self.assertEqual(created["role"], "agent")
        self.assertTrue(created["active"])
        self.assertNotIn("password", json.dumps(created))
        agent, login = self._login("agent-one", "agent-pass-09")
        self.assertEqual(login.status_code, 200, login.text)
        self.assertEqual(login.json()["role"], "agent")
        self.assertEqual(agent.get("/api/v1/auth/me").json()["role"], "agent")

    def test_create_user_conflict_and_validation_errors(self):
        self._create()
        dup = self.client.post("/api/v1/users", json={"username": "agent-one", "password": "agent-pass-09"})
        self.assertEqual(dup.status_code, 409)
        self.assertEqual(dup.json()["code"], "conflict")
        for payload in (
            {"username": "x", "password": "short"},
            {"username": "x y", "password": "agent-pass-09"},
            {"username": "x-1", "password": "agent-pass-09", "role": "root"},
            {"username": "x-1"},
            {"password": "agent-pass-09"},
        ):
            with self.subTest(payload=payload):
                response = self.client.post("/api/v1/users", json=payload)
                self.assertEqual(response.status_code, 422)
                self.assertEqual(response.json()["code"], "validation_error")

    def test_admin_can_list_users_without_password_material(self):
        self._create()
        listed = self.client.get("/api/v1/users")
        self.assertEqual(listed.status_code, 200)
        body = listed.json()
        self.assertEqual(body["total"], 2)
        self.assertEqual([u["username"] for u in body["items"]], [ADMIN_USER, "agent-one"])
        text = json.dumps(body)
        self.assertNotIn("password", text)
        self.assertNotIn(hash_password(ADMIN_PASSWORD), text)

    def test_agent_cannot_manage_users_or_switch_system_model(self):
        created = self._create()
        agent, login = self._login("agent-one", "agent-pass-09")
        self.assertEqual(login.status_code, 200)
        agent_id = created["user_id"]
        forbidden_calls = (
            ("GET", "/api/v1/users", None),
            ("POST", "/api/v1/users", {"username": "new-by-agent", "password": "agent-pass-09"}),
            ("PATCH", f"/api/v1/users/{agent_id}", {"role": "admin"}),
            ("PATCH", f"/api/v1/users/{self.admin_id}", {"active": False}),
            ("PUT", "/api/v1/ai/active", {"provider": "mock", "model": "mock/pro"}),
        )
        for method, path, body in forbidden_calls:
            with self.subTest(method=method, path=path):
                response = agent.request(method, path, json=body)
                self.assertEqual(response.status_code, 403, response.text)
                self.assertEqual(response.json()["code"], "forbidden")
        # 越权调用没有留下副作用
        self.assertIsNone(self.repo.store.conn.execute(
            "SELECT id FROM users WHERE username = 'new-by-agent'").fetchone())
        self.assertEqual(agent.get("/api/v1/ai/providers").json()["active"], "mock/fast")

    def test_agent_can_still_do_daily_duty_actions(self):
        self._create()
        agent, login = self._login("agent-one", "agent-pass-09")
        self.assertEqual(login.status_code, 200)
        mid = _insert_stored(self.repo, "evt-p09-http-duty")
        self.assertEqual(agent.get("/api/v1/messages").status_code, 200)
        self.assertEqual(agent.get("/api/v1/todos").status_code, 200)
        self.assertEqual(agent.get("/api/v1/stats").status_code, 200)
        self.assertEqual(agent.get("/api/v1/ai/providers").status_code, 200)
        version = agent.get(f"/api/v1/messages/{mid}").json()["version"]
        processed = agent.post(f"/api/v1/messages/{mid}/process", json={"version": version})
        self.assertEqual(processed.status_code, 200, processed.text)

    def test_admin_can_still_switch_ai_model(self):
        response = self.client.put("/api/v1/ai/active", json={"provider": "mock", "model": "mock/pro"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["active"], "mock/pro")

    def test_disable_revokes_existing_session_and_blocks_login_until_enabled(self):
        created = self._create()
        agent, login = self._login("agent-one", "agent-pass-09")
        self.assertEqual(login.status_code, 200)
        self.assertEqual(agent.get("/api/v1/auth/me").status_code, 200)

        disabled = self.client.patch(f"/api/v1/users/{created['user_id']}", json={"active": False})
        self.assertEqual(disabled.status_code, 200, disabled.text)
        self.assertIs(disabled.json()["active"], False)
        self.assertEqual(agent.get("/api/v1/auth/me").status_code, 401, "停用后既有会话必须失效")
        _, relogin = self._login("agent-one", "agent-pass-09")
        self.assertEqual(relogin.status_code, 401)

        enabled = self.client.patch(f"/api/v1/users/{created['user_id']}", json={"active": True})
        self.assertEqual(enabled.status_code, 200)
        _, relogin_ok = self._login("agent-one", "agent-pass-09")
        self.assertEqual(relogin_ok.status_code, 200)

    def test_password_change_revokes_old_session_and_old_password(self):
        created = self._create()
        agent, login = self._login("agent-one", "agent-pass-09")
        self.assertEqual(login.status_code, 200)
        changed = self.client.patch(f"/api/v1/users/{created['user_id']}", json={"password": "new-agent-pass-09"})
        self.assertEqual(changed.status_code, 200, changed.text)
        self.assertNotIn("password", json.dumps(changed.json()))
        self.assertEqual(agent.get("/api/v1/auth/me").status_code, 401)
        _, old_login = self._login("agent-one", "agent-pass-09")
        self.assertEqual(old_login.status_code, 401)
        _, new_login = self._login("agent-one", "new-agent-pass-09")
        self.assertEqual(new_login.status_code, 200)

    def test_role_change_revokes_session_and_new_role_takes_effect_after_login(self):
        created = self._create()
        agent, login = self._login("agent-one", "agent-pass-09")
        self.assertEqual(login.status_code, 200)
        self.assertEqual(agent.get("/api/v1/users").status_code, 403)
        promoted = self.client.patch(f"/api/v1/users/{created['user_id']}", json={"role": "admin"})
        self.assertEqual(promoted.status_code, 200, promoted.text)
        self.assertEqual(promoted.json()["role"], "admin")
        self.assertEqual(agent.get("/api/v1/auth/me").status_code, 401, "角色变化后旧会话不得沿用旧权限")
        new_admin, relogin = self._login("agent-one", "agent-pass-09")
        self.assertEqual(relogin.status_code, 200)
        self.assertEqual(relogin.json()["role"], "admin")
        self.assertEqual(new_admin.get("/api/v1/users").status_code, 200)

    def test_change_display_name_keeps_session_and_returns_updated_public_user(self):
        created = self._create(display_name="一线值班")
        agent, _ = self._login("agent-one", "agent-pass-09")
        updated = self.client.patch(
            f"/api/v1/users/{created['user_id']}", json={"display_name": "早班值班员"}
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.json()["display_name"], "早班值班员")
        self.assertEqual(agent.get("/api/v1/auth/me").status_code, 200, "仅改显示名不应踢出会话")

    def test_cannot_disable_or_demote_last_active_admin_over_http(self):
        for body in ({"active": False}, {"role": "agent"}):
            with self.subTest(body=body):
                response = self.client.patch(f"/api/v1/users/{self.admin_id}", json=body)
                self.assertEqual(response.status_code, 422, response.text)
                self.assertEqual(response.json()["code"], "validation_error")
        self.assertEqual(self.client.get("/api/v1/auth/me").status_code, 200)

    def test_disabled_bootstrap_admin_cannot_reenter_with_env_password(self):
        second = self._create(username="second-admin", password="second-pass-09", role="admin")
        self.assertEqual(second["role"], "admin")
        disabled = self.client.patch(f"/api/v1/users/{self.admin_id}", json={"active": False})
        self.assertEqual(disabled.status_code, 200, disabled.text)
        _, relogin = self._login(ADMIN_USER, ADMIN_PASSWORD)
        self.assertEqual(relogin.status_code, 401, "环境变量口令不得绕过库内停用状态")
        second_client, login = self._login("second-admin", "second-pass-09")
        self.assertEqual(login.status_code, 200)
        self.assertEqual(second_client.get("/api/v1/users").status_code, 200)

    def test_bootstrap_password_rotation_overrides_env_password(self):
        changed = self.client.patch(f"/api/v1/users/{self.admin_id}", json={"password": "rotated-pass-09"})
        self.assertEqual(changed.status_code, 200, changed.text)
        self.assertEqual(self.client.get("/api/v1/auth/me").status_code, 401, "改密后旧会话失效")
        _, old_env_login = self._login(ADMIN_USER, ADMIN_PASSWORD)
        self.assertEqual(old_env_login.status_code, 401, "改密后旧环境变量口令不再生效")
        _, new_login = self._login(ADMIN_USER, "rotated-pass-09")
        self.assertEqual(new_login.status_code, 200)

    def test_patch_validation_unknown_user_and_unknown_fields(self):
        created = self._create()
        for body in ({"active": "yes"}, {"role": "root"}, {"password": "short"},
                     {"display_name": ""}, {}, {"unknown": 1}):
            with self.subTest(body=body):
                response = self.client.patch(f"/api/v1/users/{created['user_id']}", json=body)
                self.assertEqual(response.status_code, 422, response.text)
                self.assertEqual(response.json()["code"], "validation_error")
        missing = self.client.patch("/api/v1/users/999999", json={"active": False})
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(missing.json()["code"], "not_found")

    def test_non_object_user_payloads_return_422(self):
        for content in (b'"text"', b"[1,2]", b"42", b"null"):
            with self.subTest(content=content):
                response = self.client.post("/api/v1/users", content=content, headers={"Content-Type": "application/json"})
                self.assertEqual(response.status_code, 422)
                self.assertEqual(response.json()["code"], "validation_error")


class UserContractAndWiringTests(unittest.TestCase):
    def setUp(self):
        self.spec = json.loads((ROOT / "contracts" / "openapi.json").read_text(encoding="utf-8"))
        self.app_source = (ROOT / "src" / "runtime" / "app.py").read_text(encoding="utf-8")
        self.auth_source = (ROOT / "src" / "runtime" / "auth.py").read_text(encoding="utf-8")
        self.users_source = (ROOT / "src" / "runtime" / "users.py").read_text(encoding="utf-8")

    def test_openapi_declares_user_management_routes(self):
        paths = self.spec["paths"]
        self.assertIn("/api/v1/users", paths)
        self.assertIn("get", paths["/api/v1/users"])
        self.assertIn("post", paths["/api/v1/users"])
        self.assertIn("/api/v1/users/{user_id}", paths)
        self.assertIn("patch", paths["/api/v1/users/{user_id}"])
        for operation in (paths["/api/v1/users"]["get"], paths["/api/v1/users"]["post"],
                          paths["/api/v1/users/{user_id}"]["patch"]):
            self.assertIn("403", operation["responses"])
        self.assertIn("Forbidden", self.spec["components"]["responses"])

    def test_openapi_session_schema_has_role_and_user_schemas(self):
        session = self.spec["components"]["schemas"]["UserSession"]
        self.assertIn("role", session["required"])
        self.assertIn("role", session["properties"])
        schemas = self.spec["components"]["schemas"]
        for name in ("UserRole", "UserPublic", "UserList", "UserCreateRequest", "UserUpdateRequest"):
            self.assertIn(name, schemas)
        self.assertEqual(schemas["UserRole"]["enum"], ["admin", "agent"])
        self.assertNotIn("password_hash", json.dumps(schemas["UserPublic"]))

    def test_ai_active_is_documented_as_admin_only(self):
        operation = self.spec["paths"]["/api/v1/ai/active"]["put"]
        self.assertIn("403", operation["responses"])
        self.assertIn("admin", operation["summary"])

    def test_app_wires_role_guard_and_user_store(self):
        self.assertIn("require_admin", self.app_source)
        self.assertIn("ForbiddenError", self.app_source)
        self.assertIn("UserStore(", self.app_source)
        self.assertIn("users.authenticate(", self.app_source)
        self.assertIn("sessions.drop_user(", self.app_source)
        self.assertIn("users", self.auth_source)
        self.assertIn("role", self.auth_source)
        self.assertIn("drop_user", self.auth_source)
        self.assertIn("users", self.users_source)

    def test_users_module_hashes_passwords_and_has_role_semantics(self):
        self.assertIn("hashlib.sha256", self.users_source)
        self.assertIn("compare_digest", self.users_source)
        self.assertIn("role", self.users_source)
        self.assertIn("agent", self.users_source)
        self.assertIn("password_hash", self.users_source)


MYSQL_URL = os.environ.get("UM_TEST_MYSQL_URL", "").strip()


@unittest.skipUnless(MYSQL_URL, "未设置 UM_TEST_MYSQL_URL，跳过真实 MySQL 方言对照")
class MySQLUserParityTests(unittest.TestCase):
    """正式运行时是 MySQL：users 表与 CRUD/last-admin 保护必须与 SQLite 同结果。

    会清空该测试库的 users 表，请勿指向正式业务库。
    """

    def setUp(self):
        from src.core.db import Database

        admin = Database(database_url=MYSQL_URL)
        admin.execute("DROP TABLE IF EXISTS users")
        admin.close()
        self.repo = RuntimeRepo(database_url=MYSQL_URL)
        self.addCleanup(self.repo.store.close)
        self.assertTrue(self.repo.store.conn.is_mysql)
        self.users = UserStore(self.repo.store.conn, lock=self.repo.lock)

    def test_mysql_user_crud_and_last_admin_guard(self):
        admin = self.users.create_user("mysql-admin", "mysql-pass-09", role="admin")
        agent = self.users.create_user("mysql-agent", "mysql-pass-10")
        self.assertEqual(agent["role"], "agent")
        self.assertIsNotNone(self.users.authenticate("mysql-agent", "mysql-pass-10"))
        self.assertIsNone(self.users.authenticate("mysql-agent", "wrong"))
        self.users.update_user(agent["user_id"], active=False)
        self.assertIsNone(self.users.authenticate("mysql-agent", "mysql-pass-10"))
        self.users.update_user(agent["user_id"], password="mysql-pass-11", active=True)
        self.assertIsNotNone(self.users.authenticate("mysql-agent", "mysql-pass-11"))
        with self.assertRaises(UserError):
            self.users.update_user(admin["user_id"], active=False)
        self.assertEqual([u["username"] for u in self.users.list_users()], ["mysql-admin", "mysql-agent"])


if __name__ == "__main__":
    unittest.main()
