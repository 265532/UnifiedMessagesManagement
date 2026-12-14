#!/usr/bin/env python3
"""CL-01 闭环打磨与数据反馈面板独立验证器（Harness 治理层，非产品代码）。

由 Arch/Super 依据 CL-01 DoD（处理统计与分类建议可追踪 / 演示路径流畅 /
反馈或状态流转有数据证据）、方案 v2（docs/design/cl-01-demo-enhancement-plan.md）、
ADR-0003 与 QA-03 遗留缺口定义量化阈值；本文件位于受保护路径，Dev 无权修改。
CL-01 的 verification.files 把本文件列为证据，任务通过后改动任一证据文件都会
触发 harness.py ci 的「需重新 verify」。

用法：
  python .harness/scripts/check_cl01.py --min-steps 7 --min-test-count 8
  python .harness/scripts/check_cl01.py --root <临时夹具目录>

量化阈值（8 项，任一不满足即退出码 1）：
  1. 交付物         7/7：demo.py / demo_serve.py / stats.py / DemoControls.vue /
                          StatsPanel.vue / 演示路径脚本 / 演示报告 存在且非空
  2. 演示隔离       4/4：独立演示库、MockTransport（不向真实平台发送）、
                          不启动平台长连接声明、reset 只清演示库
  3. 真实管线复用   3/3：inject 走 ingress.handle、duplicate 重投 platform_event_id、
                          演示装配复用 RuntimeRepo/Ingress/OutboxSender
  4. 回执接线       4/4：confirm 端点调 confirm_ack、前端确认按钮、
                          状态机合法/非法转移实际执行、载荷对齐标注（RA 裁决留痕）
  5. 统计与分类     3/3：聚合维度 + suggestions、契约含 /api/v1/stats、
                          证据 suggestions 逐条带 message_id 可追踪
  6. 演示路径证据   5/5：≥MIN_STEPS 步覆盖七主态、duplicate 故障分支、
                          cursor 单调不减、meta 可重跑、真实库未触碰断言
  7. 离线测试与脚本 3/3：≥MIN_TEST_COUNT 项单测无 skip、脚本 --check 实跑退出 0、
                          新模块顶层无 FastAPI/uvicorn 导入（CI 无依赖解释器可跑）
  8. 契约/ADR/报告  4/4：confirm+stats 入契约且 11 条既有路由保留、
                          ADR-0003 Owner 批准、报告 6 字段 + SHA-256 绑定 + 边界、
                          CL-01 新文件凭据扫描 0 处

边界说明：
- 本验证器判定的是演示层与产品端点的接线、隔离、离线可重跑证据；**演示路径通过
  不等于真实平台现场验收**，MockTransport 与合成事件一律不冒充平台侧真实交互。
- ADR-0003 的 approved_by/approved_at 由 Owner 本人签署，AI 不得代填；验证器只
  核对签署字段存在且格式正确，不代替人工批准。
- 不降低 DoD、不改写任务描述；只用 Python 标准库，跨平台、可重跑；--root 仅用于
  自测夹具。脚本实跑不重写证据文件（证据只由 --record 显式生成，避免哈希漂移）。
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

MIN_STEPS = 7
MIN_TEST_COUNT = 8

CL01_SPEC = {
    "demo": "src/runtime/demo.py",
    "demo_serve": "src/runtime/demo_serve.py",
    "stats": "src/runtime/stats.py",
    "app": "src/runtime/app.py",
    "controls": "web/src/components/DemoControls.vue",
    "stats_panel": "web/src/components/StatsPanel.vue",
    "reply": "web/src/components/ConversationReply.vue",
    "events_doc": "docs/design/websocket-events.md",
    "adr": "docs/design/adr/0003-cl01-incremental-endpoints.md",
    "contract": "contracts/openapi.json",
    "script": "scripts/cl01_demo_path.py",
    "tests": "tests/test_cl01_demo.py",
    "evidence": ".harness/evidence/CL-01/demo-path.json",
    "report": "docs/testing/cl01-demo-report.md",
}

LOOP_STATUSES = ("received", "stored", "displayed", "processed", "replying", "replied", "confirmed")
BASELINE_ROUTES = (
    "/api/v1/auth/login", "/api/v1/auth/logout", "/api/v1/auth/me",
    "/api/v1/messages", "/api/v1/messages/{messageId}",
    "/api/v1/messages/{messageId}/process", "/api/v1/messages/{messageId}/reply",
    "/api/v1/messages/{messageId}/retry", "/api/v1/todos",
    "/webhooks/{platform}", "/api/v1/health",
)
NEW_ROUTES = ("/api/v1/messages/{messageId}/confirm", "/api/v1/stats")
TEST_TOKENS = ("unittest", "demo", "confirm", "stats", "duplicate")
SKIP_TOKENS = ("@unittest.skip", "skipTest", "pass  #")
REPORT_FIELDS = ("命令", "退出码", "用例数", "环境", "证据路径", "阈值")
SECRET_PATTERNS = (
    r"(?i)(app_?secret|appsecret|api_?token|access_?token|client_secret)\s*[:=]\s*[\"'][A-Za-z0-9_\-]{16,}[\"']",
    r"https://oapi\.dingtalk\.com/robot/send\?access_token=[A-Za-z0-9]",
    r"https://open\.feishu\.cn/open-apis/bot/v2/hook/[0-9a-zA-Z\-]{8,}",
)
SCAN_FILES = ("demo", "demo_serve", "stats", "script", "tests", "evidence", "report", "adr", "controls", "stats_panel")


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
        print(f"cl01 check: {'PASS' if passed == total else 'FAIL'} ({passed}/{total} 项通过)")
        return 0 if passed == total else 1


def read_text(path: Path) -> str:
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8", errors="ignore")


def load_json(path: Path):
    text = read_text(path)
    if not text:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None


def check_deliverables(root: Path, report: Report) -> None:
    keys = ("demo", "demo_serve", "stats", "controls", "stats_panel", "script", "report")
    missing = [CL01_SPEC[k] for k in keys if not read_text(root / CL01_SPEC[k])]
    ok = not missing
    report.add(f"交付物 {len(keys) - len(missing)}/{len(keys)}", ok,
               [f"缺失或为空: {p}" for p in missing])


def check_isolation(root: Path, report: Report) -> None:
    entry = read_text(root / CL01_SPEC["demo_serve"])
    demo = read_text(root / CL01_SPEC["demo"])
    checks = [
        ("独立演示库（demo.sqlite3）", "demo.sqlite3" in entry),
        ("MockTransport：演示回复不向真实平台发送", "MockTransport" in entry),
        ("不启动平台长连接声明", "不启动平台长连接" in entry),
        ("reset 只清演示库（demo_db 标记）", "reset" in demo and "demo_db" in demo),
    ]
    ok = sum(1 for _, v in checks if v)
    report.add(f"演示隔离 {ok}/4", ok == 4, [label for label, v in checks if not v])


def check_pipeline_reuse(root: Path, report: Report) -> None:
    demo = read_text(root / CL01_SPEC["demo"])
    entry = read_text(root / CL01_SPEC["demo_serve"])
    checks = [
        ("inject 走真实 ingress.handle", "ingress.handle" in demo),
        ("duplicate 重投同一 platform_event_id", "platform_event_id" in demo),
        ("装配复用 RuntimeRepo/Ingress/OutboxSender",
         all(name in entry for name in ("RuntimeRepo", "Ingress", "OutboxSender"))),
    ]
    ok = sum(1 for _, v in checks if v)
    report.add(f"真实管线复用 {ok}/3", ok == 3, [label for label, v in checks if not v])


def check_confirm_wiring(root: Path, report: Report) -> None:
    app = read_text(root / CL01_SPEC["app"])
    reply = read_text(root / CL01_SPEC["reply"])
    events = read_text(root / CL01_SPEC["events_doc"])
    sm_ok, sm_detail = False, "状态机缺失或导入失败"
    path = root / "src/core/state_machine.py"
    if path.is_file():
        try:
            spec = importlib.util.spec_from_file_location("_umm_cl01_state_machine", path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            sm_ok = bool(module.can_transition("replied", "confirmed")) and not module.can_transition("received", "confirmed")
            sm_detail = "replied->confirmed 应放行且 received->confirmed 应拒绝"
        except Exception as exc:  # noqa: BLE001 - 夹具加载失败要如实报出
            sm_detail = f"导入执行失败: {exc}"
    checks = [
        ("confirm 端点调用 confirm_ack", "confirm_ack" in app and "/confirm" in app),
        ("前端确认回执按钮接线", "confirm" in reply),
        ("状态机转移实际执行", sm_ok),
        ("载荷对齐标注（变更记录 + 以运行时实现为准）", "变更记录" in events and "以运行时实现为准" in events),
    ]
    ok = sum(1 for _, v in checks if v)
    details = [label for label, v in checks if not v]
    if not sm_ok:
        details.append(sm_detail)
    report.add(f"回执接线 {ok}/4", ok == 4, details)


def check_stats(root: Path, report: Report) -> None:
    stats = read_text(root / CL01_SPEC["stats"])
    contract = load_json(root / CL01_SPEC["contract"]) or {}
    evidence = load_json(root / CL01_SPEC["evidence"]) or {}
    snapshot = evidence.get("stats") or {}
    suggestions = snapshot.get("suggestions") or []
    traceable = bool(suggestions) and all(
        isinstance(s, dict) and s.get("message_id") is not None for s in suggestions
    )
    checks = [
        ("聚合维度 platform/status + suggestions",
         all(token in stats for token in ("platform", "status", "suggestions"))),
        ("契约含 /api/v1/stats", "/api/v1/stats" in (contract.get("paths") or {})),
        ("证据 stats 含 by_platform/by_status 且 suggestions 逐条带 message_id",
         bool(snapshot.get("by_platform")) and bool(snapshot.get("by_status")) and traceable),
    ]
    ok = sum(1 for _, v in checks if v)
    report.add(f"统计与分类 {ok}/3", ok == 3, [label for label, v in checks if not v])


def check_path_evidence(root: Path, min_steps: int, report: Report) -> None:
    evidence = load_json(root / CL01_SPEC["evidence"])
    if not isinstance(evidence, dict):
        report.add("演示路径证据 0/5", False, [f"缺失或非法 JSON: {CL01_SPEC['evidence']}"])
        return
    steps = evidence.get("steps") or []
    statuses = {s.get("status") for s in steps if isinstance(s, dict)}
    events = evidence.get("events") or []
    cursors = [e.get("cursor") for e in events if isinstance(e, dict)]
    cursor_ok = bool(cursors) and all(isinstance(c, int) for c in cursors) and all(
        a <= b for a, b in zip(cursors, cursors[1:])
    )
    meta = evidence.get("meta") or {}
    faults = evidence.get("faults") or []
    checks = [
        (f"步骤 ≥{min_steps} 且覆盖七主态",
         len(steps) >= min_steps and all(s in statuses for s in LOOP_STATUSES)),
        ("duplicate 故障分支在案", any(isinstance(f, dict) and f.get("kind") == "duplicate" for f in faults)),
        ("事件 cursor 单调不减且含 status_changed",
         cursor_ok and any(e.get("type") == "message.status_changed" for e in events)),
        ("meta 登记重跑命令 / git_head / 环境",
         "cl01_demo_path" in str(meta.get("command", "")) and bool(meta.get("git_head")) and bool(meta.get("env"))),
        ("真实库未触碰断言", (evidence.get("demo_isolation") or {}).get("real_db_untouched") is True),
    ]
    ok = sum(1 for _, v in checks if v)
    report.add(f"演示路径证据 {ok}/5", ok == 5, [label for label, v in checks if not v])


def _top_level_imports(text: str) -> set[str]:
    names: set[str] = set()
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return {"<syntax-error>"}
    for node in tree.body:
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module.split(".")[0])
    return names


def check_tests_and_script(root: Path, min_test_count: int, report: Report) -> None:
    test_text = read_text(root / CL01_SPEC["tests"])
    details: list[str] = []
    test_count = 0
    if not test_text:
        details.append(f"缺失 {CL01_SPEC['tests']}")
    else:
        details += [f"缺少关键字: {t}" for t in TEST_TOKENS if t not in test_text]
        details += [f"存在跳过标记: {t}" for t in SKIP_TOKENS if t in test_text]
        try:
            tree = ast.parse(test_text)
            test_count = sum(
                1 for node in ast.walk(tree)
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test")
            )
            if test_count < min_test_count:
                details.append(f"用例数 {test_count} < {min_test_count}")
        except SyntaxError as exc:
            details.append(f"语法错误: {exc}")
    tests_ok = not details

    script = root / CL01_SPEC["script"]
    script_text = read_text(script)
    script_details: list[str] = []
    if not script_text:
        script_details.append(f"缺失 {CL01_SPEC['script']}")
    else:
        script_details += [f"脚本缺少标记: {t}" for t in ("--record", "Ingress", "confirm") if t not in script_text]
        try:
            ast.parse(script_text)
        except SyntaxError as exc:
            script_details.append(f"脚本语法错误: {exc}")
    script_ok = not script_details
    if script_ok:
        try:
            proc = subprocess.run(
                [sys.executable, str(script), "--check"], cwd=str(root),
                capture_output=True, text=True, timeout=180,
            )
            if proc.returncode != 0:
                script_ok = False
                script_details.append(f"--check 实跑退出码 {proc.returncode}: {(proc.stderr or proc.stdout)[-300:]}")
        except Exception as exc:  # noqa: BLE001 - 实跑失败如实报出
            script_ok = False
            script_details.append(f"--check 实跑失败: {exc}")

    lazy_ok = True
    lazy_details: list[str] = []
    for key in ("demo", "demo_serve", "stats"):
        text = read_text(root / CL01_SPEC[key])
        if not text:
            continue
        bad = _top_level_imports(text) & {"fastapi", "uvicorn", "starlette"}
        if bad:
            lazy_ok = False
            lazy_details.append(f"{CL01_SPEC[key]} 顶层导入 {sorted(bad)}（CI 无依赖解释器将失败）")
    checks = [
        (f"离线单测 ≥{min_test_count} 项、无 skip、可解析", tests_ok),
        ("演示路径脚本 --check 实跑退出 0", script_ok),
        ("新模块顶层无 FastAPI/uvicorn 导入", lazy_ok),
    ]
    ok = sum(1 for _, v in checks if v)
    report.add(f"离线测试与脚本 {ok}/3", ok == 3, details + script_details + lazy_details)


def check_contract_adr_report(root: Path, report: Report) -> None:
    contract = load_json(root / CL01_SPEC["contract"]) or {}
    paths = contract.get("paths") or {}
    routes_ok = all(r in paths for r in NEW_ROUTES) and all(r in paths for r in BASELINE_ROUTES)
    route_details = [f"契约缺少路由: {r}" for r in NEW_ROUTES + BASELINE_ROUTES if r not in paths]

    adr = read_text(root / CL01_SPEC["adr"])
    adr_ok = bool(
        adr
        and re.search(r"status:\s*approved", adr)
        and re.search(r"approved_by:\s*廖俊健", adr)
        and re.search(r"approved_at:\s*\S+", adr)
    )

    report_text = read_text(root / CL01_SPEC["report"])
    evidence_path = root / CL01_SPEC["evidence"]
    sha_ok = False
    if evidence_path.is_file() and report_text:
        digest = hashlib.sha256(evidence_path.read_bytes()).hexdigest()
        sha_ok = digest in report_text
    fields_ok = bool(report_text) and all(f in report_text for f in REPORT_FIELDS)
    boundary_ok = "现场验收" in report_text and ("不冒充" in report_text or "不等于" in report_text)

    hits: list[str] = []
    for key in SCAN_FILES:
        text = read_text(root / CL01_SPEC[key])
        for pattern in SECRET_PATTERNS:
            if re.search(pattern, text):
                hits.append(f"{CL01_SPEC[key]} 命中凭据模式")
                break
    checks = [
        ("契约增量 confirm+stats 且 11 条既有路由保留", routes_ok),
        ("ADR-0003 Owner 批准（status/approved_by/approved_at）", adr_ok),
        ("报告 6 字段 + 证据 SHA-256 绑定 + 边界声明", fields_ok and sha_ok and boundary_ok),
        ("CL-01 新文件凭据扫描 0 处", not hits),
    ]
    ok = sum(1 for _, v in checks if v)
    details = route_details[:]
    if not adr_ok:
        details.append("ADR-0003 缺失或 Owner 批准字段未签署（AI 不得代填）")
    if not fields_ok:
        details.append(f"报告缺少字段: {[f for f in REPORT_FIELDS if f not in report_text]}")
    if not sha_ok:
        details.append("报告未登记与证据文件一致的 SHA-256")
    if not boundary_ok:
        details.append("报告缺少「演示不冒充真实平台现场验收」边界声明")
    details += hits
    report.add(f"契约/ADR/报告 {ok}/4", ok == 4, details)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CL-01 闭环打磨与数据反馈面板验证器")
    parser.add_argument("--root", help="待检查的仓库根目录（默认本脚本所在仓库）")
    parser.add_argument("--min-steps", type=int, default=MIN_STEPS)
    parser.add_argument("--min-test-count", type=int, default=MIN_TEST_COUNT)
    args = parser.parse_args(argv)
    root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parents[2]

    report = Report()
    check_deliverables(root, report)
    check_isolation(root, report)
    check_pipeline_reuse(root, report)
    check_confirm_wiring(root, report)
    check_stats(root, report)
    check_path_evidence(root, args.min_steps, report)
    check_tests_and_script(root, args.min_test_count, report)
    check_contract_adr_report(root, report)
    return report.finish()


if __name__ == "__main__":
    raise SystemExit(main())