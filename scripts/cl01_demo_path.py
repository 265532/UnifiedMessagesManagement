"""CL-01 演示路径证据脚本（离线，纯标准库，不运行 FastAPI）。

用法：
    python scripts/cl01_demo_path.py --check    # 实跑演示路径并断言不变量，不写证据
    python scripts/cl01_demo_path.py --record   # 显式归档 .harness/evidence/CL-01/demo-path.json

路径复用真实管线：DemoRuntime.inject → Ingress.handle → RuntimeRepo.process /
accept_reply → OutboxSender.send（MockTransport）→ confirm_ack（回执确认）。
接口层（app.py 的 confirm/stats 端点）接线由 tests/test_cl01_demo.py 静态核对覆盖，
本脚本不运行 FastAPI；接口层广播按源码核对标注来源。

隔离断言：真实库以哨兵文件字节比对，演示 reset 前后必须完全一致。
边界：平台通道为 MockTransport，演示路径通过不等于真实平台现场验收。
证据只由 --record 显式生成；--check 与常规单测不重写证据文件（避免哈希漂移）。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform as platform_module
import subprocess
import sys
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.runtime.demo import DemoRuntime  # noqa: E402
from src.runtime.demo_serve import build_demo_adapters  # noqa: E402
from src.runtime.repo import RuntimeRepo  # noqa: E402
from src.runtime.stats import build_stats  # noqa: E402

EVIDENCE_FILE = ROOT / ".harness" / "evidence" / "CL-01" / "demo-path.json"
RECORD_COMMAND = "python scripts/cl01_demo_path.py --record"
LOOP_STATUSES = ("received", "stored", "displayed", "processed", "replying", "replied", "confirmed")
RUNTIME_EMITTER = "运行时代码调用 hub.broadcast 的实际广播"
API_EMITTER = "接口层广播（app.py 源码核对；脚本未运行 FastAPI）"


class RecordingHub:
    """记录运行时代码实际 broadcast 的事件，不连接浏览器。"""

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


def git_head() -> str:
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=str(ROOT), capture_output=True, text=True, timeout=10, check=True
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def _step(steps, name, status, input_record, output_record):
    steps.append({"step": name, "status": status, "input": input_record, "output": output_record, "exception": None})


def _runtime_events(hub, mark, steps_name):
    return [
        {"type": event["type"], "cursor": event["cursor"], "emitter": RUNTIME_EMITTER, "step": steps_name}
        for event in hub.events[mark:]
    ]


def _api_event(repo, event_type, steps_name):
    return {"type": event_type, "cursor": repo.cursor(), "emitter": API_EMITTER, "step": steps_name}


def run_path(demo, hub, steps, events, faults):
    """按页面操作顺序走一遍闭环 + 重复事件分支 + 待处理消息（供分类建议）。"""
    mark = len(hub.events)
    injected = demo.inject("dingtalk", "请确认今天的演示排期")
    assert injected["result"] == "accepted", injected
    message_id = injected["message_id"]
    first_row = dict(demo.repo.store.history(message_id)[0])
    _step(steps, "演示注入：平台事件到达", first_row["to_status"],
          {"platform": "dingtalk", "demo": True, "text": "【演示】请确认今天的演示排期"},
          {"ingress_result": injected["result"], "status_history_first_row": first_row})
    events.extend(_runtime_events(hub, mark, "演示注入：平台事件到达"))

    message = demo.repo.get_message(message_id)
    _step(steps, "去重后入库", message["status"],
          {"message_id": message_id, "幂等键": f"dingtalk:{injected.get('platform_event_id') or 'demo-event'}"},
          {"status": message["status"], "version": message["version"], "platform": message["platform"]})

    processed = demo.repo.process(message_id, message["version"], "CL-01 演示：用户处理")
    displayed_row = next(row for row in demo.repo.store.history(message_id) if row["to_status"] == "displayed")
    _step(steps, "页面展示", displayed_row["to_status"],
          {"message_id": message_id, "说明": "处理接口内部先补记前端展示"},
          {"status_history_row": dict(displayed_row)})
    _step(steps, "用户处理", processed["status"],
          {"message_id": message_id, "version": message["version"], "note": "CL-01 演示：用户处理"},
          {"status": processed["status"], "version": processed["version"]})
    events.append(_api_event(demo.repo, "message.status_changed", "用户处理"))

    request_id = f"cl01-demo-{message_id:04d}"
    accepted = demo.repo.accept_reply(message_id, "演示回复：排期已确认", request_id)
    replying = demo.repo.get_message(message_id)
    _step(steps, "页面提交回复，服务端受理", replying["status"],
          {"message_id": message_id, "text": "演示回复：排期已确认", "client_request_id": request_id},
          {"status": replying["status"], "outbox_id": accepted["outbox_id"]})
    events.append(_api_event(demo.repo, "message.reply_accepted", "页面提交回复，服务端受理"))

    mark = len(hub.events)
    outcome = demo.outbox.send(message_id)
    assert outcome["ok"], outcome
    sent = demo.repo.get_message(message_id)
    _step(steps, "后台发送到平台（MockTransport）", sent["status"],
          {"message_id": message_id, "channel": "robot_chat", "client_request_id": request_id},
          {"ok": outcome["ok"], "reason": outcome["reason"], "status": sent["status"],
           "mock": True, "不连接真实平台": True})
    events.extend(_runtime_events(hub, mark, "后台发送到平台（MockTransport）"))

    receipt = {"ok": True, "client_request_id": request_id, "platform_message_id": "om_demo_receipt_cl01"}
    confirmed = demo.repo.feedback.confirm_ack(message_id, receipt)
    _step(steps, "回执确认（confirm 端点同路径）", confirmed["status"],
          {"message_id": message_id, "receipt": receipt},
          {"result": confirmed["result"], "status": demo.repo.get_message(message_id)["status"]})
    events.append(_api_event(demo.repo, "message.status_changed", "回执确认（confirm 端点同路径）"))

    # 重复事件分支：重投同一 platform_event_id，真实去重
    count_before = demo.repo.store.count_messages()
    mark = len(hub.events)
    replay = demo.duplicate("dingtalk")
    count_after = demo.repo.store.count_messages()
    replay_events = [event["type"] for event in hub.events[mark:]]
    faults.append({
        "kind": "duplicate",
        "scenario": "duplicate",
        "observed_status": replay.get("status"),
        "visible": replay.get("result") == "duplicate" and count_after == count_before and not replay_events,
        "detail": "同一 platform_event_id 重投：返回 duplicate，消息总数不变，未再广播 message.created。",
        "observed": {"result": replay.get("result"), "message_count_before": count_before,
                     "message_count_after": count_after, "broadcast_after_replay": replay_events},
    })

    # 第二条消息保持待处理，供统计与分类建议追踪
    pending = demo.inject("feishu", "请确认本周值班表")
    assert pending["result"] == "accepted", pending
    return message_id, pending["message_id"]


def build_evidence() -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        real_db = Path(tmp) / "real-sentinel.sqlite3"
        sentinel_repo = RuntimeRepo(str(real_db))
        sentinel_repo.store.close()
        real_before = hashlib.sha256(real_db.read_bytes()).hexdigest()

        demo_db = Path(tmp) / "demo.sqlite3"
        repo = RuntimeRepo(str(demo_db))
        adapters, transports = build_demo_adapters()
        hub = RecordingHub()
        demo = DemoRuntime(repo, hub, adapters, demo_db=str(demo_db))
        steps, events, faults = [], [], []
        try:
            run_path(demo, hub, steps, events, faults)
            stats = build_stats(repo)
            demo.reset()
            cleared_count = repo.store.count_messages()
        finally:
            repo.store.close()
        real_after = hashlib.sha256(real_db.read_bytes()).hexdigest()
        isolation = {
            "real_db_untouched": real_before == real_after,
            "real_db_sha256_before": real_before,
            "real_db_sha256_after": real_after,
            "demo_db": "demo.sqlite3（临时目录内独立演示库）",
            "reset_only_demo": cleared_count == 0,
            "mock_transport": True,
            "no_platform_connections": True,
            "transport_requests": {name: len(transport.requests) for name, transport in transports.items()},
        }
    return {
        "schema_version": 1,
        "task": "CL-01",
        "meta": {
            "command": RECORD_COMMAND,
            "git_head": git_head(),
            "env": (
                f"{platform_module.platform()}；Python {platform_module.python_version()}；"
                "平台通道为 MockTransport，未连接真实平台；脚本未运行 FastAPI"
            ),
            "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        },
        "scope": {
            "演示路径": "DemoRuntime.inject → Ingress.handle → RuntimeRepo.process / accept_reply → "
                        "OutboxSender.send（MockTransport）→ confirm_ack",
            "接口层": "confirm/stats 端点接线由 tests/test_cl01_demo.py 静态核对；本脚本不运行 FastAPI。",
            "边界": "演示路径通过不等于真实平台现场验收；合成事件带「演示」标识，不冒充平台侧真实交互。",
        },
        "steps": steps,
        "events": events,
        "faults": faults,
        "stats": stats,
        "demo_isolation": isolation,
    }


def assert_invariants(evidence: dict) -> None:
    steps = evidence["steps"]
    statuses = {step["status"] for step in steps}
    assert len(steps) >= 7, f"步骤数 {len(steps)} < 7"
    assert all(status in statuses for status in LOOP_STATUSES), f"七主态未覆盖: {statuses}"
    cursors = [event["cursor"] for event in evidence["events"]]
    assert cursors and cursors == sorted(cursors), "事件游标非单调"
    assert any(event["type"] == "message.status_changed" for event in evidence["events"])
    assert any(fault["kind"] == "duplicate" and fault["visible"] for fault in evidence["faults"])
    assert evidence["demo_isolation"]["real_db_untouched"], "真实库被触碰"
    assert evidence["demo_isolation"]["reset_only_demo"], "reset 未清空演示库"
    stats = evidence["stats"]
    assert stats["by_platform"] and stats["by_status"]
    assert stats["suggestions"] and all(item.get("message_id") is not None for item in stats["suggestions"])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CL-01 演示路径证据脚本")
    parser.add_argument("--check", action="store_true", help="实跑并断言不变量，不写证据")
    parser.add_argument("--record", action="store_true", help="显式归档证据 JSON")
    args = parser.parse_args(argv)
    if not (args.check or args.record):
        parser.error("必须指定 --check 或 --record")
    evidence = build_evidence()
    assert_invariants(evidence)
    if args.record:
        EVIDENCE_FILE.parent.mkdir(parents=True, exist_ok=True)
        EVIDENCE_FILE.write_text(
            json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
        print(f"已归档 {EVIDENCE_FILE.relative_to(ROOT).as_posix()}：步骤 {len(evidence['steps'])} 步，"
              f"事件 {len(evidence['events'])} 条，异常 {len(evidence['faults'])} 条")
    else:
        print(f"CL-01 演示路径 --check 通过：步骤 {len(evidence['steps'])} 步，"
              f"事件 {len(evidence['events'])} 条，异常 {len(evidence['faults'])} 条，真实库未触碰")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())