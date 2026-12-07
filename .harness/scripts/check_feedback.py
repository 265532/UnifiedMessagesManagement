#!/usr/bin/env python3
"""IM-06 状态回流与待办聚合独立验证器（Harness 治理层，非产品代码）。

由 Arch/Super 依据 IM-06 DoD、冻结契约（contracts/message.schema.json、
contracts/openapi.json、docs/design/state-machine.md、docs/design/websocket-events.md）
与 M3 里程碑定义（.harness/execution-plan.json）定义量化阈值；本文件位于受保护路径，
Dev-Core 无权修改。IM-06 的 verification.files 把本文件列为证据，任务通过后改动任一
证据文件都会触发 harness.py ci 的「需重新 verify」。

用法：
  python .harness/scripts/check_feedback.py
  python .harness/scripts/check_feedback.py --root <临时夹具目录>

量化阈值（8 项，任一不满足即退出码 1）：
  1. 状态回流模块   1/1：src/core/feedback.py 存在、非空、含 4/4 接口标记
  2. 状态机复用     4/4：3 条合法转移放行 + 1 条非法转移拒绝（实际导入执行）
  3. 回执超时补偿   2/2：模块含超时/补偿标记 + 单测含超时与回执缺失用例
  4. 待办聚合       3/3：aggregate_todos、status/message_type 维度、状态引用不越出契约枚举
  5. 失败可见       3/3：前端 3 个失败态标签 + 异常中心重试入口 + 模块可列失败
  6. 入口侧接线     3/3：状态时间线 status_history、待办中心 status、模块 status_changed + 游标补拉契约
  7. 离线单测       1/1：tests/test_feedback.py 5/5 关键字、无 skip、ast 可解析
  8. M3 演示与边界  2/2：演示报告 6/6 字段 + 明确「离线演示不冒充平台侧现场验收」

边界说明：
- 本验证器只判定状态回流的内部一致性、超时补偿行为、失败可见、入口侧接线与可重跑
  的离线演示；**平台侧真实回执一致性属 DP/QA 联调与 G3 现场验收，静态检查、Mock
  单测与离线演示一律不冒充平台侧真实交互**。
- DoD「M3 可演示」中「三里程碑各由 Super Agent 现场验收」属 gate G3 职责，本验证器
  只要求可重跑的离线演示报告，不得把 8/8 PASS 表述为现场验收已通过。
- 不降低 DoD、不改写任务描述；只用 Python 标准库，跨平台、可重跑；--root 仅用于自测夹具。
"""

from __future__ import annotations

import argparse
import ast
import importlib.util
import json
from pathlib import Path

FEEDBACK_SPEC = {
    "module": "src/core/feedback.py",
    "tests": "tests/test_feedback.py",
    "demo": "docs/testing/m3-feedback-demo.md",
}

MODULE_MARKERS = (
    "confirm_ack",
    "compensate_timeout",
    "aggregate_todos",
    "FEEDBACK_TIMEOUT_SECONDS",
)
LEGAL_TRANSITIONS = (
    ("replied", "confirmed"),
    ("send_failed", "replying"),
    ("send_failed", "dead"),
)
ILLEGAL_TRANSITIONS = (("received", "confirmed"),)
TEST_TOKENS = ("unittest", "assertRaises", "timeout", "duplicate", "compensate")
DEMO_FIELDS = ("命令", "退出码", "用例数", "环境", "证据路径", "阈值")
DEMO_VAGUE = ("覆盖率达标", "基本通过", "大致达标", "演示完成即可")
SKIP_TOKENS = ("@unittest.skip", "skipTest", "pass  #")
KEY_STATUSES = ("replied", "confirmed", "send_failed", "dead")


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
        print(f"feedback check: {'PASS' if passed == total else 'FAIL'} ({passed}/{total} 项通过)")
        return 0 if passed == total else 1


def read_text(path: Path) -> str:
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8", errors="ignore")


def check_module(text: str, report: Report) -> None:
    matched = [marker for marker in MODULE_MARKERS if marker in text]
    ok = bool(text) and len(matched) == len(MODULE_MARKERS)
    report.add(
        "状态回流模块 1/1" if ok else "状态回流模块 0/1", ok,
        [] if ok else [f"缺失 {FEEDBACK_SPEC['module']} 或缺少标记: {marker}"
                       for marker in MODULE_MARKERS if marker not in matched],
    )


def check_state_machine(root: Path, report: Report) -> None:
    path = root / "src/core/state_machine.py"
    if not path.is_file():
        report.add("状态机复用 0/4", False, [f"缺失: {path.as_posix()}"])
        return
    try:
        spec = importlib.util.spec_from_file_location("_umm_feedback_state_machine", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    except Exception as exc:  # noqa: BLE001 - 夹具加载失败要如实报出，不静默吞掉
        report.add("状态机复用 0/4", False, [f"导入执行失败: {exc}"])
        return
    checks: list[tuple[str, bool]] = []
    for source, target in LEGAL_TRANSITIONS:
        checks.append((f"{source} -> {target} 应放行", bool(module.can_transition(source, target))))
    for source, target in ILLEGAL_TRANSITIONS:
        checks.append((f"{source} -> {target} 应拒绝", not module.can_transition(source, target)))
    ok = sum(1 for _, value in checks if value)
    report.add(
        f"状态机复用 {ok}/{len(checks)}", ok == len(checks),
        [label for label, value in checks if not value],
    )


def check_compensation(module_text: str, test_text: str, report: Report) -> None:
    checks = [
        ("模块含超时判定与补偿动作",
         "FEEDBACK_TIMEOUT_SECONDS" in module_text and "compensate_timeout" in module_text),
        ("单测覆盖超时与回执缺失",
         "timeout" in test_text and ("receipt" in test_text or "回执缺失" in test_text)),
    ]
    ok = sum(1 for _, value in checks if value)
    report.add(
        f"回执超时补偿 {ok}/2", ok == 2,
        [label for label, value in checks if not value],
    )


def contract_statuses(root: Path) -> set[str]:
    path = root / "contracts/message.schema.json"
    text = read_text(path)
    if not text:
        return set()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return set()
    properties = data.get("properties", {})
    enum = properties.get("status", {}).get("enum")
    if not isinstance(enum, list):
        return set()
    return {str(value) for value in enum}


def check_aggregation(module_text: str, root: Path, report: Report) -> None:
    enum = contract_statuses(root)
    checks = [
        ("模块提供 aggregate_todos", "aggregate_todos" in module_text),
        ("聚合维度含 status 与 message_type",
         "status" in module_text and "message_type" in module_text),
        ("关键状态引用不越出契约枚举",
         bool(enum) and all(status in enum for status in KEY_STATUSES)
         and all(status in module_text for status in KEY_STATUSES)),
    ]
    ok = sum(1 for _, value in checks if value)
    report.add(
        f"待办聚合 {ok}/3", ok == 3,
        [label for label, value in checks if not value],
    )


def check_failure_visibility(root: Path, module_text: str, report: Report) -> None:
    labels = read_text(root / "web/src/store/state.js")
    failures = read_text(root / "web/src/components/FailureCenter.vue")
    checks = [
        ("前端含 send_failed / dead / parse_failed 标签",
         all(token in labels for token in ("send_failed", "dead", "parse_failed"))),
        ("异常中心提供重试入口", "retry" in failures),
        ("模块可列出失败项", "list_failures" in module_text or "failures" in module_text),
    ]
    ok = sum(1 for _, value in checks if value)
    report.add(
        f"失败可见 {ok}/3", ok == 3,
        [label for label, value in checks if not value],
    )


def check_entry_wiring(root: Path, module_text: str, report: Report) -> None:
    timeline = read_text(root / "web/src/components/StatusTimeline.vue")
    todos = read_text(root / "web/src/components/TodoCenter.vue")
    events = read_text(root / "docs/design/websocket-events.md")
    checks = [
        ("状态时间线读取 status_history", "status_history" in timeline),
        ("待办中心按 status 展示", "status" in todos),
        ("模块产生 status_changed 且契约含 cursor 补拉",
         "status_changed" in module_text and "cursor" in events),
    ]
    ok = sum(1 for _, value in checks if value)
    report.add(
        f"入口侧接线 {ok}/3", ok == 3,
        [label for label, value in checks if not value],
    )


def check_tests(text: str, report: Report) -> None:
    details: list[str] = []
    if not text:
        details.append(f"缺失 {FEEDBACK_SPEC['tests']}")
    details += [f"缺少关键字: {token}" for token in TEST_TOKENS if token not in text]
    details += [f"存在跳过标记: {token}" for token in SKIP_TOKENS if token in text]
    if text:
        try:
            ast.parse(text, filename=FEEDBACK_SPEC["tests"])
        except SyntaxError as exc:
            details.append(f"语法错误: {exc}")
    ok = not details
    report.add("离线单测 1/1" if ok else "离线单测 0/1", ok, details)


def check_demo(root: Path, report: Report) -> None:
    text = read_text(root / FEEDBACK_SPEC["demo"])
    missing = [field for field in DEMO_FIELDS if field not in text]
    vague = [word for word in DEMO_VAGUE if word in text]
    fields_ok = bool(text) and not missing and not vague
    boundary_ok = "现场验收" in text and ("不冒充" in text or "不等于" in text)
    checks = [
        ("演示报告 6/6 字段且无模糊措辞", fields_ok),
        ("离线演示不冒充平台侧现场验收", boundary_ok),
    ]
    ok = sum(1 for _, value in checks if value)
    details = [f"缺少字段: {field}" for field in missing]
    details += [f"模糊措辞: {word}" for word in vague]
    details += [label for label, value in checks if not value]
    report.add(f"M3 演示与边界 {ok}/2", ok == 2, details)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="IM-06 状态回流与待办聚合验证器")
    parser.add_argument("--root", help="待检查的仓库根目录（默认本脚本所在仓库）")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parents[2]

    report = Report()
    module_text = read_text(root / FEEDBACK_SPEC["module"])
    test_text = read_text(root / FEEDBACK_SPEC["tests"])

    check_module(module_text, report)
    check_state_machine(root, report)
    check_compensation(module_text, test_text, report)
    check_aggregation(module_text, root, report)
    check_failure_visibility(root, module_text, report)
    check_entry_wiring(root, module_text, report)
    check_tests(test_text, report)
    check_demo(root, report)
    return report.finish()


if __name__ == "__main__":
    raise SystemExit(main())
