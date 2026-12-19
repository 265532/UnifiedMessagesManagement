"""PROD-08 服务端搜索与分页回归：cursor 增量补拉、q 关键词、日期闭区间、offset 分页与 total。

全部离线用例：内存库 + Mock 装配，不连接真实平台。验证规则见
.harness/feature_list.json PROD-08；契约增量依据 ADR-0007。
"""

import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.core import schema  # noqa: E402
from src.runtime.repo import RuntimeRepo  # noqa: E402

try:
    from fastapi.testclient import TestClient
except ImportError:
    TestClient = None

HAS_WEB_FRAMEWORK = TestClient is not None
ROOT = Path(__file__).resolve().parents[1]


def _insert(repo, event_id, *, text="sample message", sender="Sample", title=None,
            occurred_at="2026-11-28T11:20:00+08:00", platform="dingtalk"):
    """插入一条可控正文/发送人/会话/时间的入站消息并推进到 stored。"""
    payload = schema.sample_inbound(platform, event_id)
    payload["content"]["text"] = text
    payload["sender"]["display_name"] = sender
    payload["conversation"]["title"] = title
    payload["occurred_at"] = occurred_at
    mid = repo.store.insert_inbound(payload)["message_id"]
    repo.store.update_status(mid, "received", "stored", 0, "ingest", "测试入库")
    return mid


def _advance(repo, mid, *targets):
    """按状态机逐步推进；版本号随每次流转 +1。"""
    message = repo.get_message(mid)
    for target in targets:
        message = repo.store.update_status(
            mid, message["status"], target, message["version"], "test", "测试推进"
        )
    return message


def _confirmed(repo, event_id, **kwargs):
    mid = _insert(repo, event_id, **kwargs)
    _advance(repo, mid, "displayed", "processed", "replying", "replied", "confirmed")
    return mid


def _dead(repo, event_id, **kwargs):
    mid = _insert(repo, event_id, **kwargs)
    _advance(repo, mid, "displayed", "processed", "replying", "send_failed", "dead")
    return mid


class CursorBackfillTests(unittest.TestCase):
    """cursor 必须真正传入存储层，只返回状态历史 id 大于游标的增量。"""

    def setUp(self):
        self.repo = RuntimeRepo(":memory:")
        self.addCleanup(self.repo.store.close)

    def test_cursor_at_head_returns_nothing(self):
        _insert(self.repo, "evt-p08-cur-1")
        _insert(self.repo, "evt-p08-cur-2")
        page = self.repo.list_messages(cursor=self.repo.cursor())
        self.assertEqual(page["items"], [])
        self.assertEqual(page["total"], 0)

    def test_cursor_returns_only_new_message(self):
        _insert(self.repo, "evt-p08-cur-3")
        seen = self.repo.cursor()
        new_id = _insert(self.repo, "evt-p08-cur-4")
        page = self.repo.list_messages(cursor=seen)
        self.assertEqual([item["message_id"] for item in page["items"]], [new_id])

    def test_cursor_includes_status_change_of_old_message(self):
        old_id = _insert(self.repo, "evt-p08-cur-5")
        _insert(self.repo, "evt-p08-cur-6")
        seen = self.repo.cursor()
        _advance(self.repo, old_id, "displayed")
        page = self.repo.list_messages(cursor=seen)
        self.assertEqual([item["message_id"] for item in page["items"]], [old_id])

    def test_cursor_zero_returns_everything(self):
        _insert(self.repo, "evt-p08-cur-7")
        _insert(self.repo, "evt-p08-cur-8")
        self.assertEqual(self.repo.list_messages(cursor=0)["total"], 2)

    def test_cursor_mode_is_ascending_incremental_order(self):
        first = _insert(self.repo, "evt-p08-cur-9")
        second = _insert(self.repo, "evt-p08-cur-10")
        _advance(self.repo, first, "displayed")
        page = self.repo.list_messages(cursor=0)
        self.assertEqual([item["message_id"] for item in page["items"]], [second, first])
        cursors = [item["cursor"] for item in page["items"]]
        self.assertEqual(cursors, sorted(cursors))

    def test_default_order_stays_newest_first(self):
        first = _insert(self.repo, "evt-p08-cur-11")
        second = _insert(self.repo, "evt-p08-cur-12")
        page = self.repo.list_messages()
        self.assertEqual([item["message_id"] for item in page["items"]], [second, first])

    def test_next_cursor_is_global_history_max(self):
        _insert(self.repo, "evt-p08-cur-13")
        page = self.repo.list_messages()
        self.assertEqual(page["next_cursor"], self.repo.cursor())


class KeywordSearchTests(unittest.TestCase):
    def setUp(self):
        self.repo = RuntimeRepo(":memory:")
        self.addCleanup(self.repo.store.close)

    def test_q_matches_content_text(self):
        mid = _insert(self.repo, "evt-p08-q-1", text="请确认今天的发货清单")
        _insert(self.repo, "evt-p08-q-2", text="明天开会")
        page = self.repo.list_messages(q="发货清单")
        self.assertEqual([item["message_id"] for item in page["items"]], [mid])
        self.assertEqual(page["total"], 1)

    def test_q_matches_sender_name(self):
        mid = _insert(self.repo, "evt-p08-q-3", sender="张三", text="无关正文")
        _insert(self.repo, "evt-p08-q-4", sender="李四", text="无关正文")
        page = self.repo.list_messages(q="张三")
        self.assertEqual([item["message_id"] for item in page["items"]], [mid])

    def test_q_matches_conversation_title(self):
        mid = _insert(self.repo, "evt-p08-q-5", title="华东仓配群", text="无关正文")
        _insert(self.repo, "evt-p08-q-6", title="客服群", text="无关正文")
        page = self.repo.list_messages(q="仓配")
        self.assertEqual([item["message_id"] for item in page["items"]], [mid])

    def test_q_without_match_returns_empty_page(self):
        _insert(self.repo, "evt-p08-q-7", text="发货清单")
        page = self.repo.list_messages(q="不存在的关键词")
        self.assertEqual(page["items"], [])
        self.assertEqual(page["total"], 0)

    def test_q_is_case_insensitive_for_ascii(self):
        mid = _insert(self.repo, "evt-p08-q-8", text="Invoice READY")
        self.assertEqual(self.repo.list_messages(q="invoice ready")["total"], 1)
        self.assertEqual(self.repo.list_messages(q="INVOICE")["items"][0]["message_id"], mid)

    def test_q_wildcards_are_literal(self):
        hit = _insert(self.repo, "evt-p08-q-9", text="进度 100% 完成")
        _insert(self.repo, "evt-p08-q-10", text="进度 100 完成")
        page = self.repo.list_messages(q="100%")
        self.assertEqual([item["message_id"] for item in page["items"]], [hit])
        self.assertEqual(self.repo.list_messages(q="_")["total"], 0)

    def test_q_does_not_match_json_field_names(self):
        _insert(self.repo, "evt-p08-q-11", text="正常正文")
        self.assertEqual(self.repo.list_messages(q="platform_event_id")["total"], 0)
        self.assertEqual(self.repo.list_messages(q="schema_version")["total"], 0)

    def test_q_covers_archived_messages(self):
        confirmed = _confirmed(self.repo, "evt-p08-q-12", text="归档清单已确认")
        dead = _dead(self.repo, "evt-p08-q-13", text="归档清单转人工")
        _insert(self.repo, "evt-p08-q-14", text="活跃清单")
        page = self.repo.list_messages(q="归档清单")
        self.assertEqual(page["total"], 2)
        self.assertEqual(
            {item["message_id"] for item in page["items"]}, {confirmed, dead}
        )

    def test_q_combines_with_platform_and_status(self):
        hit = _insert(self.repo, "evt-p08-q-15", text="联合筛选", platform="feishu")
        _insert(self.repo, "evt-p08-q-16", text="联合筛选", platform="dingtalk")
        _advance(self.repo, hit, "displayed")
        page = self.repo.list_messages(q="联合筛选", platform="feishu", status="displayed")
        self.assertEqual([item["message_id"] for item in page["items"]], [hit])
        self.assertEqual(page["total"], 1)

    def test_blank_q_is_ignored(self):
        _insert(self.repo, "evt-p08-q-17")
        self.assertEqual(self.repo.list_messages(q="   ")["total"], 1)


class DateRangeTests(unittest.TestCase):
    def setUp(self):
        self.repo = RuntimeRepo(":memory:")
        self.addCleanup(self.repo.store.close)
        self.early = _insert(self.repo, "evt-p08-d-1", occurred_at="2026-11-19T08:00:00+08:00")
        self.middle = _insert(self.repo, "evt-p08-d-2", occurred_at="2026-11-20T09:40:00+08:00")
        self.late = _insert(self.repo, "evt-p08-d-3", occurred_at="2026-11-21T23:50:00+08:00")

    def test_date_from_is_inclusive(self):
        page = self.repo.list_messages(date_from="2026-11-20")
        self.assertEqual({item["message_id"] for item in page["items"]}, {self.middle, self.late})

    def test_date_to_is_inclusive(self):
        page = self.repo.list_messages(date_to="2026-11-20")
        self.assertEqual({item["message_id"] for item in page["items"]}, {self.early, self.middle})

    def test_closed_interval_single_day(self):
        page = self.repo.list_messages(date_from="2026-11-20", date_to="2026-11-20")
        self.assertEqual([item["message_id"] for item in page["items"]], [self.middle])
        self.assertEqual(page["total"], 1)

    def test_empty_interval_returns_nothing(self):
        page = self.repo.list_messages(date_from="2026-12-01", date_to="2026-12-31")
        self.assertEqual(page["items"], [])
        self.assertEqual(page["total"], 0)

    def test_day_boundary_uses_occurred_at_date_part(self):
        # 与前端 PROD-05 filter.js 同口径：取 occurred_at 的日期段，不做时区换算。
        mid = _insert(self.repo, "evt-p08-d-4", occurred_at="2026-11-20T23:59:00+08:00")
        page = self.repo.list_messages(date_from="2026-11-20", date_to="2026-11-20")
        self.assertIn(mid, [item["message_id"] for item in page["items"]])

    def test_date_range_combines_with_keyword(self):
        _insert(self.repo, "evt-p08-d-5", text="范围关键词", occurred_at="2026-11-20T10:00:00+08:00")
        _insert(self.repo, "evt-p08-d-6", text="范围关键词", occurred_at="2026-12-05T10:00:00+08:00")
        page = self.repo.list_messages(q="范围关键词", date_to="2026-11-30")
        self.assertEqual(page["total"], 1)


class PaginationTests(unittest.TestCase):
    def setUp(self):
        self.repo = RuntimeRepo(":memory:")
        self.addCleanup(self.repo.store.close)
        self.ids = [_insert(self.repo, f"evt-p08-p-{i}", text="分页样本") for i in range(7)]

    def test_total_counts_all_matches_not_just_page(self):
        page = self.repo.list_messages(q="分页样本", limit=3)
        self.assertEqual(len(page["items"]), 3)
        self.assertEqual(page["total"], 7)

    def test_offset_pages_do_not_overlap(self):
        first = self.repo.list_messages(q="分页样本", limit=3, offset=0)
        second = self.repo.list_messages(q="分页样本", limit=3, offset=3)
        third = self.repo.list_messages(q="分页样本", limit=3, offset=6)
        seen = [item["message_id"] for page in (first, second, third) for item in page["items"]]
        self.assertEqual(len(seen), 7)
        self.assertEqual(set(seen), set(self.ids))
        self.assertEqual(len(third["items"]), 1)

    def test_offset_beyond_total_keeps_total(self):
        page = self.repo.list_messages(q="分页样本", limit=3, offset=99)
        self.assertEqual(page["items"], [])
        self.assertEqual(page["total"], 7)

    def test_offset_applies_after_filtering(self):
        other = _insert(self.repo, "evt-p08-p-other", text="别的内容")
        page = self.repo.list_messages(q="分页样本", limit=2, offset=1)
        self.assertNotIn(other, [item["message_id"] for item in page["items"]])
        self.assertEqual(page["total"], 7)

    def test_default_listing_reports_total(self):
        page = self.repo.list_messages(limit=2)
        self.assertEqual(page["total"], 7)
        self.assertEqual(len(page["items"]), 2)


@unittest.skipUnless(HAS_WEB_FRAMEWORK, "需要 fastapi/httpx 才能跑 HTTP 用例")
class SearchHttpTests(unittest.TestCase):
    def setUp(self):
        from src.runtime.app import create_app
        from src.runtime.hub import EventHub

        self.repo = RuntimeRepo(":memory:")
        self.addCleanup(self.repo.store.close)
        self.env = patch.dict(os.environ, {
            "UM_ADMIN_USERNAME": "p08-admin", "UM_ADMIN_PASSWORD": "placeholder-password",
        })
        self.env.start()
        self.addCleanup(self.env.stop)

        class _NoopOutbox:
            def send(self, message_id):
                return {"ok": True, "reason": "noop"}

        app = create_app(self.repo, EventHub(), outbox=_NoopOutbox(), adapters={})
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        login = self.client.post("/api/v1/auth/login", json={
            "username": "p08-admin", "password": "placeholder-password",
        })
        self.assertEqual(login.status_code, 200)

    def _get(self, query):
        response = self.client.get(f"/api/v1/messages{query}")
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_endpoint_honours_cursor(self):
        _insert(self.repo, "evt-p08-h-1")
        seen = self.repo.cursor()
        new_id = _insert(self.repo, "evt-p08-h-2")
        page = self._get(f"?cursor={seen}")
        self.assertEqual([item["message_id"] for item in page["items"]], [new_id])

    def test_endpoint_returns_total_and_offset(self):
        for i in range(5):
            _insert(self.repo, f"evt-p08-h-3-{i}", text="接口分页")
        page = self._get("?q=接口分页&limit=2&offset=2")
        self.assertEqual(page["total"], 5)
        self.assertEqual(len(page["items"]), 2)

    def test_endpoint_keyword_and_date_range(self):
        hit = _insert(self.repo, "evt-p08-h-4", text="接口检索", occurred_at="2026-11-20T10:00:00+08:00")
        _insert(self.repo, "evt-p08-h-5", text="接口检索", occurred_at="2026-12-20T10:00:00+08:00")
        page = self._get("?q=接口检索&date_from=2026-11-01&date_to=2026-11-30")
        self.assertEqual([item["message_id"] for item in page["items"]], [hit])

    def test_invalid_date_returns_422(self):
        for query in ("?date_from=2026-13-01", "?date_to=2026/11/20", "?date_from=2026-02-31"):
            response = self.client.get(f"/api/v1/messages{query}")
            self.assertEqual(response.status_code, 422, query)
            self.assertEqual(response.json()["code"], "validation_error")

    def test_reversed_range_returns_422(self):
        response = self.client.get("/api/v1/messages?date_from=2026-11-30&date_to=2026-11-01")
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["code"], "validation_error")

    def test_negative_offset_is_clamped(self):
        _insert(self.repo, "evt-p08-h-6")
        page = self._get("?offset=-5")
        self.assertEqual(page["total"], 1)
        self.assertEqual(len(page["items"]), 1)

    def test_negative_cursor_returns_422(self):
        response = self.client.get("/api/v1/messages?cursor=-1")
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["code"], "validation_error")

    def test_search_requires_authentication(self):
        anonymous = TestClient(self.client.app)
        self.addCleanup(anonymous.close)
        response = anonymous.get("/api/v1/messages?q=任意")
        self.assertEqual(response.status_code, 401)


class ContractAndClientTests(unittest.TestCase):
    """契约增量与前端接线（ADR-0007 批准范围内）。"""

    def setUp(self):
        self.spec = json.loads((ROOT / "contracts" / "openapi.json").read_text(encoding="utf-8"))
        self.client_js = (ROOT / "web" / "src" / "api" / "client.js").read_text(encoding="utf-8")

    def test_openapi_declares_new_query_parameters(self):
        params = {
            p["name"]: p
            for p in self.spec["paths"]["/api/v1/messages"]["get"]["parameters"]
        }
        for name in ("q", "date_from", "date_to", "offset"):
            self.assertIn(name, params)
            self.assertEqual(params[name]["in"], "query")
        self.assertIn("关键词搜索", params["q"]["description"])

    def test_openapi_cursor_description_states_incremental_filter(self):
        params = {
            p["name"]: p
            for p in self.spec["paths"]["/api/v1/messages"]["get"]["parameters"]
        }
        self.assertIn("增量", params["cursor"]["description"])

    def test_message_page_schema_declares_total(self):
        schema_def = self.spec["components"]["schemas"]["MessagePage"]
        self.assertIn("total", schema_def["properties"])
        self.assertIn("total", schema_def["required"])

    def test_client_exposes_search_messages(self):
        self.assertIn("searchMessages", self.client_js)

    def test_client_stays_within_contract_routes(self):
        import re
        routes = set(re.findall(r"['\"](/api/v1/[^'\"]+)['\"]", self.client_js))
        for route in routes:
            self.assertIn(route, self.spec["paths"])


MYSQL_URL = os.environ.get("UM_TEST_MYSQL_URL", "").strip()


@unittest.skipUnless(MYSQL_URL, "未设置 UM_TEST_MYSQL_URL，跳过真实 MySQL 方言对照")
class MySQLDialectParityTests(unittest.TestCase):
    """正式运行时是 MySQL：JSON 取值、LIKE ESCAPE、SUBSTR 与 LIMIT/OFFSET 必须与 SQLite 同结果。

    会清空该测试库的运行时表，请勿指向正式业务库。
    """

    def setUp(self):
        from src.core.db import Database

        admin = Database(database_url=MYSQL_URL)
        for table in ("reply_contexts", "outbox_events", "message_status_history", "messages"):
            admin.execute(f"DROP TABLE IF EXISTS {table}")
        admin.close()
        self.repo = RuntimeRepo(database_url=MYSQL_URL)
        self.addCleanup(self.repo.store.close)
        self.assertTrue(self.repo.store.conn.is_mysql)

    def test_keyword_search_parity(self):
        hit = _insert(self.repo, "evt-p08-my-1", text="进度 100% 完成", sender="张三", title="华东仓配群")
        _insert(self.repo, "evt-p08-my-2", text="进度 100 完成", sender="李四", title="客服群")
        self.assertEqual([i["message_id"] for i in self.repo.list_messages(q="100%")["items"]], [hit])
        self.assertEqual([i["message_id"] for i in self.repo.list_messages(q="张三")["items"]], [hit])
        self.assertEqual([i["message_id"] for i in self.repo.list_messages(q="仓配")["items"]], [hit])
        self.assertEqual(self.repo.list_messages(q="_")["total"], 0)
        self.assertEqual(self.repo.list_messages(q="platform_event_id")["total"], 0)
        self.assertEqual(self.repo.list_messages(q="不存在")["total"], 0)

    def test_null_payload_fields_do_not_match(self):
        # MySQL 的 JSON_UNQUOTE 会把 JSON null 变成字符串 'null'，必须归零为 SQL NULL。
        _insert(self.repo, "evt-p08-my-3", text="正常正文", sender=None, title=None)
        self.assertEqual(self.repo.list_messages(q="null")["total"], 0)
        self.assertEqual(self.repo.list_messages(date_to="2026-12-31")["total"], 1)

    def test_date_range_parity(self):
        early = _insert(self.repo, "evt-p08-my-4", occurred_at="2026-11-19T08:00:00+08:00")
        middle = _insert(self.repo, "evt-p08-my-5", occurred_at="2026-11-20T23:59:00+08:00")
        _insert(self.repo, "evt-p08-my-6", occurred_at="2026-11-21T00:01:00+08:00")
        page = self.repo.list_messages(date_from="2026-11-19", date_to="2026-11-20")
        self.assertEqual({i["message_id"] for i in page["items"]}, {early, middle})
        self.assertEqual(page["total"], 2)

    def test_cursor_and_pagination_parity(self):
        ids = [_insert(self.repo, f"evt-p08-my-p{i}", text="分页样本") for i in range(5)]
        seen = self.repo.cursor()
        page = self.repo.list_messages(q="分页样本", limit=2, offset=0)
        self.assertEqual((page["total"], len(page["items"])), (5, 2))
        second = self.repo.list_messages(q="分页样本", limit=2, offset=2)
        self.assertEqual(
            {i["message_id"] for i in page["items"]} & {i["message_id"] for i in second["items"]},
            set(),
        )
        self.assertEqual(self.repo.list_messages(cursor=seen)["total"], 0)
        _advance(self.repo, ids[0], "displayed")
        incremental = self.repo.list_messages(cursor=seen)
        self.assertEqual([i["message_id"] for i in incremental["items"]], [ids[0]])
        self.assertEqual(self.repo.list_messages()["items"][0]["message_id"], ids[-1])

    def test_archived_search_parity(self):
        confirmed = _confirmed(self.repo, "evt-p08-my-a", text="归档清单已确认")
        dead = _dead(self.repo, "evt-p08-my-b", text="归档清单转人工")
        page = self.repo.list_messages(q="归档清单")
        self.assertEqual({i["message_id"] for i in page["items"]}, {confirmed, dead})
        self.assertEqual(page["total"], 2)


if __name__ == "__main__":
    unittest.main()