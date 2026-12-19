"""PROD-17 深度健康检查与运维面板离线回归：只读口径、探测面覆盖、心跳诚实与最近失败截断。

全部离线用例：静态结构断言 + 前端纯逻辑 node --test，不启动服务、不连接真实平台、不发起写请求。
验证规则见 .harness/feature_list.json PROD-17；数据只来自既有 /api/v1/health 与 /api/v1/stats。
"""

import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "web" / "src" / "components" / "OpsPanel.vue"
LOGIC = ROOT / "web" / "src" / "ops" / "health.js"
LOGIC_TEST = ROOT / "web" / "src" / "ops" / "health.test.js"
CLIENT = ROOT / "web" / "src" / "api" / "client.js"
APP = ROOT / "web" / "src" / "App.vue"
BACKEND = ROOT / "src" / "runtime" / "app.py"
CONTRACT = ROOT / "contracts" / "openapi.json"
FROZEN_DEPS = {"vue", "element-plus", "axios", "vite", "@vitejs/plugin-vue", "eslint", "typescript"}
WRITE_CALLS = ("process(", "reply(", "retry(", "confirm(", "setActiveModel(", "createUser(",
               "updateUser(", "createTemplate(", "updateTemplate(", "reorderTemplates(", "summarize(")


def read(path):
    return path.read_text(encoding="utf-8")


class OpsPanelStructureTests(unittest.TestCase):
    def test_component_declares_ops_panel_and_readonly_notice(self):
        text = read(COMPONENT)
        self.assertIn("运维", text)
        self.assertIn("只读", text)
        self.assertIn("深度健康检查", text)
        self.assertIn("formatTime(loadedAt)", text)
        self.assertIn("暂无失败与跟进项", text)
        self.assertIn("健康检查加载中…", text)

    def test_panel_only_reads_health_and_stats(self):
        text = read(COMPONENT)
        self.assertIn("props.client.health()", text)
        self.assertIn("props.client.stats()", text)
        for call in WRITE_CALLS:
            self.assertNotIn("client." + call, text, f"只读面板不得调用写路径 {call}")
        self.assertNotIn("<form", text)
        self.assertNotIn('type="submit"', text)

    def test_logic_covers_eight_probe_faces(self):
        logic = read(LOGIC)
        block = re.search(r"CHECK_LABELS = \{([^}]+)\}", logic).group(1)
        keys = re.findall(r"^\s*([a-z_]+):", block, re.M)
        self.assertEqual(keys, ["database", "database_backend", "adapters", "websocket_clients",
                                "worker_heartbeat", "outbox_pending", "send_failed", "dead"])
        component = read(COMPONENT)
        for func in ("checkRows", "opsStatus", "backlog", "wsClients", "recentFailures", "failureCount"):
            self.assertIn(func, logic)
            self.assertIn(func, component)

    def test_worker_heartbeat_absent_is_not_reported_as_ok(self):
        logic = read(LOGIC)
        self.assertIn('absent: "未部署 Worker"', logic)
        self.assertIn('stale: "心跳过期"', logic)
        self.assertIn('heartbeat === "ok" ? "ok" : "warn"', logic)
        self.assertIn("不冒充正常", read(COMPONENT))

    def test_backend_health_really_probes_database_and_reads_heartbeat(self):
        text = read(BACKEND)
        self.assertIn('repo.store.conn.execute("SELECT 1")', text)
        self.assertIn("read_worker_heartbeat(heartbeat_path())", text)
        self.assertIn("repo.outbox_backlog()", text)
        self.assertIn('"websocket_clients": str(hub.client_count())', text)
        self.assertIn('"status": "ok" if database == "ok" else "degraded"', text)

    def test_recent_failures_come_from_stats_suggestions_and_are_bounded(self):
        logic = read(LOGIC)
        self.assertIn("stats && stats.suggestions", logic)
        self.assertIn("RECENT_FAILURE_LIMIT = 8", logic)
        self.assertIn("b.message_id - a.message_id", logic)
        self.assertIn('retry: "可重试"', logic)
        self.assertIn('manual: "需人工"', logic)
        self.assertIn('receipt_follow_up: "回执待跟进"', logic)

    def test_no_new_routes_or_dependencies(self):
        client = read(CLIENT)
        paths = set(json.loads(read(CONTRACT))["paths"])
        found = set(re.findall(r"['\"](/api/v1/[^'\"]+)['\"]", client))
        self.assertEqual(sorted(found - paths), [])
        logic = read(LOGIC)
        self.assertNotRegex(logic, r"['\"`]/api/v1/")
        for io in ("fetch(", "axios", "XMLHttpRequest", "client."):
            self.assertNotIn(io, logic, f"纯逻辑模块不得自行发起请求 {io}")
        self.assertNotIn("/api/v1/", read(COMPONENT).replace("/api/v1/health", "").replace("/api/v1/stats", ""))
        package = json.loads(read(ROOT / "web" / "package.json"))
        self.assertEqual(set(package["dependencies"]) | set(package["devDependencies"]), FROZEN_DEPS)

    def test_shell_wires_ops_view(self):
        text = read(APP)
        self.assertIn('import OpsPanel from "./components/OpsPanel.vue"', text)
        self.assertIn('{ key: "ops", label: "运维面板"', text)
        self.assertIn("state.activeView === 'ops'", text)
        self.assertIn('<OpsPanel v-else-if', text)

    def test_node_helper_tests_pass(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("未安装 node，跳过前端纯逻辑 node --test")
        proc = subprocess.run([node, "--test", str(LOGIC_TEST)], cwd=ROOT, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(proc.returncode, 0, (proc.stdout + proc.stderr)[-1500:])
        self.assertRegex(proc.stdout + proc.stderr, r"fail 0")

    def test_logic_test_covers_degraded_and_missing_input_branches(self):
        text = read(LOGIC_TEST)
        self.assertGreaterEqual(len(re.findall(r"^test\(", text, re.M)), 8)
        for topic in ("degraded", "absent", "未知", "不修改入参"):
            self.assertIn(topic, text)


if __name__ == "__main__":
    unittest.main()