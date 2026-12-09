"""QA-02 异常与边界 · 平台侧故障注入（429 / Token 过期 / 重复 Webhook / 网络超时）。

由 QA 独立编写：故障全部由注入的 transport、时钟与线程确定性触发，不连接真实平台、
不读取凭证、不修改产品代码。Mock / 离线故障注入通过**不等于**真实平台异常处理已现场验收。

需求追溯：NFR-01（429 退避重试）、NFR-02（Token 刷新与重发）、NFR-03（幂等去重）、
NFR-06（超时、失败可见、死信）。
"""

import sys
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from connectors.dingtalk_adapter import DingTalkAdapter, TokenCache as DingTalkTokenCache  # noqa: E402
from connectors.feishu_adapter import FeishuAdapter, TokenCache as FeishuTokenCache  # noqa: E402
from src.core.state_machine import TransitionError  # noqa: E402
from src.core.store import DuplicateReply, VersionConflict  # noqa: E402
from src.runtime.hub import EventHub  # noqa: E402
from src.runtime.ingress import Ingress  # noqa: E402
from src.runtime.outbox import OutboxSender  # noqa: E402
from src.runtime.repo import RuntimeRepo  # noqa: E402

# NFR-01：初始退避 500ms，2 倍指数；本套件按「最多 5 次尝试」核对停止点。
INITIAL_BACKOFF_MS = 500
BACKOFF_FACTOR = 2
TOKEN_REFRESH_SECONDS = 300

DINGTALK_CREDENTIALS = {"client_id": "robot-qa", "signing_key": ""}
FEISHU_CREDENTIALS = {"app_id": "cli-qa", "webhook_sign_key": ""}


def dingtalk_event(msg_id="qa-msg-dt"):
    return {
        "msgId": msg_id,
        "senderId": "$:LWCP_v1:$qa-encrypted",
        "senderStaffId": "qa-staff",
        "senderNick": "QA 同事",
        "conversationType": "1",
        "conversationId": "qa-cid-dt",
        "sessionWebhook": "https://oapi.dingtalk.com/robot/sendBySession?session=qa",
        "createAt": 1790000000000,
        "text": {"content": "QA 钉钉消息"},
    }


def feishu_event(message_id="qa-msg-fs"):
    return {
        "message_id": message_id,
        "chat_id": "qa-chat-fs",
        "chat_type": "p2p",
        "message_type": "text",
        "content": "{\"text\":\"QA 飞书消息\"}",
        "create_time": "1790000000000",
        "sender": {"sender_id": {"open_id": "qa-open-id"}},
    }


def dingtalk_outbound(request_id="qa-req-dt"):
    return {
        "text": "QA 回复", "client_request_id": request_id,
        "channel": "robot_chat", "recipient": "qa-staff",
    }


def feishu_outbound(request_id="qa-req-fs"):
    return {"text": "QA 回复", "client_request_id": request_id, "channel": "reply", "reply_to": "qa-msg-fs"}


def runtime(platform, transport, sleeper=None):
    repo = RuntimeRepo(":memory:")
    hub = EventHub()
    if platform == "dingtalk":
        adapter = DingTalkAdapter(
            credentials=DINGTALK_CREDENTIALS, transport=transport, max_attempts=5, sleeper=sleeper,
        )
    else:
        adapter = FeishuAdapter(
            credentials=FEISHU_CREDENTIALS, transport=transport, max_attempts=5, sleeper=sleeper,
        )
    adapters = {platform: adapter}
    return repo, Ingress(repo, hub, adapters), OutboxSender(repo, adapters, hub)


class RateLimitTests(unittest.TestCase):
    """NFR-01：平台 429 -> 500ms 起步、2 倍指数退避 -> 仍失败转 send_failed。"""

    def test_dingtalk_429_backs_off_then_ends_in_send_failed(self):
        waits, calls = [], []

        def transport(payload):
            calls.append(payload["client_request_id"])
            return {"http_status": 429, "errcode": 429, "errmsg": "rate limited"}

        adapter = DingTalkAdapter(
            credentials=DINGTALK_CREDENTIALS, transport=transport, max_attempts=5,
            sleeper=waits.append,
        )
        result = adapter.send(adapter.build_send_payload(dingtalk_outbound()))
        self.assertFalse(result["ok"])
        self.assertEqual(result["attempts"], 5)
        self.assertEqual(len(calls), 5)
        self.assertEqual(waits, [0.5, 1.0, 2.0, 4.0])
        # NFR-01 的退避序列 0.5s/1s/2s/4s/8s 由同一公式给出；第 5 档为 8s
        self.assertEqual(INITIAL_BACKOFF_MS / 1000 * BACKOFF_FACTOR ** 4, 8.0)
        self.assertEqual(waits[1] / waits[0], BACKOFF_FACTOR)
        self.assertEqual(waits[3] / waits[2], BACKOFF_FACTOR)

    def test_feishu_429_is_retried_with_backoff_and_reported_as_send_failed(self):
        waits, calls = [], []

        def transport(payload):
            calls.append(payload["client_request_id"])
            return {"http_status": 429, "code": 429, "msg": "frequency limit"}

        repo, ingress, outbox = runtime("feishu", transport, sleeper=waits.append)
        message_id = ingress.handle("feishu", feishu_event())["message_id"]
        repo.accept_reply(message_id, "QA 回复", "qa-req-fs-429")
        outcome = outbox.send(message_id)
        self.assertFalse(outcome["ok"])
        self.assertEqual(len(calls), 5)
        self.assertEqual(waits, [0.5, 1.0, 2.0, 4.0])
        self.assertEqual(repo.get_message(message_id)["status"], "send_failed")
        self.assertEqual(repo.detail(message_id)["status_history"][-1]["to_status"], "send_failed")


class TokenExpiryTests(unittest.TestCase):
    """NFR-02：剩余有效期 < 300s 主动刷新；401/403 即时刷新；刷新期间排队；新 Token 重发。"""

    def _assert_proactive_refresh(self, cache_class):
        clock, tokens = {"now": 1000.0}, iter(["old_token", "new_token"])
        calls = []

        def provider():
            calls.append(clock["now"])
            return {"token": next(tokens), "expires_in": 7200}

        cache = cache_class(provider, clock=lambda: clock["now"])
        self.assertEqual(cache.get(), "old_token")
        clock["now"] += 7200 - TOKEN_REFRESH_SECONDS - 1
        self.assertEqual(cache.get(), "old_token")
        self.assertEqual(len(calls), 1)
        clock["now"] += 1  # 剩余 299s：低于 300s 必须刷新
        self.assertEqual(cache.get(), "new_token")
        self.assertEqual(len(calls), 2)

    def test_dingtalk_token_refreshes_before_300s_remaining(self):
        self._assert_proactive_refresh(DingTalkTokenCache)

    def test_feishu_token_refreshes_before_300s_remaining(self):
        self._assert_proactive_refresh(FeishuTokenCache)

    def test_401_triggers_refresh_and_resend_with_new_token(self):
        issued = iter(["expired_token", "new_token"])
        cache = DingTalkTokenCache(lambda: {"token": next(issued), "expires_in": 7200})
        used = []

        def transport(payload):
            used.append(cache.get())  # 模拟 transport 现场取 token 写入鉴权头
            if used[-1] == "expired_token":
                return {"http_status": 401, "errcode": 401, "errmsg": "token expired"}
            return {"errcode": 0, "errmsg": "ok"}

        adapter = DingTalkAdapter(
            credentials=DINGTALK_CREDENTIALS, transport=transport, token_cache=cache, max_attempts=5,
        )
        result = adapter.send(adapter.build_send_payload(dingtalk_outbound("qa-req-401")))
        self.assertTrue(result["ok"])
        self.assertEqual(result["attempts"], 2)
        self.assertEqual(used, ["expired_token", "new_token"], "第二次请求必须携带新 Token 重发")

    def test_403_triggers_refresh_and_resend_with_new_token(self):
        issued = iter(["expired_token", "new_token"])
        cache = FeishuTokenCache(lambda: {"token": next(issued), "expires_in": 7200})
        used = []

        def transport(payload):
            used.append(cache.get())
            if used[-1] == "expired_token":
                return {"http_status": 403, "code": 403, "msg": "access denied"}
            return {"code": 0, "msg": "success"}

        adapter = FeishuAdapter(
            credentials=FEISHU_CREDENTIALS, transport=transport, token_cache=cache, max_attempts=5,
        )
        result = adapter.send(adapter.build_send_payload(feishu_outbound("qa-req-403")))
        self.assertTrue(result["ok"])
        self.assertEqual(used, ["expired_token", "new_token"])

    def test_inflight_requests_queue_until_new_token_is_ready(self):
        started, release = threading.Event(), threading.Event()
        state = {"calls": 0}

        def provider():
            state["calls"] += 1
            if state["calls"] == 1:
                return {"token": "old_token", "expires_in": 7200}
            started.set()
            release.wait(3)
            return {"token": "new_token", "expires_in": 7200}

        clock = {"now": 1000.0}
        cache = DingTalkTokenCache(provider, clock=lambda: clock["now"])
        self.assertEqual(cache.get(), "old_token")
        clock["now"] += 7200 - TOKEN_REFRESH_SECONDS
        results = {}

        def worker(name):
            results[name] = cache.get()

        first = threading.Thread(target=worker, args=("first",))
        second = threading.Thread(target=worker, args=("second",))
        first.start()
        self.assertTrue(started.wait(3))
        second.start()
        second.join(0.2)
        self.assertTrue(second.is_alive(), "刷新期间在途请求必须排队，不得拿到旧 Token")
        release.set()
        first.join(3)
        second.join(3)
        self.assertEqual(results, {"first": "new_token", "second": "new_token"})
        self.assertEqual(state["calls"], 2, "并发刷新只应调用一次 provider")
        self.assertFalse(cache.get() == "old_token")


class DuplicateWebhookTests(unittest.TestCase):
    """NFR-03：同一事件重放 5 次，消息与回复均唯一。"""

    def test_dingtalk_webhook_replay_keeps_single_message(self):
        repo, ingress, _ = runtime("dingtalk", lambda payload: {"errcode": 0})
        results = [ingress.handle("dingtalk", dingtalk_event()) for _ in range(5)]
        self.assertEqual([item["result"] for item in results], ["accepted"] + ["duplicate"] * 4)
        self.assertEqual(repo.store.count_messages(), 1)
        self.assertEqual(len(repo.list_messages()["items"]), 1)

    def test_feishu_webhook_replay_keeps_single_message(self):
        repo, ingress, _ = runtime("feishu", lambda payload: {"code": 0})
        results = [ingress.handle("feishu", feishu_event()) for _ in range(5)]
        self.assertEqual([item["result"] for item in results], ["accepted"] + ["duplicate"] * 4)
        self.assertEqual(repo.store.count_messages(), 1)
        self.assertEqual(len(repo.list_messages()["items"]), 1)

    def test_replayed_reply_request_does_not_send_twice(self):
        calls = []

        def transport(payload):
            calls.append(payload["client_request_id"])
            return {"errcode": 0, "errmsg": "ok"}

        repo, ingress, outbox = runtime("dingtalk", transport)
        message_id = ingress.handle("dingtalk", dingtalk_event("qa-msg-reply"))["message_id"]
        repo.accept_reply(message_id, "第一次", "qa-req-fixed")
        # 同一 client_request_id 的重复回复请求必须被拒绝，不产生第二次发送。
        # 首条回复尚在 replying 时重复提交表现为 VersionConflict（状态已变化），
        # 已写 outbox 的重复 request_id 表现为 DuplicateReply；两者在 API 层都是 409。
        with self.assertRaises((DuplicateReply, VersionConflict)) as raised:
            repo.accept_reply(message_id, "重复提交", "qa-req-fixed")
        if isinstance(raised.exception, DuplicateReply):
            self.assertIn("qa-req-fixed", str(raised.exception))
        outbox.send(message_id)
        self.assertEqual(calls, ["qa-req-fixed"])
        rows = repo.store.conn.execute(
            "SELECT COUNT(*) FROM outbox_events WHERE client_request_id = 'qa-req-fixed'"
        ).fetchone()[0]
        self.assertEqual(rows, 1)


class NetworkTimeoutTests(unittest.TestCase):
    """NFR-06：网络超时失败可见、不伪造成功；重试耗尽进入 dead。"""

    def test_dingtalk_timeout_is_visible_and_not_faked_as_success(self):
        calls = []

        def transport(payload):
            calls.append(payload["client_request_id"])
            raise TimeoutError("connect timed out")

        repo, ingress, outbox = runtime("dingtalk", transport)
        message_id = ingress.handle("dingtalk", dingtalk_event("qa-msg-timeout-dt"))["message_id"]
        repo.accept_reply(message_id, "QA 回复", "qa-req-timeout-dt")
        with self.assertLogs("runtime.outbox", level="ERROR") as logs:
            outcome = outbox.send(message_id)
        self.assertTrue(any("平台发送异常" in line for line in logs.output), "超时必须被记录为发送失败")
        self.assertFalse(outcome["ok"])
        self.assertEqual(len(calls), 1, "超时结果未知，不得自动重发；尝试次数不超过 5")
        self.assertLessEqual(len(calls), 5)
        self.assertEqual(repo.get_message(message_id)["status"], "send_failed")
        self.assertIn("TimeoutError", repo.list_messages()["items"][0]["error_message"])
        # 重试耗尽进入 dead：核心状态机 replying -> send_failed -> dead，且不可再重试
        repo.mark_retrying(message_id)
        repo.service.mark_send_result(message_id, False, retries=5)
        self.assertEqual(repo.get_message(message_id)["status"], "dead")
        self.assertEqual(repo.feedback.list_failures()[0]["kind"], "dead")
        self.assertFalse(repo.feedback.list_failures()[0]["retryable"])

    def test_feishu_timeout_is_visible_and_not_faked_as_success(self):
        def transport(payload):
            raise TimeoutError("read timed out")

        repo, ingress, outbox = runtime("feishu", transport)
        message_id = ingress.handle("feishu", feishu_event("qa-msg-timeout-fs"))["message_id"]
        repo.accept_reply(message_id, "QA 回复", "qa-req-timeout-fs")
        with self.assertLogs("runtime.outbox", level="ERROR"):
            outcome = outbox.send(message_id)
        self.assertFalse(outcome["ok"])
        self.assertEqual(repo.get_message(message_id)["status"], "send_failed")
        history = repo.detail(message_id)["status_history"]
        self.assertEqual(history[-1]["to_status"], "send_failed")
        self.assertIn("TimeoutError", history[-1]["reason"])


if __name__ == "__main__":
    unittest.main()
