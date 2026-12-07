#!/usr/bin/env python3
"""IM-04 钉钉真实收发证据采集器（本仓库 Adapter 参与的真实联调）。

边界：
- 仅用于已获人工批准的真实测试企业联调。本文件不含任何凭据值；运行时从
  ``--credentials-file`` 指定的本地未跟踪文件读取 AppKey / AppSecret。
- 入站由官方 ``dingtalk-stream`` SDK 长连接接收；消息归一化、出站载荷构造
  与发送编排全部调用 ``connectors/dingtalk_adapter.py``。
- 证据落盘前脱敏：``sessionWebhook``（含临时访问令牌）绝不落盘；``senderId``、
  ``senderNick``、``conversationId`` 不落盘，仅保留 SHA-256 指纹。
- 只回复精确匹配 ``--trigger`` 的消息；不群发、不查通讯录、不向非触发消息回复。
- 自测模式（``--self-test``）使用伪造事件与 Mock transport，只验证代码路径，
  不产生任何“真实证据”，输出不会写入仓库证据目录。

退出码：0=证据已写入；2=发送失败；3=超时；4=SDK 异常；5=凭证缺失。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import threading
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from connectors.dingtalk_adapter import DingTalkAdapter  # noqa: E402

DEFAULT_CREDENTIALS = ROOT / "docs" / "多平台连接器-信息.txt"
DEFAULT_EVIDENCE_DIR = ROOT / ".harness" / "evidence" / "IM-04"
DEFAULT_TRIGGER = "你好"
DEFAULT_REPLY = "你好呀，我是多平台智能连接机器人"


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_hex(value: str) -> str:
    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()


def parse_credentials(text: str) -> dict:
    """从本地凭据文件解析钉钉 AppKey / AppSecret；只返回字段值，不打印。"""

    def grab(label: str) -> str:
        match = re.search(rf"^{re.escape(label)}\s*[:：]\s*(\S+)", text, re.MULTILINE)
        return match.group(1) if match else ""

    app_key = grab("AppKey")
    app_secret = grab("AppSecret")
    if not (app_key and app_secret):
        raise SystemExit(5)
    return {"app_key": app_key, "app_secret": app_secret}


def post_json(url: str, body: dict, timeout: float = 20.0) -> tuple[int, dict]:
    """向平台发起真实 HTTP POST；返回 (HTTP 状态码, 平台 JSON 响应)。"""
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read().decode("utf-8", "replace")
        return response.status, json.loads(raw)


def write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def build_adapter(transport) -> DingTalkAdapter:
    # 入站归一化与 sessionWebhook 发送都不需要签名密钥；保持空值避免误用。
    return DingTalkAdapter(credentials={"client_id": "", "signing_key": ""}, transport=transport)


def make_receive_evidence(data: dict, unified: dict) -> dict:
    return {
        "schema": "im-evidence/1",
        "task": "IM-04",
        "platform": "dingtalk",
        "direction": "receive",
        "occurred_at": unified["occurred_at"],
        "captured_at": now_iso(),
        "result": "message_received_and_normalized",
        "message_type": unified["message_type"],
        "conversation_type": unified["conversation_type"],
        "text": unified["text"],
        "platform_event_id_sha256": sha256_hex(unified["event_id"]),
        "sender_id_sha256": sha256_hex(unified["sender_id"]),
        "conversation_id_sha256": sha256_hex(unified["conversation_id"]),
        "adapter": "connectors/dingtalk_adapter.py",
        "ingress": "dingtalk-stream SDK 长连接 -> DingTalkAdapter.normalize()",
        "redactions": [
            "sessionWebhook 未落盘",
            "senderId / senderNick / conversationId 未落盘（前两者仅哈希）",
        ],
    }


def make_send_evidence(
    unified: dict, outbound: dict, payload: dict, result: dict, http_status: int, response: dict
) -> dict:
    return {
        "schema": "im-evidence/1",
        "task": "IM-04",
        "platform": "dingtalk",
        "direction": "send",
        "occurred_at": now_iso(),
        "captured_at": now_iso(),
        "result": f"errcode={result.get('errcode')}; platform accepted reply",
        "channel": payload["channel"],
        "client_request_id": payload["client_request_id"],
        "text": outbound["text"],
        "http_status": http_status,
        "platform_response": response,
        "adapter_result": {
            "ok": bool(result.get("ok")),
            "errcode": result.get("errcode"),
            "attempts": result.get("attempts"),
        },
        "adapter": "connectors/dingtalk_adapter.py",
        "egress": "DingTalkAdapter.build_send_payload() + send() -> sessionWebhook",
        "redactions": ["sessionWebhook URL（含临时令牌）未落盘"],
    }


def run_self_test() -> int:
    """伪造事件 + Mock transport，仅验证归一化/载荷/发送/脱敏路径。"""
    fake_event = {
        "msgId": "self-test-msg",
        "senderId": "self-test-sender",
        "senderNick": "self-test-nick",
        "conversationType": "1",
        "conversationId": "self-test-conversation",
        "sessionWebhook": "https://example.invalid/session",
        "createAt": int(time.time() * 1000),
        "text": {"content": DEFAULT_TRIGGER},
    }
    adapter = build_adapter(lambda payload: {"errcode": 0, "errmsg": "ok"})
    unified = adapter.normalize(fake_event)
    outbound = {
        "text": DEFAULT_REPLY,
        "client_request_id": "self-test-reply",
        "channel": "session_webhook",
        "session_webhook": fake_event["sessionWebhook"],
    }
    payload = adapter.build_send_payload(outbound)
    result = adapter.send(payload)
    if not result.get("ok"):
        print("SELF_TEST_FAIL send")
        return 1
    evidence = make_receive_evidence(fake_event, unified)
    serialized = json.dumps(evidence, ensure_ascii=False)
    if "self-test-sender" in serialized or "self-test-conversation" in serialized:
        print("SELF_TEST_FAIL redaction")
        return 1
    with tempfile.TemporaryDirectory() as tmp:
        write_json(Path(tmp) / "receive.json", evidence)
        write_json(Path(tmp) / "send.json", make_send_evidence(
            unified, outbound, payload, result, 200, {"errcode": 0, "errmsg": "ok"}
        ))
    print("SELF_TEST_OK")
    return 0


def run_live(args: argparse.Namespace) -> int:
    credentials_path = Path(args.credentials_file)
    if not credentials_path.is_file():
        print("CREDENTIALS_FILE_MISSING")
        return 5
    credentials = parse_credentials(credentials_path.read_text(encoding="utf-8"))

    import logging

    from dingtalk_stream import AckMessage, ChatbotHandler, Credential, DingTalkStreamClient
    from dingtalk_stream.chatbot import ChatbotMessage

    logging.getLogger("dingtalk_stream").setLevel(logging.WARNING)
    logging.getLogger("websockets").setLevel(logging.WARNING)

    evidence_dir = Path(args.evidence_dir)
    capture: dict = {}

    def transport(payload: dict) -> dict:
        status, response = post_json(payload["url"], payload["body"])
        capture["http_status"] = status
        capture["response"] = response
        return response

    adapter = build_adapter(transport)
    client = DingTalkStreamClient(Credential(credentials["app_key"], credentials["app_secret"]))

    class EvidenceHandler(ChatbotHandler):
        async def process(self, callback):
            data = callback.data or {}
            print("EVENT_KEYS", ",".join(sorted(data.keys())), flush=True)
            try:
                unified = adapter.normalize(data)
            except Exception as exc:  # noqa: BLE001
                print("NORMALIZE_ERROR", type(exc).__name__, str(exc)[:160], flush=True)
                return AckMessage.STATUS_OK, "OK"
            if unified["text"].strip() != args.trigger:
                print("SKIP_NON_TRIGGER", flush=True)
                return AckMessage.STATUS_OK, "OK"
            print("MESSAGE_RECEIVED", unified["message_type"], flush=True)

            outbound = {
                "text": args.reply,
                "client_request_id": "im04-" + sha256_hex(unified["event_id"])[:16],
                "channel": "session_webhook",
                "session_webhook": data.get("sessionWebhook"),
            }
            try:
                payload = adapter.build_send_payload(outbound)
                result = adapter.send(payload)
            except Exception as exc:  # noqa: BLE001
                print("SEND_ERROR", type(exc).__name__, str(exc)[:160], flush=True)
                os._exit(2)

            if not result.get("ok"):
                print(
                    "SEND_FAILED",
                    json.dumps(
                        {"errcode": result.get("errcode"), "attempts": result.get("attempts")},
                        ensure_ascii=False,
                    ),
                    flush=True,
                )
                os._exit(2)

            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            receive_path = evidence_dir / f"receive-{stamp}.json"
            send_path = evidence_dir / f"send-{stamp}.json"
            write_json(receive_path, make_receive_evidence(data, unified))
            write_json(
                send_path,
                make_send_evidence(
                    unified,
                    outbound,
                    payload,
                    result,
                    int(capture.get("http_status", 0)),
                    capture.get("response", {}),
                ),
            )
            print("EVIDENCE_WRITTEN", receive_path.name, send_path.name, flush=True)
            os._exit(0)

    client.register_callback_handler(ChatbotMessage.TOPIC, EvidenceHandler())

    def on_timeout() -> None:
        print("TIMEOUT", flush=True)
        os._exit(3)

    timer = threading.Timer(args.timeout, on_timeout)
    timer.daemon = True
    timer.start()

    def connected_monitor() -> None:
        while client.websocket is None:
            time.sleep(0.5)
        print("CONNECTED", flush=True)

    threading.Thread(target=connected_monitor, daemon=True).start()

    print("CONNECTING", flush=True)
    try:
        token = client.get_access_token()
        print("TOKEN_OK" if token else "TOKEN_FAILED", flush=True)
        client.start_forever()
    except Exception as exc:  # noqa: BLE001
        print("STREAM_ERROR", type(exc).__name__, str(exc)[:160], flush=True)
        return 4
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="IM-04 钉钉真实收发证据采集器")
    parser.add_argument("--credentials-file", default=str(DEFAULT_CREDENTIALS))
    parser.add_argument("--evidence-dir", default=str(DEFAULT_EVIDENCE_DIR))
    parser.add_argument("--trigger", default=DEFAULT_TRIGGER)
    parser.add_argument("--reply", default=DEFAULT_REPLY)
    parser.add_argument("--timeout", type=float, default=600.0)
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args(argv)
    if args.self_test:
        return run_self_test()
    return run_live(args)


if __name__ == "__main__":
    raise SystemExit(main())
