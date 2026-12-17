#!/usr/bin/env python3
"""IM-07 可选增强验证器：选择「AI 摘要」路线（复用 PROD-06 已实现能力）。

由 Super 依据 IM-07 DoD（不阻塞 G4；主闭环自动化回归无失败；AI 调用失败可降级）
与 AGENTS.md §4 定义并冻结；本验证器位于受保护路径，passes 只由 harness.py verify 写入。
human_required=false；IM-07 为 Could 可选任务（可选第三平台或 AI 摘要），本轮选 AI 摘要。

量化阈值（8 项，全部硬性；任一不满足即退出码 1）：
 1. 交付物 4/4：范围说明、报告、证据 JSON、探针脚本存在且非空。
 2. 路线范围 4/4：scope 写「AI 摘要」与「第三平台」未做；evidence.route=ai_summary 且
    third_platform_implemented=false；report 如实说明不选第三平台。
 3. 成功摘要 4/4：live_probe.ok；success.degraded=false / source=ai / summary_len>=10；
    success.message_id 与 thread_message_id 一致。
 4. 降级覆盖 4/4：live missing_key 降级（degraded=true / source=rule / 前缀【规则式摘要】）；
    degrade_cases 含 provider_error/timeout/missing_key/budget_exceeded 四类；
    service.py 与 tests/test_ai_provider.py 均含这四个 error_kind。
 5. 只读主闭环 4/4：read_only 的 status/version/outbox 不变；service.py 不调用 update_status /
    outbox；app.py 有 summary 路由与 require；report 说明只读。
 6. 回归不阻塞 G4 4/4：evidence.regression 有 product_tests>=273、harness_tests>=33、
    main_loop_exit_code=0；gate_state.json 的 G4 passed；report 含 273/33/G4。
 7. 证据绑定 4/4：evidence.sha256 的 report/scope/probe 与实际 LF 规范字节一致；
    report 含证据路径与 evidence 的 SHA-256。
 8. 报告与红线 4/4：report>=2000 字符、scope>=800 字符；report 含 AI 摘要/降级/证据路径/回归/边界；
    文档与证据中硬编码凭据 0 处。

边界：IM-07 选择的 AI 摘要路线是 PROD-06 能力的可选任务验收；未实现第三平台并不冒充；
AI 仍为 Mock 供应商离线验证（非真实供应商实测）；本验证器不把预期写成已通过。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

MIN_CASES = 4
REPORT_MIN_CHARS = 2000
SCOPE_MIN_CHARS = 800

SPEC = {
    "scope": "docs/design/im07-ai-summary-scope.md",
    "report": "docs/testing/im07-ai-summary-report.md",
    "evidence": ".harness/evidence/IM-07/ai-summary.json",
    "probe": "scripts/im07_ai_summary_probe.py",
}
DEGRADE_KINDS = ("provider_error", "timeout", "missing_key", "budget_exceeded")
HARDCODED_CREDENTIAL = re.compile(
    r"(?i)(?:app[_-]?secret|client[_-]?secret|access[_-]?token|api[_-]?key|"
    r"encrypt[_-]?key|aes[_-]?key|verification[_-]?token|password)[\"']?\s*[:=]\s*"
    r"['\"][^'\"\s]{8,}['\"]"
)


class Report:
    def __init__(self) -> None:
        self.items: list[tuple[str, bool, list[str]]] = []

    def add(self, label: str, ok: bool, details: list[str] | None = None) -> None:
        self.items.append((label, bool(ok), details or []))

    def checks(self, label: str, checks: list[tuple[str, bool]]) -> None:
        passed = sum(1 for _, ok in checks if ok)
        self.add(f"{label} {passed}/{len(checks)}", passed == len(checks),
                 [name for name, ok in checks if not ok])

    def finish(self) -> int:
        passed = sum(1 for _, ok, _ in self.items if ok)
        for label, ok, details in self.items:
            print(f"[{'PASS' if ok else 'FAIL'}] {label}")
            for detail in details:
                print(f"       - {detail}")
        total = len(self.items)
        print(f"im07 optional check: {'PASS' if passed == total else 'FAIL'} ({passed}/{total} 项通过)")
        return 0 if passed == total else 1


def read_text(path: Path) -> str:
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8", errors="ignore")


def sha256_lf(path: Path) -> str:
    if not path.is_file():
        return ""
    data = path.read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


def load_json(path: Path) -> dict:
    try:
        value = json.loads(read_text(path))
        return value if isinstance(value, dict) else {}
    except (json.JSONDecodeError, TypeError):
        return {}


def check_deliverables(root: Path, report: Report) -> None:
    missing = [rel for rel in SPEC.values() if not (root / rel).is_file() or (root / rel).stat().st_size == 0]
    report.add(f"交付物 {len(SPEC) - len(missing)}/{len(SPEC)}", not missing,
               [f"缺失或为空: {rel}" for rel in missing])


def check_route(scope: str, report_text: str, evidence: dict, report: Report) -> None:
    report.checks("路线范围", [
        ("scope 含 IM-07 / AI 摘要 / 第三平台", all(t in scope for t in ("IM-07", "AI 摘要", "第三平台"))),
        ("evidence.route=ai_summary 且 third_platform_implemented=false",
         evidence.get("route") == "ai_summary" and evidence.get("third_platform_implemented") is False),
        ("report 说明不选第三平台（未实现/不做）",
         "第三平台" in report_text and any(t in report_text for t in ("未实现", "未做", "不实现", "不选"))),
        ("scope 明确所选范围与不做事项", "范围" in scope and any(t in scope for t in ("不做", "不实现", "不选"))),
    ])


def check_success(evidence: dict, report: Report) -> None:
    live = evidence.get("live_probe") if isinstance(evidence.get("live_probe"), dict) else {}
    success = live.get("success") if isinstance(live.get("success"), dict) else {}
    report.checks("成功摘要", [
        ("live_probe.ok=true", live.get("ok") is True),
        ("success.degraded=false 且 source=ai", success.get("degraded") is False and success.get("source") == "ai"),
        ("success.summary 非空且 >=10 字符", isinstance(success.get("summary"), str) and len(success["summary"]) >= 10),
        ("success.message_id 等于 thread_message_id",
         str(success.get("message_id")) == str(evidence.get("thread_message_id")) and success.get("message_id") is not None),
    ])


def check_degrade(root: Path, evidence: dict, report: Report) -> None:
    live = evidence.get("live_probe") if isinstance(evidence.get("live_probe"), dict) else {}
    deg = live.get("degrade") if isinstance(live.get("degrade"), dict) else {}
    cases = evidence.get("degrade_cases") or []
    service = read_text(root / "src/runtime/ai/service.py")
    tests = read_text(root / "tests/test_ai_provider.py")
    report.checks("降级覆盖", [
        ("live missing_key 降级：degraded=true / source=rule", deg.get("degraded") is True and deg.get("source") == "rule" and deg.get("error_kind") == "missing_key"),
        ("降级摘要前缀【规则式摘要】", str(deg.get("summary", "")).startswith("【规则式摘要】")),
        ("degrade_cases 含四类 error_kind", all(k in cases for k in DEGRADE_KINDS)),
        ("service.py 与 test_ai_provider.py 均含四类 error_kind",
         all(k in service for k in DEGRADE_KINDS) and all(k in tests for k in DEGRADE_KINDS)),
    ])


def check_readonly(root: Path, evidence: dict, report_text: str, report: Report) -> None:
    live = evidence.get("live_probe") if isinstance(evidence.get("live_probe"), dict) else {}
    ro = live.get("read_only") if isinstance(live.get("read_only"), dict) else {}
    service = read_text(root / "src/runtime/ai/service.py")
    app = read_text(root / "src/runtime/app.py")
    report.checks("只读主闭环", [
        ("status/version 摘要前后不变",
         ro.get("status_before") == ro.get("status_after") and ro.get("version_before") == ro.get("version_after")
         and ro.get("status_before") is not None),
        ("outbox 数摘要前后不变", ro.get("outbox_before") == ro.get("outbox_after") and ro.get("outbox_before") is not None),
        ("service.py 不调用 update_status/outbox", "update_status" not in service and "outbox" not in service),
        ("app.py 有 summary 路由 + require；report 说明只读",
         "/summary" in app and "ai.summarize" in app and "只读" in report_text),
    ])


def check_regression(root: Path, evidence: dict, report_text: str, report: Report) -> None:
    reg = evidence.get("regression") if isinstance(evidence.get("regression"), dict) else {}
    gate_state = load_json(root / ".harness/gate_state.json")
    gates = gate_state.get("gates") if isinstance(gate_state.get("gates"), dict) else {}
    g4 = gates.get("G4") if isinstance(gates.get("G4"), dict) else {}
    report.checks("回归不阻塞 G4", [
        ("product_tests>=273 且 harness_tests>=33",
         int(reg.get("product_tests") or 0) >= 273 and int(reg.get("harness_tests") or 0) >= 33),
        ("main_loop_exit_code=0 且 regression exit_code=0",
         reg.get("main_loop_exit_code") == 0 and reg.get("exit_code") == 0),
        ("gate_state G4 passed=true", g4.get("passed") is True),
        ("report 含 273 / 33 / G4", all(t in report_text for t in ("273", "33", "G4"))),
    ])


def check_binding(root: Path, evidence: dict, report_text: str, report: Report) -> None:
    hashes = evidence.get("sha256") if isinstance(evidence.get("sha256"), dict) else {}
    pairs = (("report", SPEC["report"]), ("scope", SPEC["scope"]), ("probe", SPEC["probe"]))
    bind_ok = all(hashes.get(key) == sha256_lf(root / rel) for key, rel in pairs)
    report.checks("证据绑定", [
        ("evidence.sha256 的 report/scope/probe 与实际一致", bind_ok),
        ("report 含证据路径", "证据路径" in report_text and SPEC["evidence"] in report_text),
        ("report 引用 scope 与 probe 路径",
         "im07-ai-summary-scope.md" in report_text and "im07_ai_summary_probe.py" in report_text),
        ("evidence 含 thread_message_id 与 route", bool(evidence.get("thread_message_id")) and evidence.get("route") == "ai_summary"),
    ])


def check_report(root: Path, report_text: str, scope: str, report: Report) -> None:
    hits = []
    for rel in ("scope", "report", "evidence"):
        for number, line in enumerate(read_text(root / SPEC[rel]).splitlines(), 1):
            if HARDCODED_CREDENTIAL.search(line):
                hits.append(f"{rel}:{number}")
    report.checks("报告与红线", [
        (f"report >= {REPORT_MIN_CHARS} 字符（实际 {len(report_text)}）", len(report_text) >= REPORT_MIN_CHARS),
        (f"scope >= {SCOPE_MIN_CHARS} 字符（实际 {len(scope)}）", len(scope) >= SCOPE_MIN_CHARS),
        ("report 含 AI 摘要 / 降级 / 证据路径 / 回归 / 边界",
         all(t in report_text for t in ("AI 摘要", "降级", "证据路径", "回归", "边界"))),
        ("硬编码凭据 0 处", not hits),
    ])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="IM-07 可选增强（AI 摘要）验证器")
    parser.add_argument("--root", help="待检查仓库根目录（默认脚本所在仓库）")
    parser.add_argument("--min-cases", type=int, default=MIN_CASES)
    args = parser.parse_args(argv)
    if args.min_cases <= 0:
        parser.error("min-cases 必须为正整数")
    root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parents[2]

    scope = read_text(root / SPEC["scope"])
    report_text = read_text(root / SPEC["report"])
    evidence = load_json(root / SPEC["evidence"])

    report = Report()
    check_deliverables(root, report)
    check_route(scope, report_text, evidence, report)
    check_success(evidence, report)
    check_degrade(root, evidence, report)
    check_readonly(root, evidence, report_text, report)
    check_regression(root, evidence, report_text, report)
    check_binding(root, evidence, report_text, report)
    check_report(root, report_text, scope, report)
    return report.finish()


if __name__ == "__main__":
    raise SystemExit(main())
