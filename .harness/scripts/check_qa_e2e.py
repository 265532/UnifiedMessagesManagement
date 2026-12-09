#!/usr/bin/env python3
"""QA-03 端到端闭环走查与初步演示独立验证器（Harness 治理层，非产品代码）。

由 Arch/Super 依据 QA-03 DoD（完整走通一个闭环场景；记录每步输入、输出、状态与
异常；初步视频或等效可复现记录归档）、QA-Agent 角色规则、docs/design/state-machine.md
与 docs/design/websocket-events.md 定义；本文件位于受保护路径，QA-Agent 无权修改。

量化阈值（8 项，全部硬性；任一不满足即退出码 1）：
  1. 交付物文件         3/3：走查测试、走查报告、证据 JSON 存在、非空、可解析
  2. 闭环状态覆盖       7/7：steps 覆盖 received/stored/displayed/processed/
                             replying/replied/confirmed，且不越出契约 status 枚举
  3. 每步记录字段       4/4：steps >= --min-steps，且每步含非空 step/input/output/status
                             与显式 exception 字段（无异常记 null，不得缺省）
  4. 运行时装配复用     4/4：测试经 RuntimeRepo/Ingress/OutboxSender/confirm_ack 走
                             真实运行时装配，而非仅核心 service 或静态原型
  5. 事件与回执         4/4：events 含 message.created / message.reply_accepted /
                             message.status_changed，confirmed 步有回执依据，cursor 单调不减
  6. 异常分支可见       2/2：faults >= --min-faults，每条含 scenario/observed_status/
                             visible=true，且至少覆盖 duplicate 或 send_failed 之一
  7. QA-03 套件执行     >= --min-test-count 项且全绿，无 skip/TODO
  8. 报告与证据绑定     1/1：报告含命令/退出码/用例数/环境/证据路径/阈值/步骤数，
                             登记的证据 SHA-256 与实际文件一致，明确 Mock 边界

证据 JSON 结构（.harness/evidence/QA-03/e2e-walkthrough.json）：
  {
    "schema_version": 1,
    "meta": {"command": ..., "environment": ..., "generated_at": ..., "git_head": ...},
    "steps": [{"step": ..., "input": ..., "output": ..., "status": ..., "exception": null|str}],
    "events": [{"type": ..., "cursor": int}],
    "faults": [{"scenario": ..., "observed_status": ..., "visible": true}]
  }

边界说明：
- 「等效可复现记录」= 证据 JSON + 报告登记的重跑命令与 SHA-256；证据由
  `python tests/test_qa_e2e.py --record` 显式生成归档，常规 unittest / 本验证器
  运行**不重写**证据文件，避免 CI 重跑造成哈希漂移。
- 走查允许注入 Mock transport 与时钟；**Mock/离线走查不等于真实平台端到端现场
  验收**，不得把 8/8 PASS 表述为飞书/钉钉真实闭环已走通。
- 只用 Python 标准库，跨平台、可重跑；--root 仅用于自测夹具。
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import importlib.util
import io
import json
import re
import sys
import unittest
from pathlib import Path

MIN_TEST_COUNT = 6
MIN_STEPS = 7
MIN_FAULTS = 1

TEST_FILE = "tests/test_qa_e2e.py"
REPORT_FILE = "docs/testing/e2e-walkthrough.md"
EVIDENCE_FILE = ".harness/evidence/QA-03/e2e-walkthrough.json"

LOOP_STATUSES = ("received", "stored", "displayed", "processed", "replying", "replied", "confirmed")
STEP_FIELDS = ("step", "input", "output", "status")
ASSEMBLY_MARKERS = ("RuntimeRepo", "Ingress", "OutboxSender", "confirm_ack")
REQUIRED_EVENTS = ("message.created", "message.reply_accepted", "message.status_changed")
FAULT_SCENARIOS = ("duplicate", "send_failed")
REPORT_FIELDS = ("命令", "退出码", "用例数", "环境", "证据路径", "阈值", "步骤数")
SKIP_TOKENS = ("@unittest.skip", "skipTest", "TODO", "pass  #")
VAGUE_WORDS = ("基本通过", "大致达标", "基本覆盖", "走查良好")


class Report:
    def __init__(self) -> None:
        self.items: list[tuple[str, bool, list[str]]] = []

    def add(self, label: str, ok: bool, details: list[str] | None = None) -> None:
        self.items.append((label, bool(ok), details or []))

    def checks(self, label: str, checks: list[tuple[str, bool]]) -> None:
        passed = sum(1 for _, ok in checks if ok)
        self.add(
            f"{label} {passed}/{len(checks)}",
            passed == len(checks),
            [name for name, ok in checks if not ok],
        )

    def finish(self) -> int:
        passed = sum(1 for _, ok, _ in self.items if ok)
        for label, ok, details in self.items:
            print(f"[{'PASS' if ok else 'FAIL'}] {label}")
            for detail in details:
                print(f"       - {detail}")
        total = len(self.items)
        print(f"QA-03 e2e check: {'PASS' if passed == total else 'FAIL'} ({passed}/{total} 项通过)")
        return 0 if passed == total else 1


def read_text(path: Path) -> str:
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8", errors="ignore")


def check_files(root: Path, report: Report) -> tuple[str, dict]:
    details: list[str] = []
    present = 0
    test_text = read_text(root / TEST_FILE)
    report_text = read_text(root / REPORT_FILE)
    evidence_text = read_text(root / EVIDENCE_FILE)
    evidence: dict = {}
    for relative, text in ((TEST_FILE, test_text), (REPORT_FILE, report_text), (EVIDENCE_FILE, evidence_text)):
        if not text:
            details.append(f"缺失或为空: {relative}")
            continue
        present += 1
        if relative == TEST_FILE:
            try:
                ast.parse(text, filename=relative)
            except SyntaxError as exc:
                details.append(f"{relative}: 语法错误 {exc}")
        if relative == EVIDENCE_FILE:
            try:
                parsed = json.loads(text)
                if isinstance(parsed, dict):
                    evidence = parsed
                else:
                    details.append(f"{relative}: 顶层必须是对象")
            except json.JSONDecodeError as exc:
                details.append(f"{relative}: JSON 解析失败 {exc}")
    report.add(f"交付物文件 {present}/3", present == 3 and not details, details)
    return test_text, evidence


def contract_statuses(root: Path) -> set[str]:
    text = read_text(root / "contracts/message.schema.json")
    if not text:
        return set()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return set()
    enum = data.get("properties", {}).get("status", {}).get("enum")
    return {str(value) for value in enum} if isinstance(enum, list) else set()


def steps_of(evidence: dict) -> list[dict]:
    steps = evidence.get("steps")
    return [item for item in steps if isinstance(item, dict)] if isinstance(steps, list) else []


def check_loop(evidence: dict, root: Path, report: Report) -> None:
    steps = steps_of(evidence)
    seen = {str(step.get("status")) for step in steps}
    enum = contract_statuses(root)
    missing = [status for status in LOOP_STATUSES if status not in seen]
    outside = sorted(seen - enum) if enum else ["契约 status 枚举缺失"]
    details = [f"未覆盖状态: {status}" for status in missing]
    details += [f"越出契约枚举: {status}" for status in outside]
    ok = not missing and not outside
    report.add(f"闭环状态覆盖 {len(LOOP_STATUSES) - len(missing)}/{len(LOOP_STATUSES)}", ok, details)


def check_step_fields(evidence: dict, minimum: int, report: Report) -> None:
    steps = steps_of(evidence)
    missing: dict[str, list[int]] = {field: [] for field in STEP_FIELDS}
    no_exception: list[int] = []
    for index, step in enumerate(steps, 1):
        for field in STEP_FIELDS:
            value = step.get(field)
            if value is None or (isinstance(value, (str, dict, list)) and not value):
                missing[field].append(index)
        if "exception" not in step:
            no_exception.append(index)
    checks = [
        (f"步骤数 {len(steps)} >= {minimum}", len(steps) >= minimum),
        ("每步含非空 step 字段", not missing["step"]),
        ("每步含非空 input/output", not missing["input"] and not missing["output"]),
        ("每步含 status 与显式 exception 字段", not missing["status"] and not no_exception),
    ]
    report.checks("每步记录字段", checks)
    for field, indexes in missing.items():
        if indexes:
            print(f"       · 缺少或为空 {field} 的步骤: {indexes[:10]}")
    if no_exception:
        print(f"       · 缺少显式 exception 字段的步骤: {no_exception[:10]}")


def check_assembly(test_text: str, report: Report) -> None:
    checks = [
        (f"测试引用运行时装配 {marker}", marker in test_text)
        for marker in ASSEMBLY_MARKERS
    ]
    report.checks("运行时装配复用", checks)


def check_events(evidence: dict, report: Report) -> None:
    events = evidence.get("events")
    events = [item for item in events if isinstance(item, dict)] if isinstance(events, list) else []
    types = {str(item.get("type")) for item in events}
    cursors = [item.get("cursor") for item in events]
    cursor_ok = bool(cursors) and all(
        isinstance(value, int) for value in cursors
    ) and all(a <= b for a, b in zip(cursors, cursors[1:]))
    confirmed_steps = [step for step in steps_of(evidence) if step.get("status") == "confirmed"]
    ack_ok = any(
        re.search(r"ack|receipt|回执|确认", json.dumps(step.get("output"), ensure_ascii=False))
        for step in confirmed_steps
    )
    checks = [
        ("events 含 3/3 契约事件类型", all(name in types for name in REQUIRED_EVENTS)),
        ("事件 cursor 为整数且单调不减", cursor_ok),
        ("confirmed 步有回执/确认依据", bool(confirmed_steps) and ack_ok),
        ("meta 登记重跑命令与环境", all(
            isinstance(evidence.get("meta", {}).get(field), str) and evidence["meta"][field].strip()
            for field in ("command", "environment")
        )),
    ]
    report.checks("事件与回执", checks)


def check_faults(evidence: dict, minimum: int, report: Report) -> None:
    faults = evidence.get("faults")
    faults = [item for item in faults if isinstance(item, dict)] if isinstance(faults, list) else []
    complete = [
        item for item in faults
        if item.get("scenario") and item.get("observed_status") and item.get("visible") is True
    ]
    scenarios = {str(item.get("scenario")) for item in faults}
    checks = [
        (f"完整故障记录 {len(complete)} >= {minimum}", len(complete) >= minimum),
        ("至少覆盖 duplicate 或 send_failed", any(name in text for text in scenarios for name in FAULT_SCENARIOS)),
    ]
    report.checks("异常分支可见", checks)


def run_qa_tests(root: Path, minimum: int, report: Report) -> None:
    details: list[str] = []
    suite = unittest.TestSuite()
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    path = root / TEST_FILE
    text = read_text(path)
    if not text:
        details.append(f"无法加载: {TEST_FILE}")
    else:
        for token in SKIP_TOKENS:
            if token in text:
                details.append(f"{TEST_FILE}: 存在跳过/未完成标记 {token}")
        try:
            spec = importlib.util.spec_from_file_location("_qa03_e2e", path)
            if spec is None or spec.loader is None:
                raise ImportError("无法创建模块加载器")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            suite.addTests(unittest.defaultTestLoader.loadTestsFromModule(module))
        except Exception as exc:  # noqa: BLE001 - 导入失败必须作为验证失败显示
            details.append(f"{TEST_FILE}: 导入失败 {type(exc).__name__}: {exc}")
    result = unittest.TextTestRunner(stream=io.StringIO()).run(suite)
    details.extend(f"失败: {test}" for test, _ in result.failures)
    details.extend(f"错误: {test}" for test, _ in result.errors)
    details.extend(f"跳过: {test}" for test, _ in result.skipped)
    if result.testsRun < minimum:
        details.append(f"用例数 {result.testsRun} < {minimum}")
    ok = not details and result.wasSuccessful() and not result.skipped and result.testsRun >= minimum
    report.add(
        f"QA-03 套件执行 {result.testsRun}/{minimum} 项，全绿={result.wasSuccessful()}",
        ok,
        details,
    )


def check_report(root: Path, args: argparse.Namespace, report: Report) -> None:
    text = read_text(root / REPORT_FILE)
    details = [f"缺少字段: {field}" for field in REPORT_FIELDS if field not in text]
    details += [f"模糊措辞: {word}" for word in VAGUE_WORDS if word in text]
    for value in (args.min_test_count, args.min_steps, args.min_faults):
        if re.search(rf"(?<![\d.]){value}(?![\d.])", text) is None:
            details.append(f"报告未写阈值: {value}")
    evidence_path = root / EVIDENCE_FILE
    if evidence_path.is_file():
        digest = hashlib.sha256(evidence_path.read_bytes()).hexdigest()
        if digest not in text:
            details.append("报告登记的证据 SHA-256 与实际文件不一致（证据变更后须重新归档并更新报告）")
    else:
        details.append(f"证据文件缺失: {EVIDENCE_FILE}")
    if not all(token in text for token in ("Mock", "真实平台", "不等于")):
        details.append("必须明确：Mock/离线走查不等于真实平台端到端现场验收")
    report.add("报告与证据绑定 1/1" if not details else "报告与证据绑定 0/1", not details, details)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="QA-03 端到端闭环走查验证器")
    parser.add_argument("--root", help="待检查的仓库根目录（默认本脚本所在仓库）")
    parser.add_argument("--min-test-count", type=int, default=MIN_TEST_COUNT)
    parser.add_argument("--min-steps", type=int, default=MIN_STEPS)
    parser.add_argument("--min-faults", type=int, default=MIN_FAULTS)
    args = parser.parse_args(argv)
    if min(args.min_test_count, args.min_steps, args.min_faults) <= 0:
        parser.error("所有数量阈值必须为正整数")
    root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parents[2]

    report = Report()
    test_text, evidence = check_files(root, report)
    check_loop(evidence, root, report)
    check_step_fields(evidence, args.min_steps, report)
    check_assembly(test_text, report)
    check_events(evidence, report)
    check_faults(evidence, args.min_faults, report)
    run_qa_tests(root, args.min_test_count, report)
    check_report(root, args, report)
    return report.finish()


if __name__ == "__main__":
    raise SystemExit(main())
