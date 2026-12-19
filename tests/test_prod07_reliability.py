"""PROD-07 可信闭环收口回归：dead 重试耗尽、/reply 乐观锁、worker 心跳与 health 深度报告、
compose worker 最小权限。全部离线用例：内存库 + Mock 装配，不连接真实平台。

验证规则见 .harness/feature_list.json PROD-07；设计依据 ADR-0007 与
docs/design/feature-completeness-and-innovation-proposal.md §2.1。
"""

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.core import schema  # noqa: E402
from src.core.state_machine import TransitionError  # noqa: E402
from src.runtime.repo import MAX_SEND_RETRIES, RuntimeRepo, VersionConflict  # noqa: E402
from src.runtime.worker import read_worker_heartbeat, write_heartbeat  # noqa: E402

try:
    from fastapi.testclient import TestClient
except ImportError:
    TestClient = None

HAS_WEB_FRAMEWORK = TestClient is not None
ROOT = Path(__file__).resolve().parents[1]


def _stored(repo, event_id):
    """插入入站消息并推进 received -> stored（与 service.receive 同口径）。"""
    mid = repo.store.insert_inbound(schema.sample_inbound("dingtalk", event_id))["message_id"]
    repo.store.update_status(mid, "received", "stored", 0, "ingest", "测试入库")
    return mid


def _replying(repo, event_id):
    """入库并受理回复，使消息进入 replying。"""
    mid = _stored(repo, event_id)
    repo.accept_reply(mid, "收到，正在处理", f"crid-{event_id}-0001")
    return mid


class DeadClosureTests(unittest.TestCase):
    def setUp(self):
        self.repo = RuntimeRepo(":memory:")
        self.addCleanup(self.repo.store.close)

    def _fail_once(self, mid):
        self.repo.finish_send(mid, False, "模拟平台发送失败")

    def test_max_send_retries_is_five(self):
        self.assertEqual(MAX_SEND_RETRIES, 5)

    def test_four_failures_stay_send_failed(self):
        mid = _replying(self.repo, "evt-p07-dead-1")
        for _ in range(MAX_SEND_RETRIES - 1):
            self._fail_once(mid)
            self.assertEqual(self.repo.get_message(mid)["status"], "send_failed")
            self.repo.mark_retrying(mid)
        self.assertEqual(self.repo.send_attempts(mid), MAX_SEND_RETRIES - 1)

    def test_fifth_failure_turns_dead(self):
        mid = _replying(self.repo, "evt-p07-dead-2")
        for _ in range(MAX_SEND_RETRIES - 1):
            self._fail_once(mid)
            self.repo.mark_retrying(mid)
        self._fail_once(mid)
        message = self.repo.get_message(mid)
        self.assertEqual(message["status"], "dead")
        self.assertEqual(self.repo.send_attempts(mid), MAX_SEND_RETRIES)

    def test_dead_message_retry_rejected(self):
        mid = _replying(self.repo, "evt-p07-dead-3")
        for _ in range(MAX_SEND_RETRIES - 1):
            self._fail_once(mid)
            self.repo.mark_retrying(mid)
        self._fail_once(mid)
        with self.assertRaises(VersionConflict):
            self.repo.mark_retrying(mid)

    def test_success_after_failures_reaches_replied(self):
        mid = _replying(self.repo, "evt-p07-dead-4")
        self._fail_once(mid)
        self.repo.mark_retrying(mid)
        self.repo.finish_send(mid, True, "平台受理成功")
        self.assertEqual(self.repo.get_message(mid)["status"], "replied")

    def test_dead_is_terminal(self):
        mid = _replying(self.repo, "evt-p07-dead-5")
        for _ in range(MAX_SEND_RETRIES - 1):
            self._fail_once(mid)
            self.repo.mark_retrying(mid)
        self._fail_once(mid)
        with self.assertRaises(TransitionError):
            self.repo.store.update_status(mid, "dead", "replying", 99, "worker", "非法复活")


class ReplyVersionTests(unittest.TestCase):
    def setUp(self):
        self.repo = RuntimeRepo(":memory:")
        self.addCleanup(self.repo.store.close)

    def _stored(self, event_id):
        return _stored(self.repo, event_id)

    def test_matching_version_accepted(self):
        mid = self._stored("evt-p07-ver-1")
        version = self.repo.get_message(mid)["version"]
        accepted = self.repo.accept_reply(mid, "好的", "crid-ver-1-0001", version=version)
        self.assertEqual(accepted["status"], "replying")

    def test_stale_version_conflict(self):
        mid = self._stored("evt-p07-ver-2")
        with self.assertRaises(VersionConflict):
            self.repo.accept_reply(mid, "好的", "crid-ver-2-0001", version=0)
        self.assertEqual(self.repo.get_message(mid)["status"], "stored")

    def test_none_version_keeps_legacy_behavior(self):
        mid = self._stored("evt-p07-ver-3")
        accepted = self.repo.accept_reply(mid, "好的", "crid-ver-3-0001")
        self.assertEqual(accepted["status"], "replying")


@unittest.skipUnless(HAS_WEB_FRAMEWORK, "解释器缺少 Web 框架测试客户端，跳过 HTTP 流程用例")
class ReplyVersionHttpTests(unittest.TestCase):
    def setUp(self):
        from src.runtime.app import create_app
        from src.runtime.hub import EventHub

        self.repo = RuntimeRepo(":memory:")
        self.addCleanup(self.repo.store.close)
        hub = EventHub()
        self.env = patch.dict(os.environ, {"UM_ADMIN_USERNAME": "p07-admin", "UM_ADMIN_PASSWORD": "placeholder-password"})
        self.env.start()
        self.addCleanup(self.env.stop)

        # 受理用例只验证 version 校验与 202 受理，不验证发送本身（发送链路由 pipeline 用例覆盖）。
        # 用 no-op outbox：reply 会起守护线程调 outbox.send，若用真实 OutboxSender 会在
        # 内存库连接 teardown 后仍访问该连接，诱发原生访问违规（0xC0000005）竞态崩溃。
        class _NoopOutbox:
            def send(self, message_id):
                return {"ok": True, "reason": "noop"}

        app = create_app(self.repo, hub, outbox=_NoopOutbox(), adapters={})
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        login = self.client.post("/api/v1/auth/login", json={"username": "p07-admin", "password": "placeholder-password"})
        self.assertEqual(login.status_code, 200)

    def _stored(self, event_id):
        return _stored(self.repo, event_id)

    def test_reply_stale_version_409(self):
        mid = self._stored("evt-p07-http-1")
        resp = self.client.post(f"/api/v1/messages/{mid}/reply",
                                json={"text": "好的", "client_request_id": "crid-http-1-0001", "version": 999})
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.json()["code"], "conflict")

    def test_reply_invalid_version_422(self):
        mid = self._stored("evt-p07-http-2")
        resp = self.client.post(f"/api/v1/messages/{mid}/reply",
                                json={"text": "好的", "client_request_id": "crid-http-2-0001", "version": "最新"})
        self.assertEqual(resp.status_code, 422)
        self.assertEqual(resp.json()["code"], "validation_error")

    def test_reply_without_version_202(self):
        mid = self._stored("evt-p07-http-3")
        resp = self.client.post(f"/api/v1/messages/{mid}/reply",
                                json={"text": "好的", "client_request_id": "crid-http-3-0001"})
        self.assertEqual(resp.status_code, 202)


class HeartbeatTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "worker-heartbeat.json"

    def test_fresh_heartbeat_ok(self):
        write_heartbeat(self.path, now=1000.0)
        report = read_worker_heartbeat(self.path, now=1030.0)
        self.assertEqual(report["status"], "ok")
        self.assertAlmostEqual(report["age_seconds"], 30.0, places=1)

    def test_old_heartbeat_stale(self):
        write_heartbeat(self.path, now=1000.0)
        report = read_worker_heartbeat(self.path, now=1200.0)
        self.assertEqual(report["status"], "stale")

    def test_missing_heartbeat_absent(self):
        report = read_worker_heartbeat(self.path, now=1000.0)
        self.assertEqual(report["status"], "absent")
        self.assertIsNone(report["age_seconds"])

    def test_corrupt_heartbeat_absent(self):
        self.path.write_text("{broken", encoding="utf-8")
        self.assertEqual(read_worker_heartbeat(self.path)["status"], "absent")


@unittest.skipUnless(HAS_WEB_FRAMEWORK, "解释器缺少 Web 框架测试客户端，跳过 HTTP 流程用例")
class HealthDepthTests(unittest.TestCase):
    def setUp(self):
        from src.runtime.app import create_app
        from src.runtime.hub import EventHub

        self.repo = RuntimeRepo(":memory:")
        self.addCleanup(self.repo.store.close)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.heartbeat = Path(self.tmp.name) / "worker-heartbeat.json"
        self.env = patch.dict(os.environ, {
            "UM_ADMIN_USERNAME": "p07-admin", "UM_ADMIN_PASSWORD": "placeholder-password",
            "UM_WORKER_HEARTBEAT_FILE": str(self.heartbeat),
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        self.client = TestClient(create_app(self.repo, EventHub(), outbox=None, adapters={}))
        self.addCleanup(self.client.close)

    def test_health_reports_worker_absent_without_lying(self):
        checks = self.client.get("/api/v1/health").json()["checks"]
        self.assertEqual(checks["database"], "ok")
        self.assertEqual(checks["worker_heartbeat"], "absent")
        self.assertIn("outbox_pending", checks)
        self.assertIn("send_failed", checks)

    def test_health_reports_fresh_worker(self):
        write_heartbeat(self.heartbeat, now=time.time())
        checks = self.client.get("/api/v1/health").json()["checks"]
        self.assertEqual(checks["worker_heartbeat"], "ok")


class ComposeLeastPrivilegeTests(unittest.TestCase):
    """静态校验 compose：worker 不整包注入 .env，且带心跳 healthcheck。"""

    def setUp(self):
        text = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
        start = text.index("\n  worker:")
        end = text.index("\n  mysql:")
        self.worker_block = text[start:end]

    def test_worker_has_no_env_file(self):
        self.assertNotIn("env_file", self.worker_block)

    def test_worker_has_heartbeat_healthcheck(self):
        self.assertIn("healthcheck", self.worker_block)
        self.assertIn("worker-heartbeat.json", self.worker_block)

    def test_worker_keeps_readonly_query_credentials(self):
        self.assertIn("DINGTALK_APP_KEY", self.worker_block)
        self.assertIn("FEISHU_APP_ID", self.worker_block)

    def test_worker_not_given_root_password(self):
        self.assertNotIn("MYSQL_ROOT_PASSWORD:", self.worker_block)


if __name__ == "__main__":
    unittest.main()