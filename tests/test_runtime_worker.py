"""worker 进程与 compensate_timeout(statuses=...) 的离线单测（DP-01）。

边界：全部为离线用例，只操作临时 SQLite 文件，不连接任何平台、不读取凭据。
这些用例证明的是「工作进程只补偿 replied、不改动 replying」这一进程间约定，
不代表容器内的真实运行结果（后者见 .harness/evidence/DP-01/build-health.json）。
"""

import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.core.feedback import FEEDBACK_TIMEOUT_SECONDS, FeedbackTracker  # noqa: E402
from src.runtime import worker  # noqa: E402
from src.runtime.repo import RuntimeRepo  # noqa: E402

RAW = {
    "event_id": "evt-worker-001",
    "conversation_id": "cid-worker-001",
    "conversation_type": "direct",
    "sender_id": "user-worker-001",
    "sender_name": "Tester",
    "message_type": "text",
    "text": "请确认排班",
    "occurred_at": "2026-12-09T10:00:00+08:00",
}


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.repo = RuntimeRepo(":memory:")
        self.addCleanup(self.repo.store.close)
        # 状态历史时间戳由 SQLite 以真实当前时间写入，因此「超时」用「当前时间 + 61 秒」表示
        self.later = datetime.now(timezone.utc) + timedelta(seconds=FEEDBACK_TIMEOUT_SECONDS + 31)

    def make(self, event_id, stop_at):
        """收到消息并推进到 stop_at：replying（未回报发送结果）或 replied。"""
        received = self.repo.service.receive("dingtalk", dict(RAW, event_id=event_id))
        message_id = received["message_id"]
        self.repo.service.mark_displayed(message_id, 1)
        self.repo.service.mark_processed(message_id, 2)
        self.repo.service.reply(message_id, 3, "已收到", client_request_id=f"req-{event_id}")
        if stop_at == "replied":
            self.repo.service.mark_send_result(message_id, True)
        return message_id

    def feedback_events(self, message_id):
        rows = self.repo.store.conn.execute(
            "SELECT kind FROM feedback_events WHERE message_id = ?", (message_id,)
        ).fetchall()
        return [row["kind"] for row in rows]

    def test_run_once_compensates_only_replied(self):
        replied_id = self.make("evt-worker-replied", "replied")
        replying_id = self.make("evt-worker-replying", "replying")

        report = worker.run_once(self.repo, now=self.later)

        self.assertEqual(report["receipt_timeouts"], [replied_id])
        self.assertEqual(report["send_timeouts"], [])
        # 超时的 replied 保持原状态，只登记超时事件，不伪造确认
        self.assertEqual(self.repo.store.get_message(replied_id)["status"], "replied")
        self.assertIn("receipt_timeout", self.feedback_events(replied_id))
        # API 进程内仍在发送的消息不被另一个进程改动
        self.assertEqual(self.repo.store.get_message(replying_id)["status"], "replying")
        self.assertEqual(self.feedback_events(replying_id), [])

    def test_fresh_replied_is_left_alone(self):
        replied_id = self.make("evt-worker-fresh", "replied")

        report = worker.run_once(self.repo, now=datetime.now(timezone.utc))

        self.assertEqual(report["receipt_timeouts"], [])
        self.assertEqual(self.feedback_events(replied_id), [])

    def test_default_compensation_still_covers_replying(self):
        """不传 statuses 时保持原有行为：replying 超时转可重试的 send_failed。"""
        replying_id = self.make("evt-worker-default", "replying")

        report = self.repo.feedback.compensate_timeout(now=self.later)

        self.assertEqual(report["send_timeouts"], [replying_id])
        self.assertEqual(self.repo.store.get_message(replying_id)["status"], "send_failed")

    def test_once_mode_exits_zero(self):
        with tempfile.TemporaryDirectory() as folder:
            db = str(Path(folder) / "unified.sqlite3")
            code = worker.main(["--db", db, "--once"])
        self.assertEqual(code, 0)

    def test_busy_database_skips_round_without_exiting(self):
        with tempfile.TemporaryDirectory() as folder:
            db = str(Path(folder) / "unified.sqlite3")
            with mock.patch.object(
                worker, "run_once", side_effect=sqlite3.OperationalError("database is locked")
            ):
                code = worker.main(["--db", db, "--once"])
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
