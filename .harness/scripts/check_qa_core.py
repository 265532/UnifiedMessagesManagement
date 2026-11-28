#!/usr/bin/env python3
"""QA-01 核心单元测试独立验证器（Harness 治理层，非产品代码）。

由 Arch/Super 依据 QA-01 的 DoD（「格式映射、去重、状态机流转全绿」「覆盖率阈值
在验证命令中明确，不使用达标等模糊措辞」）与 QA-Agent 角色规则定义量化阈值；
本文件位于受保护路径，QA-Agent 无权修改。

量化阈值（8 项，全部硬性；任一不满足即退出码 1）：
  1. QA 测试与报告文件   3/3 存在、非空
  2. 核心模块被测引用     6/6（schema/state_machine/store/mapping/router/service）
  3. 场景覆盖             6/6（格式映射、去重、状态机、解析失败、发送失败、死信）
  4. 故障注入             5/5（重复事件、版本冲突、解析失败、发送失败、重试耗尽）
  5. 异常分支断言         assertRaises >= 8 处
  6. 行覆盖率             >= --min-line-coverage（默认 80，数值必须出现在验证命令中）
  7. 测试报告             含命令/退出码/用例数/环境/证据路径与阈值，且无「达标」等模糊措辞
  8. 无跳过与假绿         无 skip/TODO，且 QA 测试文件可被 ast 解析

边界说明：
- 覆盖率用标准库 `trace` 统计 `src/core/*.py` 的可执行行（ast.stmt.lineno）命中率，
  不依赖 coverage.py 等第三方包；跨平台、可重跑。
- 本验证器只判定 QA-01 的规则，不替 QA-Agent 写测试；补规则阶段运行必然 FAIL。
- `verification.commands` 不写入 `harness.py ci` 本身（ci 会重跑已通过任务的 commands，
  自引用会无限递归）。
"""

from __future__ import annotations

import argparse
import ast
import io
import re
import sys
import trace
import unittest
from pathlib import Path

MIN_LINE_COVERAGE = 80

QA_TEST_FILES = (
    "tests/test_qa_core_boundaries.py",
    "tests/test_qa_core_faults.py",
)
REPORT_FILE = "docs/testing/core-unit-report.md"

CORE_MODULES = (
    "schema", "state_machine", "store", "mapping", "router", "service",
)

SCENARIOS = {
    "格式映射": ("to_unified", "validate_message", "to_outbound"),
    "幂等去重": ("insert_inbound", "duplicate", "count_messages"),
    "状态机流转": ("can_transition", "ALLOWED_TRANSITIONS", "transition"),
    "解析失败": ("parse_failed", "MappingError"),
    "发送失败": ("send_failed", "mark_send_result"),
    "死信与重试": ("dead", "retry_send", "retry"),
}

FAULT_TOKENS = (
    "duplicate", "VersionConflict", "parse_failed", "send_failed", "retry_send",
)

REPORT_REQUIRED = (
    "命令", "退出码", "用例数", "环境", "证据路径", "min-line-coverage",
)
VAGUE_WORDS = ("覆盖率达标", "大致达标", "基本达标", "基本覆盖", "覆盖率良好")

SKIP_TOKENS = ("@unittest.skip", "skipTest", "TODO", "pass  #")


class Report:
    def __init__(self) -> None:
        self.items: list[tuple[str, bool, list[str]]] = []

    def add(self, label: str, ok: bool, details: list[str] | None = None) -> None:
        self.items.append((label, bool(ok), details or []))

    def finish(self) -> int:
        passed = sum(1 for _, ok, _ in self.items if ok)
        for label, ok, details in self.items:
            print(f"[{'PASS' if ok else 'FAIL'}] {label}")
            for detail in details:
                print(f"       - {detail}")
        total = len(self.items)
        print(f"QA-01 core-test check: {'PASS' if passed == total else 'FAIL'} ({passed}/{total} 项通过)")
        return 0 if passed == total else 1


def read_text(path: Path) -> str:
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8", errors="ignore")


def combined_test_text(root: Path) -> tuple[str, int, list[str]]:
    details: list[str] = []
    parts: list[str] = []
    present = 0
    for relative in QA_TEST_FILES + (REPORT_FILE,):
        path = root / relative
        if not path.is_file() or path.stat().st_size == 0:
            details.append(f"缺失或为空: {relative}")
        else:
            present += 1
            if relative != REPORT_FILE:
                parts.append(read_text(path))
    return "\n".join(parts), present, details


def check_files(root: Path, report: Report) -> str:
    text, present, details = combined_test_text(root)
    report.add(f"QA 测试与报告文件 {present}/3", present == 3, details)
    return text


def check_module_references(text: str, report: Report) -> None:
    matched = [name for name in CORE_MODULES if name in text]
    report.add(
        f"核心模块被测引用 {len(matched)}/{len(CORE_MODULES)}",
        len(matched) == len(CORE_MODULES),
        [f"未引用: {name}" for name in CORE_MODULES if name not in matched],
    )


def check_scenarios(text: str, report: Report) -> None:
    matched = [name for name, tokens in SCENARIOS.items() if any(token in text for token in tokens)]
    report.add(
        f"场景覆盖 {len(matched)}/{len(SCENARIOS)}",
        len(matched) == len(SCENARIOS),
        [f"未覆盖场景: {name}" for name in SCENARIOS if name not in matched],
    )


def check_fault_injection(text: str, report: Report) -> None:
    matched = [token for token in FAULT_TOKENS if token in text]
    report.add(
        f"故障注入 {len(matched)}/{len(FAULT_TOKENS)}",
        len(matched) == len(FAULT_TOKENS),
        [f"缺少故障注入: {token}" for token in FAULT_TOKENS if token not in matched],
    )


def check_assertions(text: str, report: Report) -> None:
    count = text.count("assertRaises")
    report.add(
        f"异常分支断言 {count}/8",
        count >= 8,
        [] if count >= 8 else [f"assertRaises 仅 {count} 处，阈值 8 处"],
    )


def executable_lines(root: Path) -> dict[str, set[int]]:
    result: dict[str, set[int]] = {}
    core = root / "src" / "core"
    if not core.is_dir():
        return result
    for path in sorted(core.glob("*.py")):
        try:
            tree = ast.parse(read_text(path), filename=str(path))
        except SyntaxError:
            continue
        lines = {
            node.lineno for node in ast.walk(tree)
            if isinstance(node, ast.stmt) and hasattr(node, "lineno")
        }
        result[str(path.resolve())] = lines
    return result


def measure_coverage(root: Path) -> tuple[float, int, bool]:
    """用标准库 trace 跑 QA 测试，返回 (覆盖率%, 用例数, 测试是否全绿)。"""
    expected = executable_lines(root)
    total = sum(len(lines) for lines in expected.values())
    if total == 0:
        return 0.0, 0, False
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    holder: dict[str, unittest.TestResult] = {}

    def run() -> None:
        suite = unittest.TestLoader().discover(
            str(root / "tests"), pattern="test_qa_*.py", top_level_dir=str(root)
        )
        holder["result"] = unittest.TextTestRunner(stream=io.StringIO()).run(suite)

    tracer = trace.Trace(
        count=1, trace=0,
        ignoredirs=[sys.prefix, sys.base_prefix, str(root / ".harness")],
    )
    try:
        tracer.runfunc(run)
    except Exception:
        return 0.0, 0, False
    hits: dict[str, set[int]] = {}
    for (filename, lineno), count in tracer.results().counts.items():
        if count:
            hits.setdefault(str(Path(filename).resolve()), set()).add(lineno)
    covered = sum(len(lines & hits.get(path, set())) for path, lines in expected.items())
    result = holder.get("result")
    tests_run = result.testsRun if result else 0
    all_green = bool(result and result.wasSuccessful() and tests_run > 0)
    return (100.0 * covered / total), tests_run, all_green


def check_coverage(root: Path, minimum: int, report: Report) -> None:
    percent, tests_run, all_green = measure_coverage(root)
    ok = percent >= minimum and all_green
    report.add(
        f"行覆盖率 {percent:.1f}% / 阈值 {minimum}%",
        ok,
        [f"QA 用例数={tests_run}，全绿={all_green}；统计范围 src/core/*.py 的可执行行"],
    )


def check_report(root: Path, report: Report) -> None:
    text = read_text(root / REPORT_FILE)
    missing = [token for token in REPORT_REQUIRED if token not in text]
    vague = [word for word in VAGUE_WORDS if word in text]
    report.add(
        "测试报告完整性 1/1" if not missing and not vague else "测试报告完整性 0/1",
        not missing and not vague,
        [f"缺少字段: {token}" for token in missing] + [f"模糊措辞: {word}" for word in vague],
    )


def check_no_skips(root: Path, report: Report) -> None:
    hits: list[str] = []
    parsed = 0
    for relative in QA_TEST_FILES:
        path = root / relative
        text = read_text(path)
        if not text:
            continue
        for token in SKIP_TOKENS:
            if token in text:
                hits.append(f"{relative}: {token}")
        try:
            ast.parse(text, filename=str(path))
            parsed += 1
        except SyntaxError as exc:
            hits.append(f"{relative}: 语法错误 {exc}")
    report.add(
        "无跳过与假绿 1/1" if not hits and parsed == 2 else "无跳过与假绿 0/1",
        not hits and parsed == 2,
        hits or [f"ast 解析通过 {parsed}/2"],
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="QA-01 核心单元测试验证器")
    parser.add_argument("--root", help="待检查的仓库根目录（默认本脚本所在仓库）")
    parser.add_argument(
        "--min-line-coverage", type=int, default=MIN_LINE_COVERAGE,
        help="src/core 行覆盖率下限（百分比，数值必须出现在验证命令中）",
    )
    args = parser.parse_args(argv)
    root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parents[2]

    report = Report()
    text = check_files(root, report)
    check_module_references(text, report)
    check_scenarios(text, report)
    check_fault_injection(text, report)
    check_assertions(text, report)
    check_coverage(root, args.min_line_coverage, report)
    check_report(root, report)
    check_no_skips(root, report)
    return report.finish()


if __name__ == "__main__":
    raise SystemExit(main())
