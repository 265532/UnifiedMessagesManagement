"""PROD-14 批量操作回归：忽略标记表、按条幂等、单条失败隔离、只读批量查询与前端接线。

全部离线用例：内存库 + Mock 装配，不连接真实平台、不向真实用户发送消息。
验证规则见 .harness/feature_list.json PROD-14；契约增量依据 ADR-0007（仅 batch 端点）。
"""

import json
import os
import shutil
import subprocess
import sys
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.core import schema  # noqa: E402
from src.runtime.audit import ACTION_MESSAGE_BATCH, ACTIONS  # noqa: E402
from src.runtime.batch import (  # noqa: E402
    BATCH_ACTIONS,
    MAX_BATCH_SIZE,
    BatchError,
    IgnoreStore,
    clean_request,
    run_batch,
)
from src.runtime.repo import RuntimeRepo  # noqa: E402

try:
    from fastapi.testclient import TestClient
except ImportError:
    TestClient = None

HAS_WEB_FRAMEWORK = TestClient is not None
ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "src" / "runtime" / "app.py"
BATCH = ROOT / "src" / "runtime" / "batch.py"
CONTRACT = ROOT / "contracts" / "openapi.json"
CLIENT = ROOT / "web" / "src" / "api" / "client.js"
WORKBENCH = ROOT / "web" / "src" / "components" / "MessageWorkbench.vue"
LOGIC = ROOT / "web" / "src" / "batch" / "select.js"
LOGIC_TEST = ROOT / "web" / "src" / "batch" / "select.test.js"
ADMIN_USER = "p14-admin"
ADMIN_PASSWORD = "admin-pass-14"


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


def _failed(repo, event_id):
    mid = _insert(repo, event_id)
    _advance(repo, mid, "displayed", "processed", "replying", "send_failed")
    return mid


def _received(repo, event_id):
    """只入库不推进：received 是批量已处理的非法入口态。"""
    return repo.store.insert_inbound(schema.sample_inbound("dingtalk", event_id))["message_id"]


class IgnoreStoreTests(unittest.TestCase):
    def setUp(self):
        self.repo = RuntimeRepo(":memory:")
        self.addCleanup(self.repo.store.close)
        self.ignores = IgnoreStore(self.repo.store.conn, lock=self.repo.lock)

    def test_mark_and_clear_are_idempotent(self):
        mid = _insert(self.repo, "evt-p14-ign-1")
        self.assertFalse(self.ignores.is_ignored(mid))
        self.assertTrue(self.ignores.mark(mid, ADMIN_USER))
        self.assertFalse(self.ignores.mark(mid, ADMIN_USER))
        self.assertTrue(self.ignores.is_ignored(mid))
        self.assertEqual(self.ignores.ignored_ids(), {mid})
        self.assertTrue(self.ignores.clear(mid))
        self.assertFalse(self.ignores.clear(mid))
        self.assertEqual(self.ignores.ignored_ids(), set())

    def test_schema_init_keeps_existing_marks(self):
        mid = _insert(self.repo, "evt-p14-ign-2")
        self.ignores.mark(mid, ADMIN_USER)
        IgnoreStore(self.repo.store.conn, lock=self.repo.lock)
        self.assertTrue(IgnoreStore(self.repo.store.conn, lock=self.repo.lock).is_ignored(mid))

    def test_demo_reset_clears_marks_so_reused_ids_are_not_pre_ignored(self):
        import tempfile

        from src.runtime.demo import DemoRuntime
        from src.runtime.demo_serve import build_demo_adapters
        from src.runtime.hub import EventHub

        with tempfile.TemporaryDirectory() as tmp:
            adapters, _ = build_demo_adapters()
            demo = DemoRuntime(self.repo, EventHub(), adapters,
                               demo_db=str(Path(tmp) / "p14-demo.sqlite3"))
            first = demo.inject("dingtalk", "演示：将被忽略")["message_id"]
            self.ignores.mark(first, ADMIN_USER)
            demo.reset()
            second = demo.inject("dingtalk", "演示：复用 id")["message_id"]
            self.assertEqual(second, first, "演示库 reset 后 id 复用")
            self.assertFalse(self.ignores.is_ignored(second))

    def test_mark_never_touches_message_status_or_version(self):
        mid = _insert(self.repo, "evt-p14-ign-3")
        before = self.repo.get_message(mid)
        self.ignores.mark(mid, ADMIN_USER)
        after = self.repo.get_message(mid)
        self.assertEqual((after["status"], after["version"]), (before["status"], before["version"]))
        self.assertNotIn("UPDATE messages", read(BATCH))
        self.assertIn("message_ignores", read(BATCH))


class CleanRequestTests(unittest.TestCase):
    def test_rejects_bad_action_ids_and_note(self):
        for action, ids, note in (
            ("delete", [1], None),
            ("", [1], None),
            ("process", [], None),
            ("process", "1", None),
            ("process", [0], None),
            ("process", [-1], None),
            ("process", [True], None),
            ("process", ["1"], None),
            ("process", [1.5], None),
            ("process", list(range(1, MAX_BATCH_SIZE + 2)), None),
            ("process", [1], 3),
        ):
            with self.assertRaises(BatchError, msg=f"{action} {ids} {note}"):
                clean_request(action, ids, note)

    def test_dedups_preserving_order_and_trims_note(self):
        action, ids, note = clean_request("process", [3, 1, 3, 2, 1], "  批量处理  ")
        self.assertEqual(action, "process")
        self.assertEqual(ids, [3, 1, 2])
        self.assertEqual(note, "批量处理")
        self.assertIsNone(clean_request("ignore", [1], "   ")[2])
        self.assertEqual(MAX_BATCH_SIZE, 100)
        self.assertEqual(BATCH_ACTIONS, ("process", "retry", "ignore", "unignore", "status"))


class RunBatchTests(unittest.TestCase):
    def setUp(self):
        self.repo = RuntimeRepo(":memory:")
        self.addCleanup(self.repo.store.close)
        self.ignores = IgnoreStore(self.repo.store.conn, lock=self.repo.lock)

    def _run(self, action, ids, note=None):
        self.changes = []
        return run_batch(
            self.repo, self.ignores, action, ids, ADMIN_USER, note=note,
            on_change=lambda kind, item, message: self.changes.append((kind, item["message_id"])),
        )

    def test_process_advances_each_item_and_reports_per_item_result(self):
        first, second = _insert(self.repo, "evt-p14-p-1"), _insert(self.repo, "evt-p14-p-2")
        result = self._run("process", [first, second], note="批量已处理")
        self.assertEqual((result["total"], result["succeeded"], result["failed"]), (2, 2, 0))
        self.assertEqual([item["result"] for item in result["results"]], ["processed", "processed"])
        for mid in (first, second):
            message = self.repo.get_message(mid)
            self.assertEqual(message["status"], "processed")
            self.assertEqual(message["version"], 3)
        self.assertEqual(self.changes, [("process", first), ("process", second)])

    def test_repeat_process_is_idempotent_and_adds_no_history(self):
        mid = _insert(self.repo, "evt-p14-p-3")
        self._run("process", [mid])
        history = self.repo.store.conn.execute(
            "SELECT COUNT(*) AS n FROM message_status_history WHERE message_id = ?", (mid,)
        ).fetchone()["n"]
        again = self._run("process", [mid, mid])
        self.assertEqual(again["total"], 1)
        self.assertEqual(again["results"][0]["result"], "already")
        self.assertEqual(again["succeeded"], 1)
        self.assertEqual(self.changes, [])
        after = self.repo.store.conn.execute(
            "SELECT COUNT(*) AS n FROM message_status_history WHERE message_id = ?", (mid,)
        ).fetchone()["n"]
        self.assertEqual(after, history)

    def test_retry_only_accepts_send_failed_and_treats_replying_as_already(self):
        failed = _failed(self.repo, "evt-p14-r-1")
        sending = _insert(self.repo, "evt-p14-r-2")
        _advance(self.repo, sending, "displayed", "processed", "replying")
        stored = _insert(self.repo, "evt-p14-r-3")
        result = self._run("retry", [failed, sending, stored])
        self.assertEqual([item["result"] for item in result["results"]],
                         ["retrying", "already", "rejected"])
        self.assertEqual((result["succeeded"], result["failed"]), (2, 1))
        self.assertIn("不支持重试", result["results"][2]["reason"])
        self.assertEqual(self.repo.get_message(failed)["status"], "replying")
        self.assertEqual(self.repo.get_message(stored)["status"], "stored")
        self.assertEqual(self.changes, [("retry", failed)])

    def test_one_bad_item_does_not_abort_the_rest(self):
        good = _insert(self.repo, "evt-p14-m-1")
        bad_status = _received(self.repo, "evt-p14-m-2")
        tail = _insert(self.repo, "evt-p14-m-3")
        result = self._run("process", [good, 999999, bad_status, tail])
        self.assertEqual([item["result"] for item in result["results"]],
                         ["processed", "not_found", "rejected", "processed"])
        self.assertEqual((result["total"], result["succeeded"], result["failed"]), (4, 2, 2))
        self.assertEqual(result["results"][1]["status"], None)
        self.assertEqual(result["results"][1]["reason"], "消息不存在")
        self.assertIn("received", result["results"][2]["reason"])
        self.assertEqual(self.repo.get_message(tail)["status"], "processed")
        self.assertEqual(self.repo.get_message(bad_status)["status"], "received")

    def test_already_processed_statuses_report_already_not_a_second_transition(self):
        mid = _failed(self.repo, "evt-p14-m-4")
        result = self._run("process", [mid])
        self.assertEqual(result["results"][0]["result"], "already")
        self.assertEqual(result["succeeded"], 1)
        self.assertEqual(self.repo.get_message(mid)["status"], "send_failed")
        self.assertEqual(self.changes, [])

    def test_ignore_writes_only_the_mark_and_process_clears_it(self):
        mid = _insert(self.repo, "evt-p14-i-1")
        before = self.repo.get_message(mid)
        result = self._run("ignore", [mid])
        self.assertEqual(result["results"][0]["result"], "ignored")
        self.assertTrue(result["results"][0]["ignored"])
        after = self.repo.get_message(mid)
        self.assertEqual((after["status"], after["version"]), (before["status"], before["version"]))
        self.assertEqual(self._run("ignore", [mid])["results"][0]["result"], "already")
        self.assertEqual(self.changes, [])
        self.assertEqual(self._run("process", [mid])["results"][0]["result"], "processed")
        self.assertFalse(self.ignores.is_ignored(mid))

    def test_unignore_restores_terminal_messages_without_touching_status(self):
        mid = _insert(self.repo, "evt-p14-u-1")
        _advance(self.repo, mid, "displayed", "processed", "replying", "replied")
        before = self.repo.get_message(mid)
        self.assertEqual(self._run("ignore", [mid])["results"][0]["result"], "ignored")
        result = self._run("unignore", [mid])
        self.assertEqual(result["results"][0]["result"], "unignored")
        self.assertFalse(result["results"][0]["ignored"])
        after = self.repo.get_message(mid)
        self.assertEqual((after["status"], after["version"]), (before["status"], before["version"]))
        self.assertEqual(self._run("unignore", [mid])["results"][0]["result"], "already")
        self.assertEqual(self.changes, [])

    def test_status_action_is_read_only_and_returns_marks(self):
        marked, plain = _insert(self.repo, "evt-p14-s-1"), _insert(self.repo, "evt-p14-s-2")
        self.ignores.mark(marked, ADMIN_USER)
        before = {mid: dict(self.repo.get_message(mid)) for mid in (marked, plain)}
        result = self._run("status", [marked, plain, 999999])
        self.assertEqual([item["result"] for item in result["results"]], ["ok", "ok", "not_found"])
        self.assertEqual([item["ignored"] for item in result["results"]], [True, False, False])
        self.assertEqual(result["results"][0]["status"], "stored")
        self.assertEqual(self.changes, [])
        for mid, snapshot in before.items():
            self.assertEqual(self.repo.get_message(mid)["version"], snapshot["version"])
            self.assertEqual(self.repo.get_message(mid)["status"], snapshot["status"])

    def test_item_failure_is_isolated_as_rejected(self):
        mid = _insert(self.repo, "evt-p14-x-1")
        tail = _insert(self.repo, "evt-p14-x-2")
        original = self.repo.process

        def boom(message_id, version, note=None):
            if message_id == mid:
                raise RuntimeError("模拟版本冲突")
            return original(message_id, version, note)

        with patch.object(self.repo, "process", side_effect=boom):
            result = self._run("process", [mid, tail])
        self.assertEqual([item["result"] for item in result["results"]], ["rejected", "processed"])
        self.assertEqual(result["results"][0]["reason"], "模拟版本冲突")
        self.assertEqual(self.repo.get_message(tail)["status"], "processed")


@unittest.skipUnless(HAS_WEB_FRAMEWORK, "需要 fastapi/httpx 才能跑 HTTP 用例")
class BatchHttpTests(unittest.TestCase):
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
        self.events = []
        self.sent = []
        self.done = threading.Event()
        hub = EventHub()
        hub.broadcast = self.events.append
        outer = self

        class FakeOutbox:
            def send(self, message_id):
                outer.sent.append(message_id)
                outer.done.set()
                return {"ok": True}

        self.app = create_app(self.repo, hub, outbox=FakeOutbox(), adapters={})
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)
        login = self.client.post("/api/v1/auth/login", json={
            "username": ADMIN_USER, "password": ADMIN_PASSWORD,
        })
        self.assertEqual(login.status_code, 200, login.text)

    def _batch(self, action, ids, **extra):
        return self.client.post("/api/v1/messages/batch",
                                json={"action": action, "message_ids": ids, **extra})

    def _audit_items(self, action=ACTION_MESSAGE_BATCH):
        response = self.client.get("/api/v1/audit", params={"action": action, "limit": 100})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["items"]

    def test_batch_requires_login(self):
        anonymous = TestClient(self.app)
        self.addCleanup(anonymous.close)
        response = anonymous.post("/api/v1/messages/batch",
                                  json={"action": "process", "message_ids": [1]})
        self.assertEqual(response.status_code, 401)

    def test_invalid_requests_return_422(self):
        for body in (
            {"action": "delete", "message_ids": [1]},
            {"action": "process", "message_ids": []},
            {"action": "process", "message_ids": [0]},
            {"action": "process", "message_ids": list(range(1, MAX_BATCH_SIZE + 2))},
            {"action": "process"},
            [],
        ):
            response = self.client.post("/api/v1/messages/batch", json=body)
            self.assertEqual(response.status_code, 422, f"{body} -> {response.status_code}")
            self.assertEqual(response.json()["code"], "validation_error")

    def test_process_batch_audits_every_item_and_broadcasts_changes(self):
        first, second = _insert(self.repo, "evt-p14-h-1"), _insert(self.repo, "evt-p14-h-2")
        response = self._batch("process", [first, second, 999999], note="批量已处理")
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertEqual(payload["action"], "process")
        self.assertEqual((payload["total"], payload["succeeded"], payload["failed"]), (3, 2, 1))
        self.assertEqual([item["message_id"] for item in payload["results"]], [first, second, 999999])
        self.assertEqual([item["result"] for item in payload["results"]],
                         ["processed", "processed", "not_found"])
        items = self._audit_items()
        self.assertEqual({item["object_id"] for item in items}, {str(first), str(second), "999999"})
        self.assertEqual({item["result"] for item in items}, {"processed", "not_found"})
        self.assertEqual([event["type"] for event in self.events], ["message.status_changed"] * 2)
        self.assertEqual(self.sent, [])

    def test_retry_batch_reuses_reply_accepted_event_and_outbox(self):
        failed = _failed(self.repo, "evt-p14-h-3")
        stored = _insert(self.repo, "evt-p14-h-4")
        response = self._batch("retry", [failed, stored])
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual([item["result"] for item in response.json()["results"]],
                         ["retrying", "rejected"])
        self.assertTrue(self.done.wait(5), "批量重试未触发 outbox 发送")
        self.assertEqual(self.sent, [failed])
        self.assertEqual([event["type"] for event in self.events], ["message.reply_accepted"])

    def test_ignore_batch_keeps_status_and_status_action_writes_no_audit(self):
        mid = _insert(self.repo, "evt-p14-h-5")
        before = self.client.get(f"/api/v1/messages/{mid}").json()
        response = self._batch("ignore", [mid])
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["results"][0]["result"], "ignored")
        after = self.client.get(f"/api/v1/messages/{mid}").json()
        self.assertEqual((after["status"], after["version"]), (before["status"], before["version"]))
        self.assertEqual(len(self._audit_items()), 1)
        self.assertEqual(self.events, [])
        read_only = self._batch("status", [mid])
        self.assertEqual(read_only.status_code, 200, read_only.text)
        self.assertTrue(read_only.json()["results"][0]["ignored"])
        self.assertEqual(len(self._audit_items()), 1, "只读 status 动作不得写审计")


class ContractAndWiringTests(unittest.TestCase):
    def test_contract_adds_only_the_approved_batch_route(self):
        contract = json.loads(read(CONTRACT))
        self.assertIn("/api/v1/messages/batch", contract["paths"])
        operation = contract["paths"]["/api/v1/messages/batch"]["post"]
        self.assertEqual(operation["operationId"], "batchMessages")
        self.assertEqual(set(operation["responses"]), {"200", "401", "422"})
        schemas = contract["components"]["schemas"]
        request = schemas["BatchRequest"]["properties"]
        self.assertEqual(request["action"]["enum"], list(BATCH_ACTIONS))
        self.assertEqual(request["message_ids"]["maxItems"], MAX_BATCH_SIZE)
        self.assertEqual(schemas["BatchResult"]["required"],
                         ["action", "total", "succeeded", "failed", "results"])
        self.assertEqual(set(schemas["BatchItemResult"]["required"]),
                         {"message_id", "result", "status", "version", "ignored", "reason"})
        self.assertIn(ACTION_MESSAGE_BATCH, schemas["AuditLogEntry"]["properties"]["action"]["enum"])
        self.assertIn(ACTION_MESSAGE_BATCH, ACTIONS)
        # 冻结口径：PROD-14 自身只新增 batch 一条路由，不给 UnifiedMessage / MessagePage 加字段。
        # 计数是精确 pin：24 为 PROD-14 验收当时，PROD-13 经 ADR-0007 批准新增待办 PATCH 后为 25，
        # PROD-16 经 ADR-0007 批准新增导出清单/CSV、留存配置、清理四条路由后为 31。
        # 口径随契约增量顺延，未放宽断言；此前 PROD-15 后为 27。
        # PROD-20 经 ADR-0008 批准新增建议卡生成/采纳/采纳率三条路由后为 34。
        # PROD-21 经 ADR-0009 批准新增交班简报 4 条路由后为 38。
        # PROD-23 经 ADR-0011 批准新增规则自动化 5 条路由后为 43。
        # PROD-24 经 ADR-0012 批准新增问消息 1 条路由后为 44。
        # PROD-25 经 ADR-0013 批准新增统一事件 6 条路由后为 50。
        self.assertEqual(len(contract["paths"]), 50)
        self.assertNotIn("ignored", schemas["UnifiedMessageBase"]["properties"])
        self.assertEqual(set(schemas["MessagePage"]["properties"]), {"items", "next_cursor", "total"})

    def test_backend_wires_batch_endpoint_and_ignore_store(self):
        text = read(APP)
        self.assertIn('@app.post("/api/v1/messages/batch")', text)
        self.assertIn("IgnoreStore(repo.store.conn", text)
        self.assertIn("ACTION_MESSAGE_BATCH", text)
        self.assertIn("if action in WRITE_ACTIONS:", text)
        self.assertIn("run_batch(", text)

    def test_frontend_wires_batch_route_selection_and_results(self):
        client = read(CLIENT)
        self.assertIn('batch: "/api/v1/messages/batch"', client)
        self.assertIn("batchMessages:", client)
        self.assertIn("message_ids: messageIds", client)
        workbench = read(WORKBENCH)
        for token in ("batch", "runBatch", "batchCounts", "toggleAll", "toggleId", "summarize",
                      'aria-label="批量操作"', 'aria-label="全选当前列表"', "已忽略", "batch-results",
                      'action: "status"', "batchButtons", "ACTION_LABELS", "unignore", "batch-dock"):
            self.assertIn(token, workbench)
        self.assertIn("type=\"checkbox\"", workbench)
        styles = read(ROOT / "web" / "src" / "styles.css")
        self.assertIn(".batch-dock { position: sticky;", styles)
        logic = read(LOGIC)
        for io in ("fetch(", "axios", "client.", "/api/v1/"):
            self.assertNotIn(io, logic, f"纯逻辑模块不得自行发起请求 {io}")

    def test_node_helper_tests_pass(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("未安装 node，跳过前端纯逻辑 node --test")
        proc = subprocess.run([node, "--test", str(LOGIC_TEST)], cwd=ROOT, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(proc.returncode, 0, (proc.stdout + proc.stderr)[-1500:])
        self.assertRegex(proc.stdout + proc.stderr, r"fail 0")

    def test_logic_test_covers_idempotent_and_failure_branches(self):
        import re

        text = read(LOGIC_TEST)
        self.assertGreaterEqual(len(re.findall(r"^test\(", text, re.M)), 10)
        for topic in ("already", "not_found", "rejected", "不修改入参", "已忽略"):
            self.assertIn(topic, text)


if __name__ == "__main__":
    unittest.main()
