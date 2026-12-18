"""一键离线闭环演示：打印文件传输双向闭环的每一步，不连平台、不落仓库文件。

运行：``python prototype/file_transfer/demo.py``
输出中的 errcode=0 / code=0 全部来自 MockTransport，不代表平台连通。
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import server  # noqa: E402


def run(platform: str, svc: server.FileTransferService, event: str, request: str) -> dict:
    print(f"\n=== {platform} 闭环 ===")
    inbound = svc.ingest(
        platform=platform, name="入站清单.pdf", mime="application/pdf",
        data=("%PDF-1.7 inbound " + platform).encode(),
        platform_event_id=event, platform_file_id=f"pf-{platform}-001",
    )["message"]
    mid = inbound["id"]
    a = inbound["content"]["attachments"][0]
    print(f"① 入站   #{mid} {a['file_name']} {a['size_bytes']}B sha={a['checksum_sha256'][:12]}… → {inbound['status']}")
    print(f"② 展示   → {svc.mark_displayed(mid)['status']}")
    print(f"③ 处理   → {svc.mark_processed(mid)['status']}")
    data, name, _ = svc.download(mid)
    print(f"④ 下载   {name} {len(data)}B（SHA-256 已复核）")

    result = svc.reply_with_file(
        mid, name="回复说明.pdf", mime="application/pdf",
        data=("%PDF-1.7 reply " + platform).encode(), client_request_id=request,
    )
    out = result["message"]
    print(f"⑤ 上传+回复 #{out['id']} 通道 {' → '.join(c['channel'] for c in result['platform_calls'])}"
          f" 平台码={result['platform_response']['platform_code']} (mock)")
    print(f"⑥ 回流   入站={svc.get_message(mid)['status']} 出站={out['status']}")
    print(f"⑦ 回执   → {svc.confirm(mid)['status']}，时间线 {len(svc.timeline(mid))} 条")
    return {
        "platform": platform, "inbound_id": mid, "outbound_id": out["id"],
        "final_inbound_status": svc.get_message(mid)["status"],
        "final_outbound_status": out["status"],
        "platform_calls": [c["channel"] for c in result["platform_calls"]],
        "platform_response": result["platform_response"],
        "timeline_length": len(svc.timeline(mid)),
    }


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        svc = server.FileTransferService(Path(tmp) / "store")
        summary = [run("feishu", svc, "demo-evt-feishu", "demo-req-feishu-001"),
                   run("dingtalk", svc, "demo-evt-dingtalk", "demo-req-dingtalk-001")]
    print("\n=== 摘要（离线 mock，非验收证据） ===")
    import json
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"\n共 {len(svc.list_messages())} 条消息（2 入站 + 2 出站），全部状态已回流。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
