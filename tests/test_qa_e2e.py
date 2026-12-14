"""QA-03 端到端闭环走查（离线）：接收 → 展示 → 处理 → 回复 → 状态回流。

走查调用的是真实运行时装配：``RuntimeRepo`` / ``Ingress`` / ``OutboxSender`` /
``confirm_ack``；两个平台 Adapter 使用注入的 Mock transport，不读取真实凭据。

边界（不得夸大）：
- 平台侧由 Mock transport 模拟，不连接飞书或钉钉。Mock 走查通过不等于真实平台现场验收。
- FastAPI 接口层不在本套件内运行（验证解释器与 CI 不安装 FastAPI）。接口层广播的
  ``message.reply_accepted`` 与处理接口的 ``message.status_changed`` 只做源码核对，
  在证据里标注来源为接口层，与运行时代码实际广播的事件分开记录。
- 本走查记录生成时（2026-12-09）运行时没有平台回执入口；CL-01（2026-12-14）已在
  app.py 接线 confirm 端点调用 confirm_ack。走查的回执确认步骤仍直接调用仓储暴露的
  核心方法，证据 JSON 保持 2026-12-09 原始归档未重写（QA-04 提交清单哈希绑定）。

证据归档：``python tests/test_qa_e2e.py --record`` 显式生成；常规 unittest 只比对、不改写证据。
"""

import ast
import json
import platform as platform_module
import subprocess
import sys
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from connectors.dingtalk_adapter import DingTalkAdapter  # noqa: E402
from connectors.feishu_adapter import FeishuAdapter  # noqa: E402
from src.core.feedback import FEEDBACK_TIMEOUT_SECONDS  # noqa: E402
from src.runtime.ingress import Ingress  # noqa: E402
from src.runtime.outbox import OutboxSender  # noqa: E402
from src.runtime.repo import RuntimeRepo  # noqa: E402

EVIDENCE_FILE = ROOT / ".harness" / "evidence" / "QA-03" / "e2e-walkthrough.json"
CONTRACT_FILE = ROOT / "contracts" / "message.schema.json"
APP_FILE = ROOT / "src" / "runtime" / "app.py"
RECORD_COMMAND = "python tests/test_qa_e2e.py --record"
LOOP_STATUSES = ("received", "stored", "displayed", "processed", "replying", "replied", "confirmed")
API_REPLY_EVENT = "message.reply_accepted"
API_PROCESS_EVENT = "message.status_changed"
RUNTIME_EMITTER = "运行时代码调用 hub.broadcast 的实际广播"
API_EMITTER = "接口层广播（app.py 源码核对；走查未运行 FastAPI）"

DINGTALK_OK = {
    "errcode": 0,
    "errmsg": "ok",
    "http_status": 200,
    "processQueryKey": "pq-qa03",
    "invalidStaffIdList": [],
    "filteredStaffIdList": [],
    "flowControlledStaffIdList": [],
}
DINGTALK_FLOW_CONTROLLED = {"errcode": 88, "errmsg": "flow controlled", "http_status": 200}
FEISHU_OK = {"code": 0, "msg": "success", "http_status": 200, "data": {"message_id": "om_reply_qa03"}}
MOCK_PLATFORM_RESPONSE = {"dingtalk": DINGTALK_OK, "feishu": FEISHU_OK}


def dingtalk_raw(event_id="msg-qa03-dt-1", text="走查：请确认今天的需求评审时间"):
    """钉钉单聊机器人消息的原始回调体（Stream 模式）。"""
    return {
        "msgId": event_id,
        "senderId": "$:LWCP_v1:$qa03-sender",
        "senderStaffId": "staff-qa03-1",
        "senderNick": "走查同事",
        "conversationType": "1",
        "conversationId": "cid-qa03-dt-1",
        "sessionWebhook": "https://oapi.dingtalk.com/robot/sendBySession?session=qa03",
        "createAt": 1794000000000,
        "text": {"content": text},
    }


def feishu_raw(message_id="om_qa03_fs_1"):
    """飞书群消息事件的原始回调体。"""
    return {
        "message_id": message_id,
        "chat_id": "oc_qa03_1",
        "chat_type": "group",
        "message_type": "text",
        "content": '{"text":"走查：请确认本周排班"}',
        "create_time": "1794000000000",
        "sender": {"sender_id": {"open_id": "ou_qa03_1", "user_id": "user_qa03_1"}},
        "sender_name": "走查同事",
    }


def contract_statuses():
    contract = json.loads(CONTRACT_FILE.read_text(encoding="utf-8"))
    return contract["properties"]["status"]["enum"]


class MockTransport:
    """模拟平台 HTTP 通道：返回预设响应并记录收到的请求，不发出网络请求。"""

    def __init__(self, response):
        self.response = response
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        return self.response


class RecordingHub:
    """替代 WebSocket 总线：记录运行时代码实际调用 broadcast 的事件，不连接浏览器。"""

    def __init__(self):
        self.events = []
        self._lock = threading.Lock()

    def broadcast(self, event):
        with self._lock:
            self.events.append(json.loads(json.dumps(event, ensure_ascii=False)))

    def client_count(self):
        return 0

    def bind_loop(self, loop):
        return None


class Rig:
    """两个平台共用一个仓储与一条事件总线，游标全程递增。"""

    def __init__(self):
        self.repo = RuntimeRepo(":memory:")
        self.hub = RecordingHub()
        self.current_step = ""
        self.transports = {"dingtalk": MockTransport(DINGTALK_OK), "feishu": MockTransport(FEISHU_OK)}
        self.adapters = {
            "dingtalk": DingTalkAdapter(
                credentials={"client_id": "robot-qa03", "signing_key": ""},
                transport=self.transports["dingtalk"],
                max_attempts=1,
            ),
            "feishu": FeishuAdapter(
                credentials={"app_id": "cli-qa03", "webhook_sign_key": ""},
                transport=self.transports["feishu"],
                max_attempts=1,
            ),
        }
        self.ingress = Ingress(self.repo, self.hub, self.adapters)
        self.outbox = OutboxSender(self.repo, self.adapters, self.hub)

    def close(self):
        self.repo.store.close()

    def event_count(self):
        return len(self.hub.events)

    def todo_status_of(self, message_id):
        """页面待办列表里这条消息的待办状态；不在待办列表中时返回 None。"""
        return next(
            (item["status"] for item in self.repo.todos()["items"] if item["message_id"] == message_id),
            None,
        )

    def runtime_events(self, start):
        """取 start 之后运行时代码实际广播的事件。"""
        return [
            {"type": event["type"], "cursor": event["cursor"], "emitter": RUNTIME_EMITTER, "step": self.current_step}
            for event in list(self.hub.events)[start:]
        ]

    def api_event(self, event_type):
        """接口层事件：走查未运行 FastAPI，来源标注为源码核对。"""
        return {
            "type": event_type,
            "cursor": self.repo.cursor(),
            "emitter": API_EMITTER,
            "step": self.current_step,
        }

    def send_in_thread(self, message_id):
        """与回复接口一致：在后台线程调用 OutboxSender.send。"""
        outcome = {}
        thread = threading.Thread(target=lambda: outcome.update(self.outbox.send(message_id)), daemon=True)
        thread.start()
        thread.join(10)
        if thread.is_alive():
            raise AssertionError("后台发送线程 10 秒内未结束")
        return outcome


def record_step(steps, name, status, input_record, output_record):
    steps.append({
        "step": name,
        "status": status,
        "input": input_record,
        "output": output_record,
        "exception": None,
    })


def run_loop(rig, platform, raw, reply_text, request_id, steps, events):
    """按页面操作顺序走一遍闭环，步骤与事件就地追加到 steps / events，返回消息 ID。"""
    rig.current_step = "平台事件到达"
    mark = rig.event_count()
    result = rig.ingress.handle(platform, raw)
    message_id = result["message_id"]
    first_row = dict(rig.repo.store.history(message_id)[0])
    record_step(
        steps, rig.current_step, first_row["to_status"],
        {"platform": platform, "raw_event": raw},
        {
            "ingress_result": result["result"],
            "status_history_first_row": first_row,
            "message_count": rig.repo.store.count_messages(),
        },
    )
    events.extend(rig.runtime_events(mark))

    rig.current_step = "去重后入库"
    message = rig.repo.get_message(message_id)
    record_step(
        steps, rig.current_step, message["status"],
        {"message_id": message_id, "幂等键": f"{platform}:{raw.get('msgId') or raw.get('message_id')}"},
        {"status": message["status"], "version": message["version"], "platform": message["platform"],
         "todo_status": rig.todo_status_of(message_id)},
    )

    mark = rig.event_count()
    rig.current_step = "页面展示"
    processed = rig.repo.process(message_id, message["version"], "QA-03 走查：用户处理")
    displayed_row = next(row for row in rig.repo.store.history(message_id) if row["to_status"] == "displayed")
    record_step(
        steps, rig.current_step, displayed_row["to_status"],
        {"message_id": message_id, "说明": "处理接口内部先补记前端展示"},
        {"status_history_row": dict(displayed_row)},
    )

    rig.current_step = "用户处理"
    record_step(
        steps, rig.current_step, processed["status"],
        {"message_id": message_id, "version": message["version"], "note": "QA-03 走查：用户处理"},
        {"status": processed["status"], "version": processed["version"],
         "todo_status": rig.todo_status_of(message_id)},
    )
    events.append(rig.api_event(API_PROCESS_EVENT))

    rig.current_step = "页面提交回复，服务端受理"
    accepted = rig.repo.accept_reply(message_id, reply_text, request_id)
    replying = rig.repo.get_message(message_id)
    record_step(
        steps, rig.current_step, replying["status"],
        {"message_id": message_id, "text": reply_text, "client_request_id": request_id},
        {"status": replying["status"], "version": replying["version"], "outbox_id": accepted["outbox_id"]},
    )
    events.append(rig.api_event(API_REPLY_EVENT))

    mark = rig.event_count()
    rig.current_step = "后台线程发送到平台"
    outcome = rig.send_in_thread(message_id)
    sent = rig.repo.get_message(message_id)
    request = rig.transports[platform].requests[-1]
    record_step(
        steps, rig.current_step, sent["status"],
        {"message_id": message_id, "发送通道": request.get("channel"), "client_request_id": request_id},
        {
            "ok": outcome["ok"],
            "reason": outcome["reason"],
            "status": sent["status"],
            "mock_platform_response": MOCK_PLATFORM_RESPONSE[platform],
        },
    )
    events.extend(rig.runtime_events(mark))

    rig.current_step = "平台回执确认"
    receipt = {"ok": True, "client_request_id": request_id, "platform_message_id": "om_receipt_qa03"}
    confirmed = rig.repo.feedback.confirm_ack(message_id, receipt)
    record_step(
        steps, rig.current_step, confirmed["status"],
        {"message_id": message_id, "receipt": receipt},
        {"result": confirmed["result"], "回执": receipt, "status": rig.repo.get_message(message_id)["status"],
         "todo_status": rig.todo_status_of(message_id)},
    )
    return message_id


def run_faults(rig):
    """注入四类异常，逐项核对入口侧是否可见。"""
    faults = []

    rig.current_step = "异常分支：重复 Webhook"
    raw = dingtalk_raw("msg-qa03-duplicate")
    rig.ingress.handle("dingtalk", raw)
    count_before = rig.repo.store.count_messages()
    mark = rig.event_count()
    replay = rig.ingress.handle("dingtalk", dict(raw))
    count_after = rig.repo.store.count_messages()
    replay_events = [event["type"] for event in rig.hub.events[mark:]]
    faults.append({
        "scenario": "duplicate",
        "observed_status": replay.get("status"),
        "visible": replay.get("result") == "duplicate" and count_after == count_before and not replay_events,
        "detail": "同一事件重放：返回 duplicate / ignored，消息总数不变，未再广播 message.created。",
        "observed": {
            "result": replay.get("result"),
            "message_count_before": count_before,
            "message_count_after": count_after,
            "broadcast_after_replay": replay_events,
        },
    })

    rig.current_step = "异常分支：解析失败"
    broken = dingtalk_raw("msg-qa03-broken")
    broken.pop("msgId")
    count_before = rig.repo.store.count_messages()
    rejected = rig.ingress.handle("dingtalk", broken)
    count_after = rig.repo.store.count_messages()
    faults.append({
        "scenario": "parse_failed",
        "observed_status": rejected.get("status"),
        "visible": rejected.get("result") == "parse_failed" and count_after == count_before,
        "detail": "回调体缺少 msgId：返回 parse_failed，不入库、不广播事件；"
                  "入口侧只能从接口响应与 evidence 表的 inbound_parse_failed 记录看到，消息列表中不可见。",
        "observed": {
            "result": rejected.get("result"),
            "message_count_before": count_before,
            "message_count_after": count_after,
        },
    })

    rig.current_step = "异常分支：发送失败"
    received = rig.ingress.handle("dingtalk", dingtalk_raw("msg-qa03-send-failed"))
    failed_id = received["message_id"]
    rig.repo.process(failed_id, rig.repo.get_message(failed_id)["version"], "QA-03 走查：处理")
    rig.repo.accept_reply(failed_id, "这条回复会遇到平台限流", "qa03-fail-0001")
    rig.transports["dingtalk"].response = DINGTALK_FLOW_CONTROLLED
    mark = rig.event_count()
    outcome = rig.send_in_thread(failed_id)
    failed = rig.repo.get_message(failed_id)
    failure_rows = [item for item in rig.repo.feedback.list_failures() if item["message_id"] == failed_id]
    listed_ids = [item["message_id"] for item in rig.repo.list_messages(status="send_failed")["items"]]
    failed_events = [event["type"] for event in rig.hub.events[mark:]]
    failed_history_row = dict(rig.repo.store.history(failed_id)[-1])
    rig.transports["dingtalk"].response = DINGTALK_OK
    rig.repo.mark_retrying(failed_id)
    mark = rig.event_count()
    retry_outcome = rig.send_in_thread(failed_id)
    recovered = rig.repo.get_message(failed_id)
    faults.append({
        "scenario": "send_failed",
        "observed_status": failed["status"],
        "visible": (
            not outcome["ok"]
            and failed["status"] == "send_failed"
            and any(row["retryable"] for row in failure_rows)
            and failed_id in listed_ids
            and "message.send_failed" in failed_events
        ),
        "detail": "平台返回 errcode=88（限流）：状态转 send_failed，失败列表与消息列表可见且可重试；页面重试后恢复为 replied。",
        "observed": {
            "send_result": {"ok": outcome["ok"], "reason": outcome["reason"]},
            "status_history_last_row": failed_history_row,
            "failure_list": failure_rows,
            "message_list_send_failed_ids": listed_ids,
            "broadcast": failed_events,
            "retry": {
                "status_before_retry": "send_failed",
                "status_after_retry": recovered["status"],
                "ok": retry_outcome["ok"],
            },
        },
    })

    rig.current_step = "异常分支：回执超时"
    received = rig.ingress.handle("feishu", feishu_raw("om_qa03-timeout"))
    late_id = received["message_id"]
    rig.repo.process(late_id, rig.repo.get_message(late_id)["version"], "QA-03 走查：处理")
    rig.repo.accept_reply(late_id, "这条回复收不到回执", "qa03-late-0001")
    rig.send_in_thread(late_id)
    later = datetime.now(timezone.utc) + timedelta(seconds=FEEDBACK_TIMEOUT_SECONDS + 1)
    report = rig.repo.feedback.compensate_timeout(now=later, statuses=("replied",))
    timeout_rows = [item for item in rig.repo.feedback.list_failures() if item["message_id"] == late_id]
    faults.append({
        "scenario": "receipt_timeout",
        "observed_status": rig.repo.get_message(late_id)["status"],
        "visible": (
            late_id in report["receipt_timeouts"]
            and any(row["kind"] == "receipt_timeout" for row in timeout_rows)
        ),
        "detail": "已发送但回执未到：补偿器记录 receipt_timeout，在失败列表中可见，状态保持 replied。",
        "observed": {"compensation": report, "failure_list": timeout_rows},
    })
    return faults


def build_evidence():
    """跑完两个平台的闭环与四类异常，组装证据对象。"""
    rig = Rig()
    try:
        steps, events = [], []
        run_loop(rig, "dingtalk", dingtalk_raw(), "评审时间已确认：今天 15:00", "qa03-dt-0001", steps, events)
        run_loop(rig, "feishu", feishu_raw(), "排班已确认", "qa03-fs-0001", steps, events)
        faults = run_faults(rig)
    finally:
        rig.close()
    return {
        "schema_version": 1,
        "meta": {
            "command": RECORD_COMMAND,
            "environment": (
                f"{platform_module.platform()}；Python {platform_module.python_version()}；"
                "平台通道为 Mock transport，未连接真实平台"
            ),
            "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
            "git_head": git_head(),
        },
        "scope": {
            "走查路径": "Ingress.handle → RuntimeRepo.process → RuntimeRepo.accept_reply → "
                       "OutboxSender.send → confirm_ack",
            "Mock 边界": "两个平台 Adapter 的 transport 为 Mock，未发出任何网络请求；"
                         "Mock 走查通过不等于真实平台现场验收。",
            "接口层事件来源": f"{API_REPLY_EVENT} 与处理接口的 {API_PROCESS_EVENT} "
                             "只在 app.py 的接口闭包内广播，走查未运行 FastAPI，"
                             "这两类事件按源码核对结果记录并标注来源。",
            "回执入口": "走查记录生成时（2026-12-09）src/runtime 中没有调用 confirm_ack 的入口，"
                        "回执确认步骤由走查直接调用仓储暴露的核心方法；CL-01（2026-12-14）已接线 "
                        "confirm 端点。本证据为历史走查记录，未重写。",
        },
        "steps": steps,
        "events": events,
        "faults": faults,
    }


def git_head():
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=str(ROOT), capture_output=True, text=True, timeout=10, check=True
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def record():
    evidence = build_evidence()
    EVIDENCE_FILE.parent.mkdir(parents=True, exist_ok=True)
    EVIDENCE_FILE.write_text(
        json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(
        f"已归档 {EVIDENCE_FILE.relative_to(ROOT).as_posix()}："
        f"步骤 {len(evidence['steps'])} 步，事件 {len(evidence['events'])} 条，异常 {len(evidence['faults'])} 条"
    )
    return 0


def _attribute_names(function):
    return {node.attr for node in ast.walk(function) if isinstance(node, ast.Attribute)}


def _broadcast_types(function):
    """取出函数体内 hub.broadcast({...}) 的事件类型（源码解析）。"""
    found = []
    for node in ast.walk(function):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "broadcast"):
            continue
        if node.args and isinstance(node.args[0], ast.Dict):
            for key, value in zip(node.args[0].keys, node.args[0].values):
                if isinstance(key, ast.Constant) and key.value == "type" and isinstance(value, ast.Constant):
                    found.append(value.value)
    return found


class EndToEndWalkthroughTests(unittest.TestCase):
    def setUp(self):
        self.rig = Rig()
        self.addCleanup(self.rig.close)
        self.steps, self.events = [], []
        self.dingtalk_id = run_loop(
            self.rig, "dingtalk", dingtalk_raw(), "评审时间已确认：今天 15:00", "qa03-dt-0001", self.steps, self.events
        )
        self.feishu_id = run_loop(
            self.rig, "feishu", feishu_raw(), "排班已确认", "qa03-fs-0001", self.steps, self.events
        )
        # 闭环刚走完时的出站请求快照，供通道核对使用（异常分支随后会继续发请求）
        self.loop_requests = {
            name: [dict(request) for request in transport.requests]
            for name, transport in self.rig.transports.items()
        }
        self.faults = run_faults(self.rig)

    def fault(self, scenario):
        return next(item for item in self.faults if item["scenario"] == scenario)

    def test_both_platforms_reach_confirmed_in_contract_order(self):
        contract = contract_statuses()
        self.assertEqual(len(self.steps), 14)
        for start in (0, 7):
            self.assertEqual(
                [step["status"] for step in self.steps[start:start + 7]], list(LOOP_STATUSES)
            )
            self.assertEqual(
                [step["step"] for step in self.steps[start:start + 7]],
                ["平台事件到达", "去重后入库", "页面展示", "用户处理",
                 "页面提交回复，服务端受理", "后台线程发送到平台", "平台回执确认"],
            )
        for step in self.steps:
            self.assertIn(step["status"], contract)
            for key in ("step", "input", "output", "status"):
                self.assertTrue(step[key], f"步骤 {step['step']} 的 {key} 为空")
            self.assertIn("exception", step)
            self.assertIsNone(step["exception"])

    def test_state_history_records_every_transition_in_order(self):
        for message_id in (self.dingtalk_id, self.feishu_id):
            rows = self.rig.repo.store.history(message_id)
            self.assertEqual([row["to_status"] for row in rows], list(LOOP_STATUSES))
            previous = None
            for row in rows:
                self.assertEqual(row["from_status"], previous)
                previous = row["to_status"]

    def test_reply_is_sent_on_the_original_platform_channel(self):
        dingtalk_request = self.loop_requests["dingtalk"][-1]
        self.assertEqual(dingtalk_request["channel"], "robot_chat")
        self.assertEqual(dingtalk_request["body"]["userIds"], ["staff-qa03-1"])
        feishu_request = self.loop_requests["feishu"][-1]
        self.assertEqual(feishu_request["channel"], "reply")
        self.assertEqual(feishu_request["message_id"], "om_qa03_fs_1")
        self.assertEqual(self.rig.repo.latest_outbox(self.dingtalk_id)["outbox_status"], "sent")
        self.assertEqual(self.rig.repo.latest_outbox(self.feishu_id)["outbox_status"], "sent")

    def test_todo_list_tracks_the_message_through_the_loop(self):
        for start in (0, 7):
            self.assertEqual(self.steps[start + 1]["output"]["todo_status"], "pending")
            self.assertNotEqual(self.steps[start + 3]["output"]["todo_status"], "pending")
            self.assertEqual(self.steps[start + 6]["output"]["todo_status"], "processed")

    def test_runtime_and_api_events_are_separated_with_monotonic_cursor(self):
        types = [event["type"] for event in self.events]
        for required in ("message.created", API_REPLY_EVENT, API_PROCESS_EVENT):
            self.assertIn(required, types)
        cursors = [event["cursor"] for event in self.events]
        self.assertTrue(all(isinstance(cursor, int) for cursor in cursors))
        self.assertEqual(cursors, sorted(cursors))
        runtime_types = {event["type"] for event in self.events if event["emitter"] == RUNTIME_EMITTER}
        self.assertIn("message.created", runtime_types)
        self.assertIn("message.status_changed", runtime_types)
        api_types = {event["type"] for event in self.events if event["emitter"] == API_EMITTER}
        self.assertEqual(api_types, {API_REPLY_EVENT, API_PROCESS_EVENT})

    def test_duplicate_webhook_is_visible_and_not_stored_twice(self):
        fault = self.fault("duplicate")
        self.assertTrue(fault["visible"])
        self.assertEqual(fault["observed_status"], "ignored")
        self.assertEqual(fault["observed"]["message_count_before"], fault["observed"]["message_count_after"])
        self.assertEqual(fault["observed"]["broadcast_after_replay"], [])

    def test_send_failure_is_visible_and_retry_recovers(self):
        fault = self.fault("send_failed")
        self.assertTrue(fault["visible"])
        self.assertEqual(fault["observed_status"], "send_failed")
        self.assertIn("message.send_failed", fault["observed"]["broadcast"])
        self.assertTrue(fault["observed"]["failure_list"][0]["retryable"])
        self.assertEqual(fault["observed"]["retry"]["status_after_retry"], "replied")

    def test_malformed_event_is_rejected_without_storage(self):
        fault = self.fault("parse_failed")
        self.assertTrue(fault["visible"])
        self.assertEqual(fault["observed"]["result"], "parse_failed")
        self.assertEqual(fault["observed"]["message_count_before"], fault["observed"]["message_count_after"])

    def test_missing_receipt_is_listed_as_timeout(self):
        fault = self.fault("receipt_timeout")
        self.assertTrue(fault["visible"])
        self.assertEqual(fault["observed_status"], "replied")
        self.assertEqual(fault["observed"]["failure_list"][0]["kind"], "receipt_timeout")


class ApiLayerWiringTests(unittest.TestCase):
    """接口层无法在验证解释器中导入，这里只核对其广播语句与仓储调用的接线。"""

    def setUp(self):
        tree = ast.parse(APP_FILE.read_text(encoding="utf-8"))
        self.functions = {
            node.name: node for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }

    def test_reply_endpoint_accepts_reply_and_broadcasts_then_sends_in_thread(self):
        reply = self.functions["reply_message"]
        names = _attribute_names(reply)
        self.assertIn("accept_reply", names)
        self.assertIn("Thread", names)
        self.assertIn("send", names)
        self.assertEqual(_broadcast_types(reply), [API_REPLY_EVENT])

    def test_process_endpoint_advances_state_and_broadcasts_status_change(self):
        process = self.functions["process_message"]
        self.assertIn("process", _attribute_names(process))
        self.assertEqual(_broadcast_types(process), [API_PROCESS_EVENT])

    def test_confirm_entry_is_wired_by_cl01(self):
        """CL-01（2026-12-14）接线后的如实口径：confirm 端点存在并调用 confirm_ack。

        原断言「接口层没有回执入口」记录的是 2026-12-09 走查时的事实；
        CL-01 按 ADR-0003 接线后该事实已变化，断言随事实更新，不是放宽验收。
        """
        confirm = self.functions.get("confirm_message")
        self.assertIsNotNone(confirm, "app.py 缺少 confirm 端点")
        self.assertIn("confirm_ack", _attribute_names(confirm))


class EvidenceArchiveTests(unittest.TestCase):
    def test_archived_evidence_matches_a_fresh_walkthrough(self):
        self.assertTrue(EVIDENCE_FILE.is_file(), f"证据未归档：先执行 {RECORD_COMMAND}")
        archived = json.loads(EVIDENCE_FILE.read_text(encoding="utf-8"))
        fresh = build_evidence()
        self.assertEqual(
            [step["status"] for step in archived["steps"]], [step["status"] for step in fresh["steps"]]
        )
        self.assertEqual(
            [step["step"] for step in archived["steps"]], [step["step"] for step in fresh["steps"]]
        )
        self.assertEqual(
            [event["type"] for event in archived["events"]], [event["type"] for event in fresh["events"]]
        )
        self.assertEqual(
            [fault["scenario"] for fault in archived["faults"]],
            [fault["scenario"] for fault in fresh["faults"]],
        )
        for fault in archived["faults"]:
            self.assertIn(fault["scenario"], ("duplicate", "send_failed", "parse_failed", "receipt_timeout"))
            self.assertTrue(fault["visible"], f"{fault['scenario']} 在入口侧不可见")


if __name__ == "__main__":
    if "--record" in sys.argv[1:]:
        raise SystemExit(record())
    unittest.main()
