"""PROD-01 受保护验证器：平台回执主动查询（8 项量化阈值）。

阈值：
1. 交付物 2/2：可用性实测报告 md >= 1200 字符且含 PROD-01；证据 JSON 可解析
2. 双平台实测 2/2：证据双平台 availability ∈ {available, unavailable} + live_probe
   （probed_at/approved_by/code 或 http_status 齐全，真机实测须 Owner 批准留痕）；
   报告含 readStatus 与 read_users 两候选 API；不允许以 unverified 冒充实测
3. 查询通道 2/2：src/runtime/receipt_query.py 存在且含 confirmed 与 receipt_key；
   src/runtime/worker.py 接线 receipt_query
4. 结构化留存 2/2：outbox.py 留存 receipt_key；双 Adapter 之一含查询接口
   （query_receipt / readStatus / read_users）
5. 三分支单测 2/2：tests/test_receipt_query.py 含成功/失败/无权限三分支与降级断言关键词
6. 降级不阻断 1/1：查询失败保持 replied 且不阻断主闭环（代码或单测含降级语义）
7. 证据绑定 2/2：availability_report/tests SHA-256 与实际字节一致；method/platforms 齐全
8. 报告与红线 4/4：六字段 + 证据 JSON SHA-256 登记 + 硬编码凭据 0 + 实测/批准口径声明

Dev 无权修改本验证器；passes 只由 harness.py verify 写入。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

MIN_CHARS = 1200

PROD01_SPEC = {
    "task": "PROD-01",
    "availability": "docs/design/receipt-query-availability.md",
    "channel": "src/runtime/receipt_query.py",
    "worker": "src/runtime/worker.py",
    "outbox": "src/runtime/outbox.py",
    "tests": "tests/test_receipt_query.py",
    "evidence": ".harness/evidence/PROD-01/receipt-query.json",
    "report": "docs/testing/prod01-receipt-query-report.md",
    "platforms": ("dingtalk", "feishu"),
    "report_fields": ("命令", "退出码", "用例数", "环境", "证据路径", "阈值"),
    "availability_states": ("available", "unavailable"),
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
        print(f"prod01 receipt query check: {'PASS' if passed == total else 'FAIL'} ({passed}/{total} 项通过)")
        return 0 if passed == total else 1


def read_text(path: Path) -> str:
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8", errors="ignore")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PROD-01 平台回执主动查询验证器")
    parser.add_argument("--root", help="待检查的仓库根目录（默认本脚本所在仓库）")
    parser.add_argument("--min-chars", type=int, default=MIN_CHARS)
    args = parser.parse_args(argv)
    if args.min_chars <= 0:
        parser.error("阈值必须为正整数")
    root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parents[2]

    availability = read_text(root / PROD01_SPEC["availability"])
    channel = read_text(root / PROD01_SPEC["channel"])
    worker = read_text(root / PROD01_SPEC["worker"])
    outbox = read_text(root / PROD01_SPEC["outbox"])
    tests = read_text(root / PROD01_SPEC["tests"])
    report_text = read_text(root / PROD01_SPEC["report"])
    adapters = read_text(root / "connectors/dingtalk_adapter.py") + read_text(root / "connectors/feishu_adapter.py")
    report = Report()

    evidence = None
    try:
        evidence = json.loads(read_text(root / PROD01_SPEC["evidence"]))
        ev_ok = isinstance(evidence, dict)
    except (json.JSONDecodeError, TypeError):
        ev_ok = False
    report.checks("交付物", [
        (f"可用性报告 >= {args.min_chars} 字符且含 PROD-01（实测 {len(availability)}）",
         len(availability) >= args.min_chars and "PROD-01" in availability),
        ("证据 JSON 可解析", ev_ok),
    ])

    live_ok = False
    if isinstance(evidence, dict) and isinstance(evidence.get("platforms"), dict):
        per = []
        for platform in PROD01_SPEC["platforms"]:
            entry = evidence["platforms"].get(platform, {})
            probe = entry.get("live_probe", {}) if isinstance(entry, dict) else {}
            per.append(
                isinstance(entry, dict)
                and entry.get("availability") in PROD01_SPEC["availability_states"]
                and isinstance(probe, dict)
                and bool(probe.get("probed_at"))
                and bool(probe.get("approved_by"))
                and (probe.get("code") is not None or probe.get("http_status") is not None)
            )
        live_ok = all(per)
    report.checks("双平台实测", [
        ("双平台 availability 二态 + live_probe 批准留痕齐全", live_ok),
        ("报告含 readStatus 与 read_users 候选 API", "readStatus" in availability and "read_users" in availability),
    ])

    report.checks("查询通道", [
        ("receipt_query.py 含 confirmed 与 receipt_key", "confirmed" in channel and "receipt_key" in channel),
        ("worker.py 接线 receipt_query", "receipt_query" in worker),
    ])

    report.checks("结构化留存", [
        ("outbox.py 留存 receipt_key", "receipt_key" in outbox),
        ("Adapter 含回执查询接口", any(t in adapters for t in ("query_receipt", "readStatus", "read_users"))),
    ])

    branches = all(t in tests for t in ("success", "fail", "permission"))
    report.checks("三分支单测", [
        ("单测含成功/失败/无权限三分支", branches),
        ("单测含降级断言关键词", "degrade" in tests or "降级" in tests),
    ])

    degrade_ok = (("不阻断" in channel or "降级" in channel or "degrade" in channel)
                  and "replied" in channel) or (("不阻断" in tests or "降级" in tests) and "replied" in tests)
    report.checks("降级不阻断", [
        ("查询失败保持 replied 且不阻断主闭环", degrade_ok),
    ])

    bind_ok = False
    meta_ok = False
    if isinstance(evidence, dict):
        hashes = evidence.get("sha256", {})
        a_path = root / PROD01_SPEC["availability"]
        t_path = root / PROD01_SPEC["tests"]
        bind_ok = (isinstance(hashes, dict)
                   and a_path.is_file() and hashes.get("availability_report") == sha256(a_path)
                   and t_path.is_file() and hashes.get("tests") == sha256(t_path))
        meta_ok = bool(evidence.get("method")) and isinstance(evidence.get("platforms"), dict)
    report.checks("证据绑定", [
        ("availability_report/tests SHA-256 与实际字节一致", bind_ok),
        ("method/platforms 齐全", meta_ok),
    ])

    fields_ok = all(f in report_text for f in PROD01_SPEC["report_fields"])
    ev_path = root / PROD01_SPEC["evidence"]
    hash_ok = ev_path.is_file() and sha256(ev_path) in report_text
    hits = [
        f"{name}:{number}"
        for name, content in (("availability", availability), ("report", report_text))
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

    return report.finish()


if __name__ == "__main__":
    raise SystemExit(main())