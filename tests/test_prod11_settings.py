"""PROD-11 统一设置中心离线回归：Tab 结构、平台只读状态、敏感值不回显、agent 只读与契约内路由。

全部离线用例：静态结构断言 + 前端纯逻辑 node --test，不启动服务、不连接真实平台、不读取凭据。
验证规则见 .harness/feature_list.json PROD-11；路由复用 PROD-06/09 既有契约（ADR-0007）。
"""

import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "web" / "src" / "components" / "SettingsCenter.vue"
LOGIC = ROOT / "web" / "src" / "settings" / "center.js"
LOGIC_TEST = ROOT / "web" / "src" / "settings" / "center.test.js"
CLIENT = ROOT / "web" / "src" / "api" / "client.js"
APP = ROOT / "web" / "src" / "App.vue"
CONTRACT = ROOT / "contracts" / "openapi.json"
TAB_KEYS = ["platforms", "ai", "notify", "data", "account"]
TAB_LABELS = ["平台接入", "AI 供应商", "通知偏好", "会话与数据", "账号"]
FROZEN_DEPS = {"vue", "element-plus", "axios", "vite", "@vitejs/plugin-vue", "eslint", "typescript"}


def read(path):
    return path.read_text(encoding="utf-8")


class SettingsStructureTests(unittest.TestCase):
    def test_component_declares_settings_center_and_five_tabs(self):
        text = read(COMPONENT)
        self.assertIn("设置中心", text)
        for label in TAB_LABELS:
            self.assertIn(label, read(LOGIC), f"逻辑层缺少 Tab 标签 {label}")
        self.assertIn('role="tablist"', text)
        self.assertEqual(text.count('role="tabpanel"'), 5)

    def test_logic_tab_keys_match_dod_order(self):
        keys = re.findall(r'\{\s*key:\s*"([a-z]+)",\s*label:', read(LOGIC))
        self.assertEqual(keys[:5], TAB_KEYS)

    def test_platform_state_is_only_configured_or_not(self):
        logic = read(LOGIC)
        self.assertIn('"已配置"', logic)
        self.assertIn('"未配置"', logic)
        self.assertIn("health.checks.adapters", logic)
        # 平台行只输出 id/label/configured/state，绝不携带凭据字段。
        self.assertNotIn("app_secret", logic)
        self.assertNotIn("client_secret", logic)
        self.assertNotIn("access_token", logic)
        # 平台状态的唯一事实源是后端健康检查里真实装配的 adapters。
        self.assertIn('"adapters": ",".join(sorted(adapters))', read(ROOT / "src" / "runtime" / "app.py"))

    def test_account_whitelist_never_contains_secret_fields(self):
        logic = read(LOGIC)
        fields = re.search(r"ACCOUNT_FIELDS = \[([^\]]+)\]", logic).group(1)
        names = re.findall(r'"([a-z_]+)"', fields)
        self.assertEqual(names, ["user_id", "username", "display_name", "role", "active", "created_at", "updated_at"])
        for forbidden in ("password", "password_hash", "token", "secret"):
            self.assertNotIn(forbidden, names)
        component = read(COMPONENT)
        self.assertIsNone(re.search(r"\{\{[^}]*password[^}]*\}\}", component), "组件不得插值渲染口令")
        self.assertIsNone(re.search(r"\{\{[^}]*(secret|token|hash)[^}]*\}\}", component), "组件不得插值渲染敏感值")
        self.assertIn('type="password"', component)

    def test_agent_role_is_read_only_and_matches_backend_gate(self):
        logic = read(LOGIC)
        self.assertIn("export function isReadOnly(role)", logic)
        self.assertIn('return role === "admin"', logic)
        component = read(COMPONENT)
        self.assertIn("isReadOnly(props.session && props.session.role)", component)
        self.assertIn('v-if="!readOnly"', component)
        self.assertIn("READONLY_NOTICE", component)
        # 后端账号路由确实仅 admin，前端只读不是装饰。
        backend = read(ROOT / "src" / "runtime" / "app.py")
        for handler in ("async def list_users", "async def create_user", "async def update_user"):
            body = backend.split(handler, 1)[1][:200]
            self.assertIn("require_admin(request)", body)

    def test_client_users_methods_stay_inside_contract(self):
        client = read(CLIENT)
        paths = set(json.loads(read(CONTRACT))["paths"])
        found = set(re.findall(r"['\"](/api/v1/[^'\"]+)['\"]", client))
        self.assertEqual(sorted(found - paths), [])
        self.assertIn("/api/v1/users", found)
        self.assertIn("/api/v1/users/{user_id}", found)
        for method in ("listUsers:", "createUser:", "updateUser:"):
            self.assertIn(method, client)
        self.assertIn('method: "PATCH", userId', client)

    def test_no_new_frontend_dependencies(self):
        package = json.loads(read(ROOT / "web" / "package.json"))
        deps = set(package["dependencies"]) | set(package["devDependencies"])
        self.assertEqual(deps, FROZEN_DEPS)

    def test_shell_wires_settings_view_and_session_role(self):
        text = read(APP)
        self.assertIn('import SettingsCenter from "./components/SettingsCenter.vue"', text)
        self.assertIn('{ key: "settings", label: "设置中心"', text)
        self.assertIn("state.activeView === 'settings'", text)
        self.assertIn(':session="session"', text)
        self.assertIn("session.value = await client.me()", text)

    def test_notification_and_retention_tabs_reuse_existing_sources(self):
        component = read(COMPONENT)
        self.assertIn("notifyRows(props.notifyPrefs)", component)
        self.assertIn("RETENTION_NOTICE", component)
        self.assertIn("retentionFacts(health.value)", component)
        logic = read(LOGIC)
        self.assertIn('from "../notify/desktop.js"', logic)
        # PROD-16 已开放在线配置与显式清理，旧「尚未开放在线修改」只读声明撤销；
        # 断言顺延为新口径标记，仍要求声明存在且写明管理员/审计边界，未放宽。
        self.assertIn("可在线配置（仅管理员）", logic)
        self.assertIn("留审计", logic)
        self.assertNotIn("尚未开放在线修改", logic)

    def test_node_helper_tests_pass(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("未安装 node，跳过前端纯逻辑 node --test")
        proc = subprocess.run([node, "--test", str(LOGIC_TEST)], cwd=ROOT, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(proc.returncode, 0, (proc.stdout + proc.stderr)[-1500:])
        self.assertRegex(proc.stdout + proc.stderr, r"# fail 0|fail 0")

    def test_logic_test_covers_sensitive_and_readonly_branches(self):
        text = read(LOGIC_TEST)
        self.assertGreaterEqual(len(re.findall(r"^test\(", text, re.M)), 8)
        for topic in ("白名单", "只读", "已配置", "未配置", "口令"):
            self.assertIn(topic, text)


if __name__ == "__main__":
    unittest.main()