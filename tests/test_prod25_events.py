"""PROD-25 跨平台同事件合并离线单测。

覆盖：内容归一化 + 相似度 + 时间窗跨平台聚类；自动扫描（幂等）；手动合并；拆分/解散；
联动处理（stored/displayed → processed 的既有合法流转，其余跳过，不自动回复/确认）；撤销（scan/merge/split，LIFO）；
只读边界（scan/merge/split 不改消息状态）；HTTP 流程/鉴权/校验；契约与前端接线。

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
from src.runtime.auth import is_protected_path  # noqa: E402
from src.runtime.events import (  # noqa: E402
    EventError,
    EventNotFound,
    EventStore,
    clear_events,
    find_clusters,
    normalize_content,
    similarity,
)
from src.runtime.repo import RuntimeRepo  # noqa: E402

try:
    from fastapi.testclient import TestClient
except ImportError:  # pragma: no cover
    TestClient = None

HAS_WEB_FRAMEWORK = TestClient is not None
ROOT = Path(__file__).resolve().parents[1]


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


_SEQ = 0
TEXT_A = "【演示】报销单发票校验失败，请今天下班前给结论。"
TEXT_PRINTER = "三楼打印机报错，错误码 0x80070005"


def seed(repo, text, platform, occurred, sender="演示同事", status="stored"):
    global _SEQ
    _SEQ += 1
    payload = schema.sample_inbound(platform, f"evt-p25-{_SEQ}")
    payload["content"]["text"] = text
    payload["sender"]["display_name"] = sender
    payload["occurred_at"] = occurred
    mid = repo.store.insert_inbound(payload)["message_id"]
    repo.store.update_status(mid, "received", "stored", 0, "ingest", "测试入库")
    current = repo.get_message(mid)
    paths = {
        "displayed": ["stored→displayed"],
        "processed": ["stored→displayed", "displayed→processed"],
        "replying": ["stored→displayed", "displayed→processed", "processed→replying"],
        "replied": ["stored→displayed", "displayed→processed", "processed→replying", "replying→replied"],
        "confirmed": ["stored→displayed", "displayed→processed", "processed→replying", "replying→replied", "replied→confirmed"],
    }
    for step in paths.get(status, []):
        source, target = step.split("→")
        current = repo.store.update_status(mid, source, target, current["version"], "tester", "fixture")
    return mid


def build_repo():
    """m1 feishu 09:00 / m2 dingtalk 12:00 / m6 dingtalk 09:30 同文（跨平台近似重复）；
    m4 dingtalk 09:30 / m5 feishu 10:30 打印机同文；m3 feishu 次日 16:00（超 24h 窗）；m7 feishu 无关。"""
    repo = RuntimeRepo(":memory:")
    ids = {
        "m1": seed(repo, TEXT_A, "feishu", "2026-12-20T09:00:00+08:00"),
        "m2": seed(repo, "报销单发票校验失败，请今天下班前给结论", "dingtalk", "2026-12-20T12:00:00+08:00"),
        "m3": seed(repo, "报销单发票校验失败，请今天下班前给结论。", "feishu", "2026-12-21T16:00:00+08:00"),
        "m4": seed(repo, TEXT_PRINTER, "dingtalk", "2026-12-20T09:30:00+08:00", status="replied"),
        "m5": seed(repo, "三楼打印机报错，错误码 0x80070005！", "feishu", "2026-12-20T10:30:00+08:00"),
        "m6": seed(repo, "报销单发票校验失败，请今天下班前给结论！", "dingtalk", "2026-12-20T09:30:00+08:00", status="displayed"),
        "m7": seed(repo, "本周五下午三点召开项目例会", "feishu", "2026-12-20T09:40:00+08:00"),
    }
    return repo, ids


def message_states(repo):
    rows = repo.store.conn.execute("SELECT id, status, version FROM messages ORDER BY id").fetchall()
    return [(int(row["id"]), row["status"], int(row["version"])) for row in rows]


class NormalizeClusterTests(unittest.TestCase):
    def test_normalize_content(self):
        self.assertEqual(normalize_content("【演示】报销单：发票 校验失败！ "), "报销单发票校验失败")
        self.assertEqual(normalize_content("Hello, WORLD!"), "helloworld")
        self.assertEqual(normalize_content(None), "")
        self.assertEqual(normalize_content("A B C"), "abc")

    def test_similarity(self):
        a = normalize_content(TEXT_A)
        b = normalize_content("报销单发票校验失败，请今天下班前给结论")
        self.assertEqual(similarity(a, a), 1.0)
        self.assertEqual(similarity(a, b), 1.0, "归一化后相等 → 1.0")
        self.assertEqual(similarity("报销单发票校验失败", "报销单发票校验失败请今天下班前给结论"), 1.0, "互相包含 → 1.0")
        self.assertGreater(similarity("报销单发票校验失败请今天下班前给结论", "报销单发票校验失败请在今天下班前给结论"), 0.8)
        self.assertLess(similarity(a, normalize_content(TEXT_PRINTER)), 0.8)
        self.assertEqual(similarity("", a), 0.0)

    def test_find_clusters_cross_platform_and_time_window(self):
        repo, ids = build_repo()
        self.addCleanup(repo.store.close)
        messages = [repo.get_message(mid) for mid in ids.values()]
        clusters = find_clusters(messages, window_hours=24)
        as_sets = sorted(sorted(item["message_id"] for item in cluster) for cluster in clusters)
        self.assertEqual(as_sets, sorted([sorted([ids["m1"], ids["m2"], ids["m6"]]), sorted([ids["m4"], ids["m5"]])]))
        narrow = find_clusters(messages, window_hours=1)
        narrow_sets = sorted(sorted(item["message_id"] for item in cluster) for cluster in narrow)
        self.assertEqual(narrow_sets, sorted([sorted([ids["m1"], ids["m6"]]), sorted([ids["m4"], ids["m5"]])]),
                         "1 小时窗排除 12:00 的 m2（距 m1 3h）")
        self.assertEqual(find_clusters(messages, window_hours=0), [])

    def test_find_clusters_requires_multiple_platforms(self):
        same_platform = [
            {"message_id": 1, "platform": "feishu", "occurred_at": "2026-12-20T09:00:00+08:00", "content": {"text": "同一通知"}},
            {"message_id": 2, "platform": "feishu", "occurred_at": "2026-12-20T09:10:00+08:00", "content": {"text": "同一通知"}},
        ]
        self.assertEqual(find_clusters(same_platform), [], "同平台不自动合并（由手动合并处理）")
        self.assertEqual(find_clusters([]), [])


class EventStoreTests(unittest.TestCase):
    def setUp(self):
        self.repo, self.ids = build_repo()
        self.addCleanup(self.repo.store.close)
        self.store = EventStore(self.repo)

    def scan(self, window_hours=24):
        return self.store.scan(window_hours=window_hours, actor="admin")

    def test_scan_creates_unified_events_across_platforms(self):
        result = self.scan()
        self.assertEqual(result["scanned"], 7)
        self.assertEqual(result["groups_created"], 2)
        self.assertEqual(len(result["groups"]), 2)
        listed = self.store.list_events()
        self.assertEqual(listed["total"], 2)
        by_platforms = {tuple(event["platforms"]): event for event in listed["items"]}
        reimburse = by_platforms[("dingtalk", "feishu")]
        self.assertEqual(reimburse["source"], "auto")
        self.assertEqual(reimburse["created_by"], "admin")
        self.assertEqual(reimburse["member_count"], 3)
        self.assertEqual(sorted(member["message_id"] for member in reimburse["members"]),
                         sorted([self.ids["m1"], self.ids["m2"], self.ids["m6"]]))
        for member in reimburse["members"]:
            self.assertEqual(member["link_source"], "auto")
            for field in ("message_id", "platform", "sender_name", "status", "occurred_at", "content_excerpt"):
                self.assertIn(field, member)
        self.assertIn("报销单发票校验失败", reimburse["title"])

    def test_scan_is_idempotent_for_grouped_messages(self):
        self.scan()
        second = self.scan()
        self.assertEqual(second["scanned"], 2, "只剩 m3 与 m7 未归组")
        self.assertEqual(second["groups_created"], 0)
        self.assertEqual(self.store.list_events()["total"], 2)

    def test_scan_window_excludes_far_duplicate(self):
        result = self.scan(window_hours=1)
        self.assertEqual(result["groups_created"], 2)
        listed = self.store.list_events()
        all_members = sorted(member["message_id"] for event in listed["items"] for member in event["members"])
        self.assertEqual(all_members, sorted([self.ids["m1"], self.ids["m6"], self.ids["m4"], self.ids["m5"]]))
        self.assertNotIn(self.ids["m2"], all_members)
        self.assertEqual(len(listed["items"][1]["members"]), 2)

    def test_scan_does_not_change_message_state(self):
        before = message_states(self.repo)
        self.scan()
        self.assertEqual(message_states(self.repo), before)

    def test_scan_validates_window(self):
        for bad in (0, 169, "24", True, 1.5):
            with self.assertRaises(EventError, msg=str(bad)):
                self.store.scan(window_hours=bad)

    def test_merge_ungrouped_messages_manually(self):
        merged = self.store.merge([self.ids["m3"], self.ids["m7"]], title="手动：报销催办", actor="ops")
        self.assertEqual(merged["source"], "manual")
        self.assertEqual(merged["title"], "手动：报销催办")
        self.assertEqual(merged["member_count"], 2)
        self.assertEqual(sorted(member["message_id"] for member in merged["members"]), sorted([self.ids["m3"], self.ids["m7"]]))
        self.assertEqual(merged["created_by"], "ops")
        self.assertTrue(all(member["link_source"] == "manual" for member in merged["members"]))
        self.assertEqual(self.store.list_events()["total"], 1)

    def test_merge_default_title_and_validation(self):
        merged = self.store.merge([self.ids["m3"], self.ids["m7"]])
        self.assertIn("报销单发票校验失败", merged["title"])
        self.assertLessEqual(len(merged["title"]), 40)
        with self.assertRaises(EventError):
            self.store.merge([self.ids["m2"]])
        with self.assertRaises(EventError):
            self.store.merge([self.ids["m2"], self.ids["m2"]])
        with self.assertRaises(EventError):
            self.store.merge([self.ids["m2"], 99999])
        with self.assertRaises(EventError):
            self.store.merge([self.ids["m2"], self.ids["m4"]], title="x" * 61)
        with self.assertRaises(EventError):
            self.store.merge("not-a-list")
        with self.assertRaises(EventError):
            self.store.merge([True, self.ids["m2"]])
        with self.assertRaises(EventError):
            self.store.merge([self.ids["m2"], self.ids["m3"]])
        merged_ok = self.store.merge([self.ids["m1"], self.ids["m2"]])
        self.assertEqual(merged_ok["member_count"], 2)

    def test_split_keeps_group_and_dissolves_when_under_two(self):
        self.scan()
        event = next(e for e in self.store.list_events()["items"] if e["member_count"] == 3)
        event_id = event["event_id"]
        result = self.store.split(event_id, [self.ids["m2"]], actor="ops")
        self.assertFalse(result["dissolved"])
        self.assertEqual(result["removed"], [self.ids["m2"]])
        self.assertEqual(result["event"]["member_count"], 2)
        self.assertEqual(sorted(m["message_id"] for m in result["event"]["members"]), sorted([self.ids["m1"], self.ids["m6"]]))
        result2 = self.store.split(event_id, [self.ids["m1"]])
        self.assertTrue(result2["dissolved"])
        self.assertIsNone(result2["event"])
        ids_left = {e["event_id"] for e in self.store.list_events()["items"]}
        self.assertNotIn(event_id, ids_left)
        # 剩余成员回到未归组：m6、m1 可再被手动合并
        merged = self.store.merge([self.ids["m1"], self.ids["m6"]])
        self.assertEqual(merged["member_count"], 2)

    def test_split_validation(self):
        self.scan()
        event = next(e for e in self.store.list_events()["items"] if e["member_count"] == 3)
        with self.assertRaises(EventNotFound):
            self.store.split(999, [self.ids["m1"]])
        with self.assertRaises(EventError):
            self.store.split(event["event_id"], [])
        with self.assertRaises(EventError):
            self.store.split(event["event_id"], [self.ids["m3"]], )
        with self.assertRaises(EventError):
            self.store.split(event["event_id"], [self.ids["m1"], 123456])

    def test_process_links_all_processable_members(self):
        self.scan()
        event = next(e for e in self.store.list_events()["items"] if e["member_count"] == 3)
        result = self.store.process(event["event_id"])
        self.assertEqual(sorted(result["processed"]), sorted([self.ids["m1"], self.ids["m2"], self.ids["m6"]]))
        self.assertEqual(result["skipped"], [])
        for message_id in result["processed"]:
            self.assertEqual(self.repo.get_message(message_id)["status"], "processed")
        self.assertTrue(all(member["status"] == "processed" for member in result["event"]["members"]))

    def test_process_skips_non_processable_and_does_not_force(self):
        self.scan()
        printer = next(e for e in self.store.list_events()["items"] if len(e["platforms"]) == 2 and e["member_count"] == 2)
        before = message_states(self.repo)
        result = self.store.process(printer["event_id"])
        self.assertEqual(result["processed"], [self.ids["m5"]])
        self.assertEqual(result["skipped"], [{"message_id": self.ids["m4"], "status": "replied"}])
        self.assertEqual(self.repo.get_message(self.ids["m4"])["status"], "replied", "不可处理成员必须保持原状态")
        self.assertEqual(self.repo.get_message(self.ids["m5"])["status"], "processed")
        after = message_states(self.repo)
        self.assertEqual(sum(1 for a, b in zip(before, after) if a != b), 1, "仅可处理成员发生状态变化")

    def test_process_is_idempotent_and_validates(self):
        self.scan()
        event = next(e for e in self.store.list_events()["items"] if e["member_count"] == 3)
        self.store.process(event["event_id"])
        again = self.store.process(event["event_id"])
        self.assertEqual(again["processed"], [])
        self.assertEqual(len(again["skipped"]), 3)
        self.assertTrue(all(item["status"] == "processed" for item in again["skipped"]))
        with self.assertRaises(EventNotFound):
            self.store.process(999)

    def test_undo_merge_dissolves_group(self):
        merged = self.store.merge([self.ids["m3"], self.ids["m7"]])
        result = self.store.undo()
        self.assertTrue(result["undone"])
        self.assertEqual(result["op"], "merge")
        self.assertEqual(self.store.list_events()["total"], 0)
        self.assertEqual(self.store.undo()["undone"], False)

    def test_undo_split_restores_group_members(self):
        self.scan()
        event = next(e for e in self.store.list_events()["items"] if e["member_count"] == 3)
        self.store.split(event["event_id"], [self.ids["m2"]])
        self.assertEqual(self.store.get_event(event["event_id"])["member_count"], 2)
        result = self.store.undo()
        self.assertTrue(result["undone"])
        self.assertEqual(result["op"], "split")
        self.assertEqual(result["event_ids"], [event["event_id"]])
        restored = self.store.get_event(event["event_id"])
        self.assertEqual(restored["member_count"], 3)
        self.assertEqual(sorted(m["message_id"] for m in restored["members"]),
                         sorted([self.ids["m1"], self.ids["m2"], self.ids["m6"]]))
        self.assertEqual(restored["source"], "auto")

    def test_undo_dissolved_split_restores_event(self):
        self.scan()
        event = next(e for e in self.store.list_events()["items"] if e["member_count"] == 2)
        event_id = event["event_id"]
        self.store.split(event_id, [self.ids["m4"]])
        self.assertFalse(any(e["event_id"] == event_id for e in self.store.list_events()["items"]))
        result = self.store.undo()
        self.assertTrue(result["undone"])
        restored = self.store.get_event(event_id)
        self.assertEqual(restored["member_count"], 2)
        self.assertEqual(restored["source"], "auto")

    def test_undo_scan_removes_generated_groups_and_lifo(self):
        self.scan()
        self.assertEqual(self.store.list_events()["total"], 2)
        merged = self.store.merge([self.ids["m3"], self.ids["m7"]])
        undone_merge = self.store.undo()
        self.assertEqual(undone_merge["op"], "merge")
        self.assertEqual(self.store.list_events()["total"], 2)
        undone_scan = self.store.undo()
        self.assertEqual(undone_scan["op"], "scan")
        self.assertEqual(self.store.list_events()["total"], 0)
        self.assertFalse(self.store.undo()["undone"])

    def test_undo_without_ops(self):
        result = self.store.undo()
        self.assertEqual(result, {"undone": False, "op": None, "event_ids": [], "events": []})

    def test_clear_events(self):
        self.scan()
        cleared = clear_events(self.repo.store.conn, lock=self.repo.lock)
        self.assertEqual(cleared, 2)
        self.assertEqual(self.store.list_events()["total"], 0)
        self.assertEqual(self.store.scan()["groups_created"], 2, "清空后可重新扫描")

    def test_events_source_only_uses_legal_process(self):
        source = read(ROOT / "src" / "runtime" / "events.py")
        for token in ("event", "message_id", "normalize_content", "find_clusters", "repo.process", "stored", "displayed"):
            self.assertIn(token, source)
        for forbidden in ("accept_reply", "confirm_ack", "UPDATE messages", "INSERT INTO outbox",
                          "INSERT INTO messages", "client.reply", "send_message", "UPDATE audit_log"):
            self.assertNotIn(forbidden, source)


class EventContractTests(unittest.TestCase):
    EVENT_PATHS = ("/api/v1/events", "/api/v1/events/scan", "/api/v1/events/merge", "/api/v1/events/undo",
                   "/api/v1/events/{eventId}/split", "/api/v1/events/{eventId}/process")

    def test_event_routes_are_session_protected(self):
        for path in self.EVENT_PATHS:
            self.assertTrue(is_protected_path(path), path)

    def test_contract_registers_six_paths_and_ten_schemas(self):
        contract = json.loads(read(ROOT / "contracts" / "openapi.json"))
        paths = contract["paths"]
        self.assertEqual(len(paths), 50)
        self.assertEqual(len(contract["components"]["schemas"]), 93)
        self.assertEqual(set(paths["/api/v1/events"]), {"get"})
        self.assertEqual(set(paths["/api/v1/events/scan"]), {"post"})
        self.assertEqual(set(paths["/api/v1/events/merge"]), {"post"})
        self.assertEqual(set(paths["/api/v1/events/undo"]), {"post"})
        self.assertEqual(set(paths["/api/v1/events/{eventId}/split"]), {"post"})
        self.assertEqual(set(paths["/api/v1/events/{eventId}/process"]), {"post"})
        schemas = contract["components"]["schemas"]
        for name in ("EventMember", "EventGroup", "EventList", "EventScanRequest", "EventScanResult",
                     "EventMergeRequest", "EventSplitRequest", "EventSplitResult",
                     "EventProcessResult", "EventUndoResult"):
            self.assertIn(name, schemas)
        self.assertEqual(schemas["EventScanRequest"]["properties"]["window_hours"]["default"], 24)
        self.assertEqual(schemas["EventScanRequest"]["properties"]["window_hours"]["maximum"], 168)
        self.assertEqual(schemas["EventGroup"]["properties"]["source"]["enum"], ["auto", "manual"])
        self.assertIn("message_id", schemas["EventMember"]["required"])
        self.assertEqual(schemas["EventMergeRequest"]["properties"]["message_ids"]["minItems"], 2)

    def test_app_wires_event_store_and_routes(self):
        source = read(ROOT / "src" / "runtime" / "app.py")
        for token in ("EventStore", "/api/v1/events", "/api/v1/events/scan", "/api/v1/events/merge",
                      "/api/v1/events/undo", "/api/v1/events/{event_id}/split", "/api/v1/events/{event_id}/process",
                      "events.scan(", "events.merge(", "events.split(", "events.process(", "events.undo(",
                      "EventError", "EventNotFound", "events = EventStore(repo)"):
            self.assertIn(token, source)
        demo = read(ROOT / "src" / "runtime" / "demo.py")
        self.assertIn("clear_events", demo)

    def test_client_exposes_event_methods(self):
        client = read(ROOT / "web" / "src" / "api" / "client.js")
        contract = json.loads(read(ROOT / "contracts" / "openapi.json"))
        for route in self.EVENT_PATHS:
            self.assertIn(f'"{route}"', client)
            self.assertIn(route, contract["paths"])
        for method in ("listEvents:", "scanEvents:", "mergeEvents:", "splitEvent:", "processEvent:", "undoEvent:"):
            self.assertIn(method, client)
        self.assertIn("eventId", client)

    def test_event_center_frontend_wiring(self):
        panel = read(ROOT / "web" / "src" / "components" / "EventCenter.vue")
        for token in ("统一事件", "跨平台同事件合并", "内容归一化", "时间窗", "扫描近似重复", "手动合并",
                      "合并所选", "联动处理", "拆分", "撤销上一步", "未归组消息", "自动聚合",
                      "不自动回复", "不自动确认", "message_id", "listEvents", "scanEvents", "mergeEvents",
                      "splitEvent", "processEvent", "undoEvent", "emit('select'"):
            self.assertIn(token, panel)
        app = read(ROOT / "web" / "src" / "App.vue")
        for token in ('import EventCenter from "./components/EventCenter.vue"', 'label: "统一事件"',
                      "EVENT_VIEW", "state.activeView === 'events'", "<EventCenter", "views[10]", "views[11]"):
            self.assertIn(token, app)
        styles = read(ROOT / "web" / "src" / "styles.css")
        for token in (".event-page", ".event-list", ".event-members", ".event-merge-row", ".event-process-result"):
            self.assertIn(token, styles)

    def test_adr_0013_and_freeze_exist(self):
        adr = read(ROOT / "docs" / "design" / "adr" / "0013-cross-platform-event-merge.md")
        for token in ("PROD-25", "/api/v1/events", "event_ops", "继续"):
            self.assertIn(token, adr)
        features = json.loads(read(ROOT / ".harness" / "feature_list.json"))
        task = next(item for item in features["features"] if item["id"] == "PROD-25")
        self.assertTrue(task["verification"]["ready"])
        self.assertIn("tests.test_prod25_events", " ".join(task["verification"]["commands"]))


@unittest.skipUnless(HAS_WEB_FRAMEWORK, "解释器缺少 Web 框架测试客户端，跳过 HTTP 流程用例")
class EventHttpTests(unittest.TestCase):
    def setUp(self):
        from src.runtime.app import create_app
        from src.runtime.hub import EventHub

        self.repo, self.ids = build_repo()
        self.addCleanup(self.repo.store.close)
        self.env = patch.dict(os.environ, {"UM_ADMIN_USERNAME": "event-admin", "UM_ADMIN_PASSWORD": "placeholder-password"})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.app = create_app(self.repo, EventHub(), outbox=None, adapters={})
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)
        login = self.client.post("/api/v1/auth/login", json={"username": "event-admin", "password": "placeholder-password"})
        self.assertEqual(login.status_code, 200)

    def scan(self, **body):
        response = self.client.post("/api/v1/events/scan", json=body)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_scan_list_process_merge_split_undo_flow(self):
        scanned = self.scan(window_hours=24)
        self.assertEqual(scanned["groups_created"], 2)
        self.assertEqual(scanned["scanned"], 7)
        listed = self.client.get("/api/v1/events").json()
        self.assertEqual(listed["total"], 2)
        printer = next(event for event in listed["items"] if event["member_count"] == 2)
        processed = self.client.post(f"/api/v1/events/{printer['event_id']}/process")
        self.assertEqual(processed.status_code, 200)
        self.assertEqual(processed.json()["processed"], [self.ids["m5"]])
        self.assertEqual(processed.json()["skipped"], [{"message_id": self.ids["m4"], "status": "replied"}])

        merged = self.client.post("/api/v1/events/merge", json={"message_ids": [self.ids["m3"], self.ids["m7"]], "title": "手动合并"})
        self.assertEqual(merged.status_code, 200)
        group3 = merged.json()
        self.assertEqual(group3["source"], "manual")
        self.assertEqual(self.client.get("/api/v1/events").json()["total"], 3)

        split = self.client.post(f"/api/v1/events/{group3['event_id']}/split", json={"message_ids": [self.ids["m7"]]})
        self.assertEqual(split.status_code, 200)
        self.assertTrue(split.json()["dissolved"])
        self.assertIsNone(split.json()["event"])
        self.assertEqual(self.client.get("/api/v1/events").json()["total"], 2)

        undo_split = self.client.post("/api/v1/events/undo", json={}).json()
        self.assertTrue(undo_split["undone"])
        self.assertEqual(undo_split["op"], "split")
        self.assertEqual(len(undo_split["events"]), 1)
        self.assertEqual(undo_split["events"][0]["member_count"], 2)
        self.assertEqual(self.client.get("/api/v1/events").json()["total"], 3)

        undo_merge = self.client.post("/api/v1/events/undo", json={}).json()
        self.assertEqual(undo_merge["op"], "merge")
        self.assertEqual(self.client.get("/api/v1/events").json()["total"], 2)

        undo_scan = self.client.post("/api/v1/events/undo", json={}).json()
        self.assertEqual(undo_scan["op"], "scan")
        self.assertEqual(self.client.get("/api/v1/events").json()["total"], 0)

        self.assertFalse(self.client.post("/api/v1/events/undo", json={}).json()["undone"])

    def test_scan_is_read_only_for_messages(self):
        before = message_states(self.repo)
        self.scan()
        self.assertEqual(message_states(self.repo), before)
        self.client.get("/api/v1/events")
        self.assertEqual(message_states(self.repo), before)

    def test_validation_422_and_404(self):
        self.assertEqual(self.client.post("/api/v1/events/scan", json={"window_hours": 0}).status_code, 422)
        self.assertEqual(self.client.post("/api/v1/events/scan", json={"window_hours": 169}).status_code, 422)
        self.assertEqual(self.client.post("/api/v1/events/scan", json={"window_hours": "24"}).status_code, 422)
        self.assertEqual(self.client.post("/api/v1/events/scan", json={"extra": 1}).status_code, 422)
        self.assertEqual(self.client.post("/api/v1/events/merge", json={"message_ids": [self.ids["m3"]]}).status_code, 422)
        self.assertEqual(self.client.post("/api/v1/events/merge", json={"message_ids": [99999, self.ids["m3"]]}).status_code, 422)
        self.assertEqual(self.client.post("/api/v1/events/merge", json={"message_ids": [self.ids["m3"], self.ids["m7"]], "x": 1}).status_code, 422)
        self.assertEqual(self.client.post("/api/v1/events/999/split", json={"message_ids": [1]}).status_code, 404)
        self.assertEqual(self.client.post("/api/v1/events/999/process").status_code, 404)
        self.assertEqual(self.client.post("/api/v1/events/undo", json={"x": 1}).status_code, 422)
        self.scan()
        event = self.client.get("/api/v1/events").json()["items"][0]
        self.assertEqual(self.client.post(f"/api/v1/events/{event['event_id']}/split", json={"message_ids": []}).status_code, 422)
        self.assertEqual(self.client.post(f"/api/v1/events/{event['event_id']}/split", json={"message_ids": [99999]}).status_code, 422)

    def test_routes_require_session(self):
        from src.runtime.app import create_app
        from src.runtime.hub import EventHub

        anonymous = TestClient(create_app(self.repo, EventHub(), outbox=None, adapters={}))
        self.addCleanup(anonymous.close)
        self.assertEqual(anonymous.get("/api/v1/events").status_code, 401)
        self.assertEqual(anonymous.post("/api/v1/events/scan", json={}).status_code, 401)
        self.assertEqual(anonymous.post("/api/v1/events/merge", json={"message_ids": [1, 2]}).status_code, 401)
        self.assertEqual(anonymous.post("/api/v1/events/undo", json={}).status_code, 401)
        self.assertEqual(anonymous.post("/api/v1/events/1/split", json={"message_ids": [1]}).status_code, 401)
        self.assertEqual(anonymous.post("/api/v1/events/1/process").status_code, 401)

    def test_agent_can_use_event_center(self):
        made = self.client.post("/api/v1/users", json={
            "username": "event-agent", "password": "placeholder-password", "role": "agent", "display_name": "值班员",
        })
        self.assertEqual(made.status_code, 201)
        agent = TestClient(self.app)
        self.addCleanup(agent.close)
        self.assertEqual(agent.post("/api/v1/auth/login", json={"username": "event-agent", "password": "placeholder-password"}).status_code, 200)
        self.assertEqual(agent.get("/api/v1/events").status_code, 200)
        self.assertEqual(agent.post("/api/v1/events/scan", json={}).status_code, 200)
        self.assertEqual(agent.post("/api/v1/events/merge", json={"message_ids": [self.ids["m3"], self.ids["m7"]]}).status_code, 200)


if __name__ == "__main__":
    unittest.main()
