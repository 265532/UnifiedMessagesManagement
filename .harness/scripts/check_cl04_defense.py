#!/usr/bin/env python3
"""CL-04 模拟答辩与本地兜底环境验证器（Harness 治理层，非产品代码）。

由 Super 依据 CL-04 DoD（完成一次模拟答辩；架构、部署、状态流转问题有证据化回答；
兜底环境实测可启动）与 AGENTS.md §4 定义并冻结；本文件位于受保护路径，passes 只由
harness.py verify 写入；human_required=true，verify 须 --human-approved-by 真人。

量化阈值（8 项，全部硬性；任一不满足即退出码 1）：
 1. 交付物 6/6：QA 手册、模拟答辩报告、兜底 Runbook、defense.json、
    fallback-probe.json、兜底探针脚本存在且非空。
 2. 模拟答辩 4/4：session 含 date/started_at/duration_minutes/format/questioner/answerer；
    completed=true 且 rounds>=2；问题数 >= --min-questions（默认 12）；报告含「模拟答辩」。
 3. 三域覆盖 4/4：architecture/deployment/state 三类齐全；每类 >=5 题；每题有 id 与问题；
    每题回答 >=40 字符。
 4. 证据化回答 4/4：每题 evidence 非空；所有 evidence 路径真实存在；去重证据 >=10 份；
    QA 手册包含这些证据路径并出现「证据」。
 5. 如实边界 4/4：文档同时注明 演示模式 / MockTransport / SQLite，且含
    未接入|未切换|尚未 与 非真实平台|未真机|不代表真实平台|不等于 之一；
    QA 三域标签齐全；凭据红线 0 命中。
 6. 兜底实测 4/4：fallback-probe.json 的 ok/started 为真、health_status=200、
    login_ok=true、demo_mode=true、注入消息 >=1、cleanup=true、command 含探针名。
 7. 兜底可复跑 4/4：探针含 demo_serve / /api/v1/health / cleanup / --out；
    Runbook 含复跑命令、8001、健康检查、演示模式且 >=800 字符；QA>=5000、report>=2000 字符。
 8. 证据绑定 4/4：defense.json.sha256 与 qa/report/runbook/fallback 实际字节一致；
    报告含「证据路径」与 defense.json 路径；含「人工复核」；evaluation.verdict=通过。

边界：验证器只做结构与事实存在性核对，不评价回答优劣；模拟答辩为文本评审记录
（评委为子 Agent 扮演），不是赛事官方答辩；兜底探针为演示模式（MockTransport），
不代表真实平台连通。--root 仅用于自测夹具。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

MIN_QUESTIONS = 12
CATEGORIES = ("architecture", "deployment", "state")
CATEGORY_MIN = 5
EVIDENCE_MIN = 10
QA_MIN_CHARS = 5000
REPORT_MIN_CHARS = 2000
RUNBOOK_MIN_CHARS = 800

SPEC = {
    "qa": "docs/testing/cl04-defense-qa.md",
    "report": "docs/testing/cl04-simulated-defense-report.md",
    "runbook": "docs/testing/cl04-fallback-runbook.md",
    "defense": ".harness/evidence/CL-04/defense.json",
    "fallback": ".harness/evidence/CL-04/fallback-probe.json",
    "probe": "scripts/cl04_fallback_probe.py",
}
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
        print(f"cl04 defense check: {'PASS' if passed == total else 'FAIL'} ({passed}/{total} 项通过)")
        return 0 if passed == total else 1


def read_text(path: Path) -> str:
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8", errors="ignore")


def sha256(path: Path) -> str:
    """LF 规范化字节哈希（与 Harness 其它验证器一致）。"""
    if not path.is_file():
        return ""
    data = path.read_bytes()
    if b"\0" not in data:
        data = data.replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


def load_json(path: Path):
    try:
        value = json.loads(read_text(path))
        return value if isinstance(value, dict) else {}
    except (json.JSONDecodeError, TypeError):
        return {}


def check_deliverables(root: Path, report: Report) -> None:
    missing = [rel for rel in SPEC.values() if not (root / rel).is_file() or (root / rel).stat().st_size == 0]
    report.add(f"交付物 {len(SPEC) - len(missing)}/{len(SPEC)}", not missing,
               [f"缺失或为空: {rel}" for rel in missing])


def check_session(evidence: dict, report_text: str, min_questions: int, report: Report) -> None:
    session = evidence.get("session") if isinstance(evidence.get("session"), dict) else {}
    fields = ("date", "started_at", "duration_minutes", "format", "questioner", "answerer")
    questions = evidence.get("questions") if isinstance(evidence.get("questions"), list) else []
    try:
        duration_ok = float(session.get("duration_minutes", 0)) >= 20
    except (TypeError, ValueError):
        duration_ok = False
    report.checks("模拟答辩", [
        ("session 六字段齐全（date/started_at/duration_minutes/format/questioner/answerer）",
         all(session.get(key) for key in fields) and duration_ok),
        ("completed=true 且 rounds>=2", evidence.get("completed") is True
         and isinstance(evidence.get("rounds"), int) and evidence.get("rounds") >= 2),
        (f"问题数 >= {min_questions}（实际 {len(questions)}）", len(questions) >= min_questions),
        ("报告含「模拟答辩」", "模拟答辩" in report_text),
    ])


def check_coverage(evidence: dict, report: Report) -> None:
    questions = [q for q in (evidence.get("questions") or []) if isinstance(q, dict)]
    counts = {cat: sum(1 for q in questions if q.get("category") == cat) for cat in CATEGORIES}
    long_answer_ok = all(
        isinstance(q.get("answer"), str) and len(q.get("answer", "").strip()) >= 40 for q in questions
    )
    report.checks("三域覆盖", [
        ("architecture / deployment / state 三类齐全", all(counts[c] > 0 for c in CATEGORIES)),
        (f"每类 >= {CATEGORY_MIN} 题（实际 {counts}）", all(counts[c] >= CATEGORY_MIN for c in CATEGORIES)),
        ("每题有唯一 id 与 >=10 字符问题",
         len({q.get("id") for q in questions}) == len(questions) and questions
         and all(isinstance(q.get("id"), str) and q.get("id") for q in questions)
         and all(isinstance(q.get("question"), str) and len(q["question"].strip()) >= 10 for q in questions)),
        ("每题回答 >=40 字符", long_answer_ok),
    ])


def check_evidence_answers(root: Path, evidence: dict, qa_text: str, report: Report) -> None:
    questions = [q for q in (evidence.get("questions") or []) if isinstance(q, dict)]
    paths: set[str] = set()
    bad_paths: list[str] = []
    missing_evidence: list[str] = []
    for q in questions:
        items = q.get("evidence")
        if not isinstance(items, list) or not items:
            missing_evidence.append(str(q.get("id")))
            continue
        for item in items:
            if not isinstance(item, str) or not item.strip():
                bad_paths.append(f"{q.get('id')}:非法证据")
                continue
            paths.add(item)
            if not (root / item).exists():
                bad_paths.append(item)
    report.checks("证据化回答", [
        ("每题 evidence 非空", not missing_evidence),
        ("evidence 路径真实存在", not bad_paths),
        (f"去重证据 >= {EVIDENCE_MIN} 份（实际 {len(paths)}）", len(paths) >= EVIDENCE_MIN),
        ("QA 手册包含证据引用与「证据」字样",
         "证据" in qa_text and sum(1 for p in paths if p in qa_text) >= EVIDENCE_MIN),
    ])


def check_boundaries(root: Path, qa_text: str, report_text: str, report: Report) -> None:
    combined = qa_text + "\n" + report_text
    boundary_ok = all(token in combined for token in ("演示模式", "MockTransport", "SQLite"))
    boundary_ok = boundary_ok and any(t in combined for t in ("未接入", "未切换", "尚未"))
    boundary_ok = boundary_ok and any(t in combined for t in ("非真实平台", "未真机", "不代表真实平台", "不等于"))
    hits = []
    for rel in (SPEC["qa"], SPEC["report"], SPEC["runbook"], SPEC["defense"], SPEC["fallback"]):
        for number, line in enumerate(read_text(root / rel).splitlines(), 1):
            if HARDCODED_CREDENTIAL.search(line):
                hits.append(f"{rel}:{number}")
    report.checks("如实边界", [
        ("演示模式 / MockTransport / SQLite 边界声明齐全", boundary_ok),
        ("QA 三域标签齐全（架构/部署/状态流转）",
         all(t in qa_text for t in ("架构", "部署", "状态流转"))),
        ("凭据红线 0 命中", not hits),
        ("报告含「边界」表述", "边界" in report_text),
    ])


def check_fallback(fallback: dict, report: Report) -> None:
    report.checks("兜底实测", [
        ("ok=true 且 started=true", fallback.get("ok") is True and fallback.get("started") is True),
        ("health_status=200", fallback.get("health_status") == 200),
        ("login_ok=true 且 demo_mode=true", fallback.get("login_ok") is True and fallback.get("demo_mode") is True),
        ("注入消息 >=1 且 cleanup=true",
         bool(fallback.get("injected_message_id") is not None)
         and int(fallback.get("messages_after_inject") or 0) >= 1
         and fallback.get("cleanup") is True),
    ])


def check_fallback_reproducible(root: Path, fallback: dict, qa_text: str, report_text: str, report: Report) -> None:
    probe = read_text(root / SPEC["probe"])
    runbook = read_text(root / SPEC["runbook"])
    report.checks("兜底可复跑", [
        ("探针含 demo_serve / /api/v1/health / cleanup / --out",
         all(t in probe for t in ("demo_serve", "/api/v1/health", "cleanup", "--out"))),
        ("Runbook 含复跑命令与 8001 / 健康检查 / 演示模式",
         all(t in runbook for t in ("python scripts/cl04_fallback_probe.py", "8001", "健康检查", "演示模式"))
         and len(runbook) >= RUNBOOK_MIN_CHARS),
        (f"QA 手册 >= {QA_MIN_CHARS} 字符（实际 {len(qa_text)}）", len(qa_text) >= QA_MIN_CHARS),
        (f"报告 >= {REPORT_MIN_CHARS} 字符（实际 {len(report_text)}）", len(report_text) >= REPORT_MIN_CHARS),
    ])


def check_binding(root: Path, defense: dict, report_text: str, report: Report) -> None:
    hashes = defense.get("sha256") if isinstance(defense.get("sha256"), dict) else {}
    pairs = (("qa", SPEC["qa"]), ("report", SPEC["report"]), ("runbook", SPEC["runbook"]), ("fallback", SPEC["fallback"]))
    bind_ok = all(hashes.get(key) == sha256(root / rel) for key, rel in pairs)
    evaluation = defense.get("evaluation") if isinstance(defense.get("evaluation"), dict) else {}
    report.checks("证据绑定", [
        ("defense.json.sha256 与 qa/report/runbook/fallback 实际哈希一致", bind_ok),
        ("报告含「证据路径」与 defense.json 路径",
         "证据路径" in report_text and SPEC["defense"] in report_text),
        ("报告含「人工复核」", "人工复核" in report_text),
        ("evaluation.verdict=通过", evaluation.get("verdict") == "通过"),
    ])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CL-04 模拟答辩与本地兜底验证器")
    parser.add_argument("--root", help="待检查仓库根目录（默认脚本所在仓库）")
    parser.add_argument("--min-questions", type=int, default=MIN_QUESTIONS)
    args = parser.parse_args(argv)
    if args.min_questions <= 0:
        parser.error("min-questions 必须为正整数")
    root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parents[2]

    qa_text = read_text(root / SPEC["qa"])
    report_text = read_text(root / SPEC["report"])
    evidence = load_json(root / SPEC["defense"])
    fallback = load_json(root / SPEC["fallback"])

    report = Report()
    check_deliverables(root, report)
    check_session(evidence, report_text, args.min_questions, report)
    check_coverage(evidence, report)
    check_evidence_answers(root, evidence, qa_text, report)
    check_boundaries(root, qa_text, report_text, report)
    check_fallback(fallback, report)
    check_fallback_reproducible(root, fallback, qa_text, report_text, report)
    check_binding(root, evidence, report_text, report)
    return report.finish()


if __name__ == "__main__":
    raise SystemExit(main())
