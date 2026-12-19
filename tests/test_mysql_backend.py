"""MySQL 存储后端测试。

默认只跑不依赖数据库的配置/方言用例；设置环境变量 ``UM_TEST_MYSQL_URL`` 后，
在真实 MySQL 测试库上跑核心存储、实时仓储、回执补偿与 AI 指标全链路。
集成用例会清空该测试库中的运行时表，请勿指向正式业务库。
"""

import json
import os
import sys
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from connectors.dingtalk_adapter import DingTalkAdapter  # noqa: E402
from src.core import schema  # noqa: E402
from src.core.db import (  # noqa: E402
    Database,
    parse_mysql_url,
    resolve_database_url,
)
from src.core.store import DuplicateReply, VersionConflict  # noqa: E402
from src.runtime.ai.registry import Registry  # noqa: E402
from src.runtime.ai.service import AiService  # noqa: E402
from src.runtime.hub import EventHub  # noqa: E402
from src.runtime.ingress import Ingress  # noqa: E402
from src.runtime.outbox import OutboxSender  # noqa: E402
from src.runtime.repo import RuntimeRepo  # noqa: E402
from src.runtime.stats import build_stats  # noqa: E402

MYSQL_URL = os.environ.get("UM_TEST_MYSQL_URL", "").strip()
RUNTIME_TABLES = (
    "ai_calls", "feedback_events", "reply_contexts",
    "outbox_events", "message_status_history", "messages",
)


class ConfigTests(unittest.TestCase):
    def test_parse_mysql_url_decodes_credentials(self):
        config = parse_mysql_url("mysql+pymysql://u%40ser:p%3Ass@db.local:3307/um%20m?charset=utf8mb4")
        self.assertEqual(config["user"], "u@ser")
        self.assertEqual(config["password"], "p:ss")
        self.assertEqual(config["host"], "db.local")
        self.assertEqual(config["port"], 3307)
        self.assertEqual(config["database"], "um m")

    def test_resolve_database_url_precedence(self):
        env = {
            "UM_DATABASE_URL": "mysql://a:b@h:3307/db",
            "UM_DB_BACKEND": "mysql",
            "MYSQL_DATABASE": "other", "MYSQL_USER": "u", "MYSQL_PASSWORD": "p",
        }
        self.assertEqual(resolve_database_url(None, env), "mysql://a:b@h:3307/db")
        self.assertEqual(resolve_database_url("mysql://x:y@z/d", env), "mysql://x:y@z/d")

    def test_resolve_database_url_builds_from_mysql_env(self):
        env = {
            "UM_DB_BACKEND": "mysql", "MYSQL_HOST": "mysql", "MYSQL_PORT": "3306",
            "MYSQL_DATABASE": "umm", "MYSQL_USER": "umm", "MYSQL_PASSWORD": "p@ss/w",
        }
        self.assertEqual(
            resolve_database_url(None, env),
            "mysql://umm:p%40ss%2Fw@mysql:3306/umm?charset=utf8mb4",
        )
        self.assertIsNone(resolve_database_url(None, {}))
        with self.assertRaises(ValueError):
            resolve_database_url(None, {"UM_DB_BACKEND": "mysql"})

    def test_sqlite_row_supports_name_and_index(self):
        db = Database(":memory:")
        self.addCleanup(db.close)
        row = db.execute("SELECT 7 AS n, 'ok' AS text").fetchone()
        self.assertEqual(row["n"], 7)
        self.assertEqual(row[0], 7)
        self.assertEqual(row["text"], "ok")


@unittest.skipUnless(MYSQL_URL, "未设置 UM_TEST_MYSQL_URL，跳过真实 MySQL 集成测试")
class MySQLIntegrationTests(unittest.TestCase):
    def setUp(self):
        admin = Database(database_url=MYSQL_URL)
        for table in RUNTIME_TABLES:
            admin.execute(f"DROP TABLE IF EXISTS {table}")
        admin.close()
        self.repo = RuntimeRepo(database_url=MYSQL_URL)
        self.addCleanup(self.repo.store.close)

    def _runtime(self, transport):
        adapter = DingTalkAdapter(
            credentials={"client_id": "robot-mysql", "signing_key": ""},
            transport=transport,
            max_attempts=1,
        )
        adapters = {"dingtalk": adapter}
        hub = EventHub()
        return Ingress(self.repo, hub, adapters), OutboxSender(self.repo, adapters, hub)

    def _event(self, suffix: str) -> dict:
        return {
            "msgId": f"msg-mysql-{suffix}",
            "senderId": "$:LWCP_v1:$mysql-sender",
            "senderStaffId": "staff-mysql-1",
            "senderNick": "MySQL 测试同事",
            "conversationType": "1",
            "conversationId": f"cid-mysql-{suffix}",
            "sessionWebhook": "https://oapi.dingtalk.com/robot/sendBySession?session=mysql",
            "createAt": 1790000000000,
            "text": {"content": "请确认 MySQL 迁移"},
        }

    def test_runtime_full_loop_on_mysql(self):
        payloads = []
        ok = {
            "errcode": 0, "errmsg": "ok", "http_status": 200,
            "processQueryKey": "pq-mysql-1",
            "invalidStaffIdList": [], "filteredStaffIdList": [], "flowControlledStaffIdList": [],
        }

        def transport(payload):
            payloads.append(payload)
            return ok

        suffix = uuid.uuid4().hex[:8]
        ingress, outbox = self._runtime(transport)
        result = ingress.handle("dingtalk", self._event(suffix))
        self.assertEqual(result["result"], "accepted")
        message_id = result["message_id"]

        listed = self.repo.list_messages()
        self.assertEqual([item["message_id"] for item in listed["items"]], [message_id])
        self.assertEqual(listed["items"][0]["content_text"], "请确认 MySQL 迁移")

        context_id = message_id + 100000
        self.repo.save_context(context_id, "dingtalk", {"sessionWebhook": "https://example.test/hook"})
        self.assertEqual(self.repo.load_context(context_id)["sessionWebhook"], "https://example.test/hook")

        request_id = f"web-mysql-{suffix}"
        media = {"kind": "file", "media_id": "@mediaX", "file_name": "report.pdf", "file_type": "pdf"}
        accepted = self.repo.accept_reply(message_id, "已确认，MySQL 连接正常", request_id, media=media)
        self.assertEqual(accepted["status"], "replying")
        outbox_payload = self.repo.latest_outbox(message_id)
        self.assertEqual(outbox_payload["client_request_id"], request_id)
        self.assertEqual(outbox_payload["media"], media)

        outbox.send(message_id)
        self.assertEqual(len(payloads), 1)
        replied = self.repo.get_message(message_id)
        self.assertEqual(replied["status"], "replied")
        self.assertIn("processQueryKey=pq-mysql-1", self.repo.detail(message_id)["status_history"][-1]["reason"])

        confirmed = self.repo.feedback.confirm_ack(message_id, {
            "ok": True, "client_request_id": request_id, "platform_message_id": "pq-mysql-1",
        })
        self.assertEqual(confirmed["result"], "confirmed")
        self.assertEqual(self.repo.get_message(message_id)["status"], "confirmed")
        self.assertEqual(self.repo.detail(message_id)["status_history"][-1]["to_status"], "confirmed")

        stats = build_stats(self.repo)
        self.assertEqual((stats["total"], stats["completion_rate"]), (1, 1.0))
        self.assertEqual(self.repo.todos()["summary"]["total"], 1)

        ai_registry = Registry(env={})
        ai_registry.set_active("deepseek/deepseek-chat")
        ai = AiService(self.repo, registry=ai_registry)
        summary = ai.summarize(message_id)
        self.assertTrue(summary["degraded"])
        self.assertEqual(summary["error_kind"], "missing_key")
        metrics = ai.metrics()
        self.assertEqual((metrics["calls"], metrics["degraded_calls"]), (1, 1))

    def test_store_constraints_and_worker_paths_on_mysql(self):
        suffix = uuid.uuid4().hex[:8]
        store = self.repo.store
        first = store.insert_inbound(schema.sample_inbound("dingtalk", f"evt-{suffix}"))
        second = store.insert_inbound(schema.sample_inbound("dingtalk", f"evt-{suffix}"))
        self.assertTrue(first["inserted"])
        self.assertTrue(second["duplicate"])
        self.assertEqual(store.count_messages(), 1)

        mid = first["message_id"]
        with self.assertRaises(VersionConflict):
            store.update_status(mid, "received", "stored", 99, "test", "wrong version")
        store.update_status(mid, "received", "stored", 0, "test", "入库")
        store.add_outbox_event(mid, f"req-{suffix}", {"text": "ok"})
        with self.assertRaises(DuplicateReply):
            store.add_outbox_event(mid, f"req-{suffix}", {"text": "again"})

        # 回执超时补偿（worker 只扫描 replied）与崩溃恢复（replying -> send_failed）
        ingress, _outbox = self._runtime(lambda payload: {"errcode": 0, "errmsg": "ok"})
        replied_id = ingress.handle("dingtalk", self._event(f"r-{suffix}"))["message_id"]
        self.repo.accept_reply(replied_id, "已回复", f"req-r-{suffix}")
        self.repo.finish_send(replied_id, True, "sent")
        replying_id = ingress.handle("dingtalk", self._event(f"p-{suffix}"))["message_id"]
        self.repo.accept_reply(replying_id, "发送中", f"req-p-{suffix}")

        later = datetime.now(timezone.utc) + timedelta(seconds=61)
        report = self.repo.feedback.compensate_timeout(now=later, statuses=("replied",))
        self.assertEqual(report["receipt_timeouts"], [replied_id])
        rows = store.conn.execute(
            "SELECT kind FROM feedback_events WHERE message_id = ?", (replied_id,)
        ).fetchall()
        self.assertEqual([row["kind"] for row in rows], ["receipt_timeout"])

        self.assertEqual(self.repo.recover_interrupted(), 1)
        self.assertEqual(self.repo.get_message(replying_id)["status"], "send_failed")
        self.assertEqual(json.loads(store.conn.execute(
            "SELECT payload_json FROM messages WHERE id = ?", (replying_id,)
        ).fetchone()["payload_json"])["status"], "send_failed")


if __name__ == "__main__":
    unittest.main()