"""M3 离线演示：状态回流与待办聚合（IM-06）。

可重跑命令：``python scripts/m3_feedback_demo.py``（可选 ``--evidence <json 路径>``）。
全部使用内存 SQLite 与伪造事件 / Mock transport，不连接任何平台、不读取凭证；
本演示只证明入口侧状态回流的内部一致性、超时补偿与失败可见，**不冒充平台侧现场验收**
（现场验收由 gate G3 承担）。任一场景断言失败即退出码 1。
"""

from __future__ import annotations

import argparse
import json
import platform
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.core.feedback import FEEDBACK_TIMEOUT_SECONDS, FeedbackTracker, ReceiptError  # noqa: E402
from src.core.service import MessageService  # noqa: E402
from src.core.state_machine import TransitionError  # noqa: E402
from src.core.store import MessageStore  # noqa: E402
from src.runtime.hub import EventHub  # noqa: E402
from src.runtime.ingress import Ingress  # noqa: E402
from src.runtime.outbox import OutboxSender  # noqa: E402
from src.runtime.repo import RuntimeRepo  # noqa: E402
from connectors.dingtalk_adapter import DingTalkAdapter  # noqa: E402

TIMEOUT_SECONDS = FEEDBACK_TIMEOUT_SECONDS


class Capture:
    """Mock transport：记录出站载荷并返回预设平台响应，不做任何网络调用。"""

    def __init__(self, response):
        self.response = response
        self.payloads = []

    def __call__(self, payload):
        self.payloads.append(payload)
        return self.response


class Demo:
    def __init__(self):
        self.steps = []

    def step(self, name, ok, **facts):
        self.steps.append({"step": name, "ok": bool(ok), **facts})
        print(f"[{'PASS' if ok else 'FAIL'}] {name} " + " ".join(f"{k}={v!r}" for k, v in facts.items()))
        return ok

    def run(self):
        all_ok = True
        all_ok &= self.scenario_core_chain()
        all_ok &= self.scenario_runtime_pipeline()
        all_ok &= self.scenario_timeout_compensation()
        all_ok &= self.scenario_todos_and_failures()
        return all_ok

    # --- 场景 1：核心链路，两平台回复后回执确认 ------------------------------
    def scenario_core_chain(self):
        store = MessageStore(":memory:")
        service = MessageService(store)
        tracker = FeedbackTracker(store)
        confirmed = []
        for index, name in enumerate(("dingtalk", "feishu")):
            received = service.receive(name, {
                "event_id": f"evt-demo-{name}", "conversation_id": f"cid-{name}",
                "conversation_type": "direct", "sender_id": f"user-{name}",
                "message_type": "text", "text": f"{name} 请确认发货清单",
            })
            mid = received["message_id"]
            service.mark_displayed(mid, 1)
            service.mark_processed(mid, 2)
            reply = service.reply(mid, 3, "已确认", client_request_id=f"req-demo-{name}")
            service.mark_send_result(mid, True)
            ack = tracker.confirm_ack(mid, {
                "ok": True, "client_request_id": reply["client_request_id"],
                "platform_message_id": f"pm-{index}",
            })
            confirmed.append(ack["event"]["data"]["to_status"])
        ok = self.step("核心链路：两平台 replied -> confirmed", confirmed == ["confirmed", "confirmed"],
                       statuses=confirmed)
        ok &= self.step("重复回执不二次推进", tracker.confirm_ack(1, {"ok": True, "client_request_id": "req-demo-dingtalk"})["result"] == "duplicate")
        pending = self._replied(service, "evt-demo-pending", "req-demo-pending")
        try:
            tracker.confirm_ack(pending, {"ok": True, "client_request_id": "req-other"})
            rejected = False
        except ReceiptError:
            rejected = True
        ok &= self.step("他人回执被拒绝且状态保持 replied", rejected and store.get_message(pending)["status"] == "replied")
        ok &= self.step("未回复消息收到回执按状态机拒绝", self._illegal(tracker, service, store))
        store.close()
        return ok

    @staticmethod
    def _replied(service, event_id, request_id):
        """推进到 replied（平台发送成功、尚未回执）。"""
        received = service.receive("dingtalk", {"event_id": event_id, "conversation_id": "cid-p", "sender_id": "u"})
        mid = received["message_id"]
        service.mark_displayed(mid, 1)
        service.mark_processed(mid, 2)
        service.reply(mid, 3, "待回执", client_request_id=request_id)
        service.mark_send_result(mid, True)
        return mid

    @staticmethod
    def _illegal(tracker, service, store):
        received = service.receive("dingtalk", {
            "event_id": "evt-demo-illegal", "conversation_id": "cid-x", "sender_id": "u",
        })
        try:
            tracker.confirm_ack(received["message_id"], {"ok": True, "client_request_id": "x"})
            return False
        except TransitionError:
            return True

    # --- 场景 2：运行时装配，平台返回 errcode=0 -> 入口侧 replied ----------
    def scenario_runtime_pipeline(self):
        transport = Capture({
            "errcode": 0, "errmsg": "ok", "http_status": 200, "processQueryKey": "pq-demo",
            "invalidStaffIdList": [], "filteredStaffIdList": [], "flowControlledStaffIdList": [],
        })
        repo = RuntimeRepo(":memory:")
        adapters = {"dingtalk": DingTalkAdapter(
            credentials={"client_id": "robot-demo", "signing_key": ""}, transport=transport, max_attempts=1,
        )}
        ingress = Ingress(repo, EventHub(), adapters)
        outbox = OutboxSender(repo, adapters, EventHub())
        result = ingress.handle("dingtalk", {
            "msgId": "msg-demo-1", "senderId": "$:LWCP_v1:$enc", "senderStaffId": "staff-demo",
            "senderNick": "演示同事", "conversationType": "1", "conversationId": "cid-demo",
            "sessionWebhook": "https://oapi.dingtalk.com/robot/sendBySession?session=demo",
            "createAt": 1790000000000, "text": {"content": "请审批付款申请"},
        })
        mid = result["message_id"]
        repo.accept_reply(mid, "审批已通过", "web-demo-000001")
        outcome = outbox.send(mid)
        ok = self.step("运行时链路：平台 errcode=0 -> 入口 replied",
                       outcome["ok"] and repo.get_message(mid)["status"] == "replied",
                       reason=outcome["reason"])
        ack = repo.feedback.confirm_ack(mid, {"ok": True, "client_request_id": "web-demo-000001",
                                              "platform_message_id": "pm-demo"})
        ok &= self.step("入口侧回执确认 -> confirmed", repo.get_message(mid)["status"] == "confirmed",
                        event=ack["event"]["type"], cursor=ack["event"]["cursor"])
        timeline = repo.detail(mid)["status_history"]
        ok &= self.step("状态时间线包含 confirmed 与回执记录",
                        any(row["to_status"] == "confirmed" for row in timeline)
                        and any(str(row["reason"]).startswith("feedback:") for row in timeline),
                        rows=len(timeline))
        return ok

    # --- 场景 3：回执超时补偿 -----------------------------------------------
    def scenario_timeout_compensation(self):
        store = MessageStore(":memory:")
        service = MessageService(store)
        clock = [datetime.now(timezone.utc)]
        tracker = FeedbackTracker(store, now=lambda: clock[0])
        received = service.receive("feishu", {
            "event_id": "evt-demo-timeout", "conversation_id": "cid-t", "sender_id": "u",
        })
        mid = received["message_id"]
        service.mark_displayed(mid, 1)
        service.mark_processed(mid, 2)
        service.reply(mid, 3, "已发出", client_request_id="req-timeout")
        service.mark_send_result(mid, True)
        clock[0] += timedelta(seconds=TIMEOUT_SECONDS - 1)
        early = tracker.compensate_timeout()
        ok = self.step("未超时不补偿", early["receipt_timeouts"] == [])
        clock[0] += timedelta(seconds=2)
        report = tracker.compensate_timeout()
        ok &= self.step("replied 超时且无查询通道：登记 receipt_timeout、状态不伪造",
                        report["receipt_timeouts"] == [mid] and store.get_message(mid)["status"] == "replied",
                        status=store.get_message(mid)["status"])
        failures = [item for item in tracker.list_failures() if item["message_id"] == mid]
        ok &= self.step("超时项在失败列表可见且不可重试",
                        bool(failures) and failures[0]["kind"] == "receipt_timeout" and not failures[0]["retryable"])
        compensating = FeedbackTracker(
            store, now=lambda: clock[0],
            query=lambda _mid: {"ok": True, "client_request_id": "req-timeout"},
        )
        report = compensating.compensate_timeout()
        ok &= self.step("有查询通道：补偿为 confirmed", report["confirmed"] == [mid]
                        and store.get_message(mid)["status"] == "confirmed")
        ok &= self.step("补偿后失败列表不再包含该消息", tracker.list_failures() == [])

        stuck = service.receive("dingtalk", {"event_id": "evt-demo-stuck", "conversation_id": "cid-s", "sender_id": "u"})
        sid = stuck["message_id"]
        service.mark_displayed(sid, 1)
        service.mark_processed(sid, 2)
        service.reply(sid, 3, "卡住")
        report = tracker.compensate_timeout()
        ok &= self.step("replying 超时：转 send_failed 可重试",
                        report["send_timeouts"] == [sid] and service.retry_send(sid)["status"] == "replying")
        store.close()
        return ok

    # --- 场景 4：待办聚合与失败可见 ------------------------------------------
    def scenario_todos_and_failures(self):
        store = MessageStore(":memory:")
        service = MessageService(store)
        tracker = FeedbackTracker(store)
        for name, kind in (("dingtalk", "todo"), ("feishu", "text")):
            service.receive(name, {
                "event_id": f"evt-demo-todo-{name}", "conversation_id": f"cid-{name}", "sender_id": "u",
                "message_type": kind, "text": f"{name} 待办",
            })
        page = tracker.aggregate_todos()
        ok = self.step("跨平台待办聚合", len(page["items"]) == 2
                       and page["summary"]["by_platform"] == {"dingtalk": 1, "feishu": 1}
                       and page["summary"]["by_message_type"] == {"todo": 1, "text": 1},
                       by_platform=page["summary"]["by_platform"], by_message_type=page["summary"]["by_message_type"])
        ok &= self.step("按 status 过滤", [i["status"] for i in tracker.aggregate_todos(status="pending")["items"]] == ["pending", "pending"])
        try:
            tracker.aggregate_todos(status="confirmed")
            rejected = False
        except ValueError:
            rejected = True
        ok &= self.step("契约外 status 过滤被拒绝", rejected)
        failed = service.receive("dingtalk", {"event_id": "evt-demo-fail", "conversation_id": "cid-f", "sender_id": "u"})
        fid = failed["message_id"]
        service.mark_displayed(fid, 1)
        service.mark_processed(fid, 2)
        service.reply(fid, 3, "会失败")
        service.mark_send_result(fid, False, retries=0)
        items = tracker.list_failures()
        ok &= self.step("send_failed 可见且可重试", items[0]["kind"] == "send_failed" and items[0]["retryable"])
        store.close()
        return ok


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="IM-06 M3 离线演示：状态回流与待办聚合")
    parser.add_argument("--evidence", default=str(ROOT / ".harness/evidence/IM-06/m3-feedback-demo.json"))
    args = parser.parse_args(argv)
    print("IM-06 M3 离线演示（Mock transport / 内存 SQLite，不代表平台侧现场验收）")
    demo = Demo()
    ok = demo.run()
    failed = [step for step in demo.steps if not step["ok"]]
    summary = {
        "milestone": "M3",
        "task": "IM-06",
        "command": "python scripts/m3_feedback_demo.py",
        "exit_code": 0 if ok else 1,
        "scenarios_total": len(demo.steps),
        "scenarios_failed": len(failed),
        "steps": demo.steps,
        "environment": {
            "python": sys.version.split()[0], "platform": platform.platform(),
            "storage": "sqlite3 :memory:", "network": "none (Mock transport)",
        },
        "boundary": "离线演示不冒充平台侧现场验收；真实回执一致性由 DP/QA 联调与 gate G3 承担",
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
    target = Path(args.evidence)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"演示结果: {'PASS' if ok else 'FAIL'} ({len(demo.steps) - len(failed)}/{len(demo.steps)} 场景通过)，证据路径 {target}")
    return summary["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
