"""PROD-18 站内通知中心回归：四类提醒、共用 WS 事件源、已读持久化、超期取服务端真值。

全部离线用例：内存库 + Mock 装配，不连接真实平台、不向真实用户发送消息。
「超期」不自造截止时间，只认服务端 stats.suggestions 的 receipt_follow_up（replied + 回执超时），
本文件用真实 store + FeedbackTracker 超时补偿产出该建议，再由 HTTP /stats 复核前端读到的字段。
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
from src.core.feedback import FEEDBACK_TIMEOUT_SECONDS  # noqa: E402
from src.runtime.repo import RuntimeRepo  # noqa: E402
from src.runtime.stats import build_stats  # noqa: E402

try:
    from fastapi.testclient import TestClient
except ImportError:
    TestClient = None

HAS_WEB_FRAMEWORK = TestClient is not None
ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "contracts" / "openapi.json"
CLIENT = ROOT / "web" / "src" / "api" / "client.js"
APP = ROOT / "web" / "src" / "App.vue"
LOGIC = ROOT / "web" / "src" / "notify" / "center.js"
LOGIC_TEST = ROOT / "web" / "src" / "notify" / "center.test.js"
COMPONENT = ROOT / "web" / "src" / "components" / "NotificationCenter.vue"
STYLES = ROOT / "web" / "src" / "styles.css"
DESKTOP = ROOT / "web" / "src" / "notify" / "desktop.js"
ADMIN_USER = "p18-admin"
ADMIN_PASSWORD = "admin-pass-18"
OVERDUE_KIND = "receipt_follow_up"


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


def _replied(repo, event_id):
    mid = _insert(repo, event_id)
    _advance(repo, mid, "displayed", "processed", "replying", "replied")
    return mid


def _expire(repo):
    """把回执超时补偿的时钟推到阈值之外，产出真实 receipt_timeout 失败记录。"""
    future = datetime.now(timezone.utc) + timedelta(seconds=FEEDBACK_TIMEOUT_SECONDS + 60)
    return repo.feedback.compensate_timeout(now=future.isoformat(), statuses=("replied",))


def _overdue(stats):
    return [item for item in stats["suggestions"] if item["kind"] == OVERDUE_KIND]


class OverdueSourceTests(unittest.TestCase):
    """超期提醒的事实源：服务端 replied + receipt_timeout，不是前端推算的截止时间。"""

    def setUp(self):
        self.repo = RuntimeRepo(":memory:")
        self.addCleanup(self.repo.store.close)

    def test_replied_with_receipt_timeout_yields_receipt_follow_up(self):
        mid = _replied(self.repo, "evt-p18-od-1")
        report = _expire(self.repo)
        self.assertEqual(report["receipt_timeouts"], [mid])
        items = _overdue(build_stats(self.repo))
        self.assertEqual([item["message_id"] for item in items], [mid])
        self.assertEqual(items[0]["status"], "replied")
        self.assertTrue(items[0]["reason"])

    def test_replied_without_timeout_has_no_overdue_suggestion(self):
        _replied(self.repo, "evt-p18-od-2")
        stats = build_stats(self.repo)
        self.assertEqual(stats["awaiting_receipt"], 1)
        self.assertEqual(_overdue(stats), [], "未超时不得凭空产生超期提醒")

    def test_confirmed_message_drops_out_of_overdue(self):
        mid = _replied(self.repo, "evt-p18-od-3")
        _expire(self.repo)
        self.assertEqual(len(_overdue(build_stats(self.repo))), 1)
        _advance(self.repo, mid, "confirmed")
        self.assertEqual(_overdue(build_stats(self.repo)), [], "回执确认后超期提醒应消失")

    def test_other_suggestion_kinds_are_not_overdue(self):
        _insert(self.repo, "evt-p18-od-4")
        failed = _insert(self.repo, "evt-p18-od-5")
        _advance(self.repo, failed, "displayed", "processed", "replying", "send_failed")
        kinds = {item["kind"] for item in build_stats(self.repo)["suggestions"]}
        self.assertEqual(kinds, {"pending_process", "retry"})
        self.assertNotIn(OVERDUE_KIND, kinds)


@unittest.skipUnless(HAS_WEB_FRAMEWORK, "需要 fastapi/httpx 才能跑 HTTP 用例")
class StatsHttpTests(unittest.TestCase):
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

    def test_stats_endpoint_serves_fields_the_center_reads(self):
        mid = _replied(self.repo, "evt-p18-http-1")
        _expire(self.repo)
        response = self.client.get("/api/v1/stats")
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        items = _overdue(payload)
        self.assertEqual([item["message_id"] for item in items], [mid])
        self.assertEqual(set(items[0]), {"message_id", "platform", "status", "kind", "reason"})
        self.assertIsInstance(payload["cursor"], int)

    def test_stats_read_does_not_change_message_or_write_audit(self):
        mid = _replied(self.repo, "evt-p18-http-2")
        _expire(self.repo)
        before = self.client.get(f"/api/v1/messages/{mid}").json()
        self.client.get("/api/v1/stats")
        after = self.client.get(f"/api/v1/messages/{mid}").json()
        self.assertEqual((after["status"], after["version"]), (before["status"], before["version"]))
        audit = self.client.get("/api/v1/audit", params={"limit": 100}).json()["items"]
        self.assertEqual([item for item in audit if item["action"].startswith("message.")], [])


class CenterLogicTests(unittest.TestCase):
    def test_center_shares_the_desktop_event_map(self):
        text = read(LOGIC)
        self.assertIn('import { EVENT_TO_REMINDER } from "./desktop.js";', text)
        self.assertIn("EVENT_TO_REMINDER[event.type]", text)
        desktop = read(DESKTOP)
        for event in ("message.created", "message.send_failed", "message.status_changed"):
            self.assertIn(f'"{event}"', desktop)

    def test_center_ignores_desktop_switches_and_permission(self):
        text = read(LOGIC)
        for token in ("permissionOf", "new Notification(", "Notification.permission",
                      "requestPermission", "notifyPrefs", "loadPrefs"):
            self.assertNotIn(token, text, f"站内通道不得依赖桌面通知开关/权限 {token}")

    def test_center_covers_four_kinds_with_labels(self):
        text = read(LOGIC)
        self.assertIn('export const CENTER_KINDS = ["new_message", "send_failed", "receipt_overdue", "receipt_pending"];', text)
        for label in ("新消息", "失败", "超期", "回执"):
            self.assertIn(f'"{label}"', text)

    def test_receipt_reminder_only_for_replied_and_confirmed(self):
        text = read(LOGIC)
        self.assertIn('export const RECEIPT_STATUSES = ["replied", "confirmed"];', text)
        self.assertIn('!RECEIPT_STATUSES.includes(message.status)', text)

    def test_overdue_comes_from_server_suggestion_kind(self):
        text = read(LOGIC)
        self.assertIn(f'export const OVERDUE_SUGGESTION_KIND = "{OVERDUE_KIND}";', text)
        self.assertIn("item.kind === OVERDUE_SUGGESTION_KIND", text)
        # PROD-13 落地后待办超期同样只认服务端建议类型；前端仍不得自造截止时间。
        self.assertIn('export const TODO_DUE_SUGGESTION_KIND = "todo_due";', text)
        self.assertIn("item.kind === TODO_DUE_SUGGESTION_KIND", text)
        for token in ("new Date(", "Date.now("):
            self.assertNotIn(token, text, "超期判定不得在前端自造截止时间")

    def test_read_state_persists_to_local_storage_with_caps(self):
        text = read(LOGIC)
        self.assertIn('export const READ_STORAGE_KEY = "umm.notify.read";', text)
        self.assertIn("localStorage", text)
        self.assertIn("export const MAX_ENTRIES = 100;", text)
        self.assertIn("export const MAX_READ_KEYS = 400;", text)
        for token in ("loadRead", "saveRead", "markRead", "markAllRead", "unreadCount", "mergeEntries"):
            self.assertIn(f"export function {token}", text)

    def test_logic_module_is_pure_and_offline(self):
        text = read(LOGIC)
        for io in ("fetch(", "axios", "XMLHttpRequest", "WebSocket", "/api/v1/"):
            self.assertNotIn(io, text, f"纯逻辑模块不得自行发起请求 {io}")
        self.assertNotRegex(text, r"(?:status|state)\s*[:=]\s*['\"]replied['\"]")

    def test_component_renders_center_list_and_emits_jump(self):
        text = read(COMPONENT)
        self.assertIn("通知中心", text)
        self.assertIn('defineEmits(["select", "read-all"])', text)
        self.assertIn("emit('select', item)", text)
        self.assertIn("emit('read-all')", text)
        for token in ("CENTER_KINDS", "CENTER_LABELS", "nc-list", "nc-item", "暂无通知", "readSet"):
            self.assertIn(token, text)

    def test_shell_wires_center_on_the_same_ws_entry(self):
        text = read(APP)
        self.assertIn('import NotificationCenter from "./components/NotificationCenter.vue";', text)
        self.assertIn('import { createNotificationCenter } from "./notify/center.js";', text)
        self.assertIn("notifyCenter.onEvent(event);", text)
        self.assertIn("<NotificationCenter", text)
        self.assertIn('@select="openNotification"', text)
        self.assertIn('@read-all="clearBadge"', text)
        # 单一 WS 入口：桌面通知与站内通知都从 upsertFromEvent 分流，不另开事件通道。
        self.assertEqual(text.count("createStream("), 1)
        self.assertIn("onEvent: upsertFromEvent", text)
        body = text[text.index("function upsertFromEvent"):]
        self.assertIn("handleNotifyEvent(event);", body[:200])
        notify = text[text.index("function handleNotifyEvent"):]
        self.assertIn("notifyFromEvent(event, notifyPrefs)", notify[:300])
        self.assertIn("notifyCenter.onEvent(event);", notify[:300])

    def test_clicking_a_notification_jumps_back_to_the_message(self):
        text = read(APP)
        body = text[text.index("function openNotification"):]
        self.assertIn("notifyCenter.markRead(item.key);", body[:300])
        self.assertIn("selectMessage(item.messageId);", body[:300])
        state = read(ROOT / "web" / "src" / "store" / "state.js")
        self.assertIn('case "select":', state)
        self.assertIn('activeView: "reply"', state)

    def test_overdue_sync_reuses_the_existing_read_only_stats_route(self):
        text = read(APP)
        self.assertIn("client.stats()", text)
        self.assertIn("notifyCenter.syncStats(", text)
        client = read(CLIENT)
        self.assertIn('stats: "/api/v1/stats"', client)
        contract = json.loads(read(CONTRACT))
        self.assertEqual(set(contract["paths"]["/api/v1/stats"]), {"get"})
        # PROD-18 自身不新增任何路由：读侧复用已批准的统计端点。
        # 计数是精确 pin：24 为 PROD-18 验收当时，PROD-13 经 ADR-0007 批准新增待办 PATCH 后为 25，
        # PROD-16 经 ADR-0007 批准新增导出清单/CSV、留存配置、清理四条路由后为 31。
        # 口径随契约增量顺延，未放宽断言；此前 PROD-15 后为 27。
        # PROD-20 经 ADR-0008 批准新增建议卡生成/采纳/采纳率三条路由后为 34。
        # PROD-21 经 ADR-0009 批准新增交班简报 4 条路由后为 38。
        # PROD-23 经 ADR-0011 批准新增规则自动化 5 条路由后为 43。
        # PROD-24 经 ADR-0012 批准新增问消息 1 条路由后为 44。
        # PROD-25 经 ADR-0013 批准新增统一事件 6 条路由后为 50。
        self.assertEqual(len(contract["paths"]), 50)
        routes = set(re.findall(r"['\"](/api/v1/[^'\"]+)['\"]", client))
        self.assertFalse(routes - set(contract["paths"]))

    def test_styles_reuse_tokens_and_mark_unread(self):
        text = read(STYLES)
        for token in (".pop.pop-notify", ".nc-item.unread", ".nc-kind.receipt_overdue", ".nc-list", ".nc-empty"):
            self.assertIn(token, text)
        self.assertIn("@media (max-width: 620px)", text)

    def test_new_files_keep_platform_isolation(self):
        for path in (LOGIC, LOGIC_TEST, COMPONENT):
            text = read(path)
            for token in ("open.feishu.cn", "oapi.dingtalk.com", "api.dingtalk.com",
                          "dingtalk_stream", "app_secret", "appSecret", "access_token="):
                self.assertNotIn(token, text, f"{path.name} 出现平台专有地址或凭据 {token}")


class NodeLogicTests(unittest.TestCase):
    def test_node_center_tests_pass(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("未安装 node，跳过前端纯逻辑 node --test")
        proc = subprocess.run([node, "--test", str(LOGIC_TEST)], cwd=ROOT, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(proc.returncode, 0, (proc.stdout + proc.stderr)[-1500:])
        self.assertRegex(proc.stdout + proc.stderr, r"fail 0")

    def test_node_tests_cover_kinds_dedupe_unread_and_persistence(self):
        text = read(LOGIC_TEST)
        self.assertGreaterEqual(len(re.findall(r"^test\(", text, re.M)), 10)
        self.assertIn("node:test", text)
        for topic in ("receipt_overdue", "幂等", "持久化", "无权限", "reset"):
            self.assertIn(topic, text)
        for io in ("fetch(", "XMLHttpRequest", "WebSocket"):
            self.assertNotIn(io, text)


if __name__ == "__main__":
    unittest.main()
