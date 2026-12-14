"""PROD-02 受保护验证器：文件发送双 Adapter（8 项量化阈值）。

阈值：
1. 交付物 2/2：设计/实测报告 md >= 1200 字符且含 PROD-02；证据 JSON 可解析
2. 双 Adapter 文件/图片载荷 2/2：钉钉 sampleFile/sampleImageMsg 与 msgParam；
   飞书 msg_type file/image 与 file_key/image_key；build_send_payload 含 media 分支
3. 上传通道 2/2：transports 含 media_upload 与 multipart；双 Adapter 含 upload_media
4. 失败语义单测 2/2：tests/test_file_send.py 含 send_failed/retry/失败关闭关键词与
   缺 media 标识拒绝断言；Mock 标注
5. 双平台真机实测 2/2：证据双平台 live_probe（probed_at/approved_by/code 或 errcode 齐全）
   且 send_ok 二态如实；报告含 sampleFile 与 file_key 两候选关键字；不允许 unverified 冒充实测
6. 证据绑定 2/2：design/tests SHA-256 与实际字节一致；method/platforms 齐全
7. 报告与红线 4/4：六字段 + 证据 JSON SHA-256 登记 + 硬编码凭据 0 + 实测/批准口径
8. Mock 与真实分离 1/1：单测标注 Mock；证据 evidence_type=real 且 source_type=repository_adapter

Dev 无权修改本验证器；passes 只由 harness.py verify 写入。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

MIN_CHARS = 1200

SPEC = {
    "task": "PROD-02",
    "design": "docs/design/file-send-availability.md",
    "tests": "tests/test_file_send.py",
    "evidence": ".harness/evidence/PROD-02/file-send.json",
    "report": "docs/testing/prod02-file-send-report.md",
    "dingtalk": "connectors/dingtalk_adapter.py",
    "feishu": "connectors/feishu_adapter.py",
    "transports": "src/runtime/transports.py",
    "platforms": ("dingtalk", "feishu"),
    "report_fields": ("命令", "退出码", "用例数", "环境", "证据路径", "阈值"),
}

HARDCODED_CREDENTIAL = re.compile(
    r"(?i)(?:app[_-]?secret|client[_-]?secret|access[_-]?token|api[_-]?key|"
    r"encrypt[_-]?key|aes[_-]?key|verification[_-]?token|password)[\"']?\s*[:=]\s*"
    r"['\"][^'\"\s]{8,}['\"]"
)


class Report:
    def __init__(self) -> None:
        self.items: list[tuple[str, bool, list[str]]] = []

    def checks(self, label: str, checks: list[tuple[str, bool]]) -> None:
        passed = sum(1 for _, ok in checks if ok)
        self.items.append((f"{label} {passed}/{len(checks)}", passed == len(checks),
                           [name for name, ok in checks if not ok]))

    def finish(self) -> int:
        passed = sum(1 for _, ok, _ in self.items if ok)
        for label, ok, details in self.items:
            print(f"[{'PASS' if ok else 'FAIL'}] {label}")
            for detail in details:
                print(f"       - {detail}")
        total = len(self.items)
        print(f"prod02 file send check: {'PASS' if passed == total else 'FAIL'} ({passed}/{total} 项通过)")
        return 0 if passed == total else 1


def read_text(path: Path) -> str:
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8", errors="ignore")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PROD-02 文件发送双 Adapter 验证器")
    parser.add_argument("--root", help="待检查的仓库根目录（默认本脚本所在仓库）")
    parser.add_argument("--min-chars", type=int, default=MIN_CHARS)
    args = parser.parse_args(argv)
    if args.min_chars <= 0:
        parser.error("阈值必须为正整数")
    root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parents[2]

    design = read_text(root / SPEC["design"])
    tests = read_text(root / SPEC["tests"])
    report_text = read_text(root / SPEC["report"])
    dt = read_text(root / SPEC["dingtalk"])
    fs = read_text(root / SPEC["feishu"])
    tp = read_text(root / SPEC["transports"])
    report = Report()

    evidence = None
    try:
        evidence = json.loads(read_text(root / SPEC["evidence"]))
        ev_ok = isinstance(evidence, dict)
    except (json.JSONDecodeError, TypeError):
        ev_ok = False
    report.checks("交付物", [
        (f"设计/实测报告 >= {args.min_chars} 字符且含 PROD-02（实测 {len(design)}）",
         len(design) >= args.min_chars and "PROD-02" in design),
        ("证据 JSON 可解析", ev_ok),
    ])

    report.checks("双Adapter文件载荷", [
        ("钉钉 sampleFile/sampleImageMsg + msgParam + media 分支",
         all(t in dt for t in ("sampleFile", "sampleImageMsg", "msgParam", "media"))),
        ("飞书 msg_type file/image + file_key/image_key + media 分支",
         all(t in fs for t in ("file_key", "image_key", "media")) and "msg_type" in fs),
    ])

    report.checks("上传通道", [
        ("transports 含 media_upload 与 multipart", "media_upload" in tp and "multipart" in tp),
        ("双 Adapter 含 upload_media", "upload_media" in dt and "upload_media" in fs),
    ])

    report.checks("失败语义单测", [
        ("单测含 send_failed/retry/失败关闭语义", all(t in tests for t in ("send_failed", "retry", "失败关闭"))),
        ("单测含缺 media 标识拒绝与 Mock 标注", ("assertRaises" in tests) and ("mock" in tests.lower())),
    ])

    live_ok = False
    if isinstance(evidence, dict) and isinstance(evidence.get("platforms"), dict):
        per = []
        for platform in SPEC["platforms"]:
            entry = evidence["platforms"].get(platform, {})
            probe = entry.get("live_probe", {}) if isinstance(entry, dict) else {}
            per.append(
                isinstance(entry, dict)
                and isinstance(entry.get("send_ok"), bool)
                and isinstance(probe, dict)
                and bool(probe.get("probed_at"))
                and bool(probe.get("approved_by"))
                and (probe.get("code") is not None or probe.get("errcode") is not None
                     or probe.get("http_status") is not None)
            )
        live_ok = all(per)
    report.checks("双平台真机实测", [
        ("双平台 live_probe 批准留痕 + send_ok 二态如实", live_ok),
        ("报告含 sampleFile 与 file_key 候选关键字", "sampleFile" in design and "file_key" in design),
    ])

    bind_ok = False
    meta_ok = False
    if isinstance(evidence, dict):
        hashes = evidence.get("sha256", {})
        d_path = root / SPEC["design"]
        t_path = root / SPEC["tests"]
        bind_ok = (isinstance(hashes, dict)
                   and d_path.is_file() and hashes.get("design") == sha256(d_path)
                   and t_path.is_file() and hashes.get("tests") == sha256(t_path))
        meta_ok = bool(evidence.get("method")) and isinstance(evidence.get("platforms"), dict)
    report.checks("证据绑定", [
        ("design/tests SHA-256 与实际字节一致", bind_ok),
        ("method/platforms 齐全", meta_ok),
    ])

    fields_ok = all(f in report_text for f in SPEC["report_fields"])
    ev_path = root / SPEC["evidence"]
    hash_ok = ev_path.is_file() and sha256(ev_path) in report_text
    hits = [
        f"{name}:{number}"
        for name, content in (("design", design), ("report", report_text))
        for number, line in enumerate(content.splitlines(), 1)
        if HARDCODED_CREDENTIAL.search(line)
    ]
    caliber_ok = "实测" in report_text and "批准" in report_text
    report.checks("报告与红线", [
        ("报告六字段齐全", fields_ok),
        ("报告登记证据 JSON SHA-256 且一致", hash_ok),
        (f"硬编码凭据 0 处（命中: {hits or '无'}）", not hits),
        ("报告含实测与批准口径声明", caliber_ok),
    ])

    sep_ok = ("mock" in tests.lower()) and isinstance(evidence, dict) \
        and evidence.get("evidence_type") == "real" \
        and evidence.get("source_type") == "repository_adapter"
    report.checks("Mock与真实分离", [
        ("单测标注 Mock 且证据标注 real/repository_adapter", sep_ok),
    ])

    return report.finish()


if __name__ == "__main__":
    raise SystemExit(main())