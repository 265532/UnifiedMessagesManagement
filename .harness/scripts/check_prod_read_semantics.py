"""PROD-04 受保护验证器：已读/会话同步语义核实（8 项量化阈值）。

阈值：
1. 交付物 2/2：核实报告 md >= 1500 字符且标注 PROD-04；证据 JSON 可解析
2. 平台覆盖 2/2：钉钉/飞书各有独立章节且正文 >= 200 字符
3. 核实方法如实 2/2：声明官方文档核实 + 代码路径核实；声明未真机实测（不等于真机）
4. 已读结论 2/2：证据 JSON 双平台 read_mark_supported 三态之一 + basis 非空；报告含「已读」
5. 边界登记 1/1：非 supported 平台如实登记边界/限制，不冒充已支持
6. 变更记录 2/2：设计变更记录含 PROD-04 与 RA 起草；含 Owner 批准留痕（廖俊健，据真实对话）
7. 证据绑定 2/2：findings/change_record SHA-256 与实际字节一致；method/platforms 齐全
8. 报告与红线 4/4：六字段 + 证据 JSON SHA-256 登记 + 硬编码凭据 0 + 文档核实/真机口径声明

Dev 无权修改本验证器；passes 只由 harness.py verify 写入。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

MIN_CHARS = 1500
MIN_SECTION_CHARS = 200

PROD04_SPEC = {
    "task": "PROD-04",
    "findings": "docs/design/read-semantics-findings.md",
    "change_record": "docs/design/read-semantics-change-record.md",
    "evidence": ".harness/evidence/PROD-04/read-semantics.json",
    "report": "docs/testing/prod04-read-semantics-report.md",
    "platforms": ("钉钉", "飞书"),
    "report_fields": ("命令", "退出码", "用例数", "环境", "证据路径", "阈值"),
    "supported_states": ("supported", "unsupported", "unverified"),
}

HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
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
        print(f"prod04 read semantics check: {'PASS' if passed == total else 'FAIL'} ({passed}/{total} 项通过)")
        return 0 if passed == total else 1


def read_text(path: Path) -> str:
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8", errors="ignore")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def section_body(md: str, keyword: str) -> str:
    lines = md.splitlines()
    start = None
    level = 0
    for i, line in enumerate(lines):
        m = HEADING.match(line)
        if m and keyword in m.group(2):
            start = i + 1
            level = len(m.group(1))
            break
    if start is None:
        return ""
    body = []
    for line in lines[start:]:
        m = HEADING.match(line)
        if m and len(m.group(1)) <= level:
            break
        body.append(line)
    return "\n".join(body)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PROD-04 已读/会话同步语义核实验证器")
    parser.add_argument("--root", help="待检查的仓库根目录（默认本脚本所在仓库）")
    parser.add_argument("--min-chars", type=int, default=MIN_CHARS)
    parser.add_argument("--min-section-chars", type=int, default=MIN_SECTION_CHARS)
    args = parser.parse_args(argv)
    if min(args.min_chars, args.min_section_chars) <= 0:
        parser.error("阈值必须为正整数")
    root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parents[2]

    findings = read_text(root / PROD04_SPEC["findings"])
    change = read_text(root / PROD04_SPEC["change_record"])
    report_text = read_text(root / PROD04_SPEC["report"])
    report = Report()

    evidence = None
    try:
        evidence = json.loads(read_text(root / PROD04_SPEC["evidence"]))
        ev_ok = isinstance(evidence, dict)
    except (json.JSONDecodeError, TypeError):
        ev_ok = False
    report.checks("交付物", [
        (f"核实报告 >= {args.min_chars} 字符且含 PROD-04（实测 {len(findings)}）",
         len(findings) >= args.min_chars and "PROD-04" in findings),
        ("证据 JSON 可解析", ev_ok),
    ])

    cov = []
    for platform in PROD04_SPEC["platforms"]:
        body = section_body(findings, platform)
        cov.append((f"平台「{platform}」章节正文 >= {args.min_section_chars} 字符",
                    len(body.strip()) >= args.min_section_chars))
    report.checks("平台覆盖", cov)

    doc_based = ("官方文档" in findings) or ("文档核实" in findings)
    code_based = ("connectors/" in findings) or ("src/" in findings)
    not_live = any(t in findings for t in ("未真机", "非真机", "不等于真机"))
    report.checks("核实方法如实", [
        ("声明官方文档核实", doc_based),
        ("声明代码路径核实且未真机实测", code_based and not_live),
    ])

    states_ok = False
    if isinstance(evidence, dict):
        platforms = evidence.get("platforms", {})
        if isinstance(platforms, dict):
            per = []
            for platform in PROD04_SPEC["platforms"]:
                entry = platforms.get(platform, {})
                per.append(isinstance(entry, dict)
                           and entry.get("read_mark_supported") in PROD04_SPEC["supported_states"]
                           and bool(entry.get("basis")))
            states_ok = all(per)
    report.checks("已读结论", [
        ("双平台 read_mark_supported 三态 + basis 齐全", states_ok),
        ("报告含「已读」语义讨论", "已读" in findings),
    ])

    boundary_ok = False
    if isinstance(evidence, dict) and isinstance(evidence.get("platforms"), dict):
        non_supported = [p for p in PROD04_SPEC["platforms"]
                         if evidence["platforms"].get(p, {}).get("read_mark_supported") != "supported"]
        boundary_ok = (not non_supported) or (
            ("边界" in findings or "限制" in findings) and "如实" in findings)
    report.checks("边界登记", [
        ("非 supported 平台如实登记边界/限制", boundary_ok),
    ])

    report.checks("变更记录", [
        ("设计变更记录含 PROD-04 与 RA 起草", "PROD-04" in change and "RA" in change),
        ("含 Owner 批准留痕（廖俊健）", "批准" in change and "廖俊健" in change),
    ])

    bind_ok = False
    meta_ok = False
    if isinstance(evidence, dict):
        hashes = evidence.get("sha256", {})
        f_path = root / PROD04_SPEC["findings"]
        c_path = root / PROD04_SPEC["change_record"]
        bind_ok = (isinstance(hashes, dict)
                   and f_path.is_file() and hashes.get("findings") == sha256(f_path)
                   and c_path.is_file() and hashes.get("change_record") == sha256(c_path))
        meta_ok = bool(evidence.get("method")) and isinstance(evidence.get("platforms"), dict)
    report.checks("证据绑定", [
        ("findings/change_record SHA-256 与实际字节一致", bind_ok),
        ("method/platforms 齐全", meta_ok),
    ])

    fields_ok = all(f in report_text for f in PROD04_SPEC["report_fields"])
    ev_path = root / PROD04_SPEC["evidence"]
    hash_ok = ev_path.is_file() and sha256(ev_path) in report_text
    hits = [
        f"{name}:{number}"
        for name, content in (("findings", findings), ("report", report_text))
        for number, line in enumerate(content.splitlines(), 1)
        if HARDCODED_CREDENTIAL.search(line)
    ]
    caliber_ok = "文档核实" in report_text and "真机" in report_text
    report.checks("报告与红线", [
        ("报告六字段齐全", fields_ok),
        ("报告登记证据 JSON SHA-256 且一致", hash_ok),
        (f"硬编码凭据 0 处（命中: {hits or '无'}）", not hits),
        ("报告含文档核实与真机口径声明", caliber_ok),
    ])

    return report.finish()


if __name__ == "__main__":
    raise SystemExit(main())