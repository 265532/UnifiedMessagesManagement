#!/usr/bin/env python3
"""QA-02 异常与边界测试独立验证器（Harness 治理层，非产品代码）。

由 Arch/Super 依据 QA-02 DoD、QA-Agent 角色规则及 docs/需求分析文档.md 的
NFR-01/02/03/06/13 定义；本文件位于受保护路径，QA-Agent 无权修改。

量化阈值（8 项，全部硬性；任一不满足即退出码 1）：
  1. QA 测试与报告文件  3/3 存在、非空、ast 可解析
  2. 429 故障注入       6/6：双平台、500ms 初始退避、2 倍指数、最多 5 次、send_failed
  3. Token 过期         7/7：<300s 主动刷新、401/403 即时刷新、在途排队与新 Token 重发
  4. 重复 Webhook       5/5：同一事件重放 5 次、消息与回复唯一、双平台入站/出站路径
  5. 网络超时           5/5：TimeoutError、双平台、有限重试、失败可见、不伪造成功
  6. 认证与未授权访问   8/8：登录正反向、受保护路由、空闲 30min、登出、WS 4401、验签拒绝
  7. QA-02 套件执行     >=16 项且全绿，无 skip/TODO；只运行本任务指定的两个测试文件
  8. 异常用例报告       命令/退出码/用例数/环境/证据路径/阈值完整，明确 Mock 边界

边界说明：
- 故障必须由注入的 transport、时钟或 HTTP 测试客户端确定性触发，不连接真实平台，
  不依赖偶然现场；Mock/离线测试通过不等于真实平台异常处理已现场验收。
- 静态标记只用于确认场景没有漏项；第 7 项实际执行 QA-02 套件，产品单测另由
  verification.commands 全量运行。测试失败必须交对应 Dev 修复，QA 不得改产品代码假绿。
- 只用 Python 标准库，跨平台、可重跑；--root 仅用于自测夹具。
"""

from __future__ import annotations

import argparse
import ast
import importlib.util
import io
import re
import sys
import unittest
from pathlib import Path

MIN_TEST_COUNT = 16
MAX_ATTEMPTS = 5
INITIAL_BACKOFF_MS = 500
TOKEN_REFRESH_SECONDS = 300
WEBHOOK_REPLAYS = 5
SESSION_IDLE_MINUTES = 30

QA_TEST_FILES = (
    "tests/test_qa_platform_faults.py",
    "tests/test_qa_auth_boundaries.py",
)
REPORT_FILE = "docs/testing/exception-boundary-report.md"
SKIP_TOKENS = ("@unittest.skip", "skipTest", "TODO", "pass  #")
PROTECTED_ROUTES = (
    "/api/v1/messages",
    "/api/v1/messages/{message_id}/process",
    "/api/v1/messages/{message_id}/reply",
    "/api/v1/messages/{message_id}/retry",
    "/api/v1/todos",
)
REPORT_FIELDS = ("命令", "退出码", "用例数", "环境", "证据路径", "阈值")
NFR_IDS = ("NFR-01", "NFR-02", "NFR-03", "NFR-06", "NFR-13")
VAGUE_WORDS = ("基本通过", "大致达标", "基本覆盖", "测试良好")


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
        print(f"QA-02 boundary check: {'PASS' if passed == total else 'FAIL'} ({passed}/{total} 项通过)")
        return 0 if passed == total else 1


def read_text(path: Path) -> str:
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8", errors="ignore")


def compact(text: str) -> str:
    return re.sub(r"\s+", "", text)


def has_number(text: str, number: int) -> bool:
    return re.search(rf"(?<![\d.]){number}(?![\d.])", text) is not None


def check_files(root: Path, report: Report) -> tuple[str, str]:
    details: list[str] = []
    parts: dict[str, str] = {}
    present = 0
    for relative in QA_TEST_FILES + (REPORT_FILE,):
        path = root / relative
        text = read_text(path)
        if not text:
            details.append(f"缺失或为空: {relative}")
            continue
        present += 1
        if relative != REPORT_FILE:
            parts[relative] = text
            try:
                ast.parse(text, filename=relative)
            except SyntaxError as exc:
                details.append(f"{relative}: 语法错误 {exc}")
    report.add(f"QA 测试与报告文件 {present}/3", present == 3 and not details, details)
    return parts.get(QA_TEST_FILES[0], ""), parts.get(QA_TEST_FILES[1], "")


def check_rate_limit(text: str, args: argparse.Namespace, report: Report) -> None:
    flat = compact(text)
    checks = [
        ("注入平台 429 响应", "429" in text),
        ("覆盖钉钉与飞书 Adapter", "DingTalkAdapter" in text and "FeishuAdapter" in text),
        (f"初始退避 {args.initial_backoff_ms}ms", has_number(text, args.initial_backoff_ms)),
        ("核对 2 倍指数退避序列", "backoff" in text and has_number(text, 2)),
        (f"最多 {args.max_attempts} 次后停止", f"max_attempts={args.max_attempts}" in flat),
        ("持续 429 进入 send_failed", "send_failed" in text and "assertEqual" in text),
    ]
    report.checks("429 故障注入", checks)


def check_token_expiry(text: str, args: argparse.Namespace, report: Report) -> None:
    checks = [
        ("直接覆盖 TokenCache", "TokenCache" in text),
        (f"剩余有效期 <{args.token_refresh_seconds}s 主动刷新", has_number(text, args.token_refresh_seconds)),
        ("覆盖 401 失效", "401" in text),
        ("覆盖 403 失效", "403" in text),
        ("核对刷新调用与新 Token", "refresh" in text and "new_token" in text),
        ("失效后在途请求排队", "queue" in text or "排队" in text),
        ("使用新 Token 重发并断言成功", ("resend" in text or "重发" in text) and "assertTrue" in text),
    ]
    report.checks("Token 过期", checks)


def check_duplicate_webhook(text: str, args: argparse.Namespace, report: Report) -> None:
    flat = compact(text)
    replay_markers = (f"range({args.webhook_replays})", f"range(1,{args.webhook_replays + 1})")
    checks = [
        ("显式断言 duplicate", "duplicate" in text and "assertEqual" in text),
        (f"同一事件重放 {args.webhook_replays} 次", any(marker in flat for marker in replay_markers)),
        ("核对消息记录唯一", "count_messages" in text or "len(repo.list_messages" in flat),
        ("重复 client_request_id 不产生重复回复", "client_request_id" in text and "OutboxSender" in text),
        ("双平台 Webhook 入站路径", "Ingress" in text and "dingtalk_event" in text and "feishu_event" in text),
    ]
    report.checks("重复 Webhook", checks)


def check_timeout(text: str, args: argparse.Namespace, report: Report) -> None:
    checks = [
        ("注入 TimeoutError", "TimeoutError" in text),
        ("双平台超时场景", "dingtalk" in text and "feishu" in text),
        (f"核对有限重试次数 <= {args.max_attempts}", "attempts" in text and has_number(text, args.max_attempts)),
        ("失败进入 send_failed 或 dead", "send_failed" in text and "dead" in text),
        ("断言失败且不伪造成功", "assertFalse" in text and "assertEqual" in text),
    ]
    report.checks("网络超时", checks)


def check_auth(text: str, args: argparse.Namespace, report: Report) -> None:
    flat = compact(text)
    routes_ok = all(route in text for route in PROTECTED_ROUTES)
    idle_ok = has_number(text, args.session_idle_minutes) and (
        has_number(text, args.session_idle_minutes * 60) or "timedelta" in text
    )
    checks = [
        ("通过 create_app/SessionStore 测真实认证装配", "create_app" in text and "SessionStore" in text),
        ("登录成功与错误口令反向用例", "login" in text and "wrong" in text),
        ("无会话返回 401", "401" in text and "unauthorized" in text),
        ("消息/处理/回复/重试/待办路由 5/5 均覆盖", routes_ok),
        (f"空闲 {args.session_idle_minutes} 分钟失效", idle_ok and "expire" in flat),
        ("登出后会话不可复用", "logout" in text and "SESSION_COOKIE" in text),
        ("未认证 WebSocket 以 4401 拒绝", "4401" in text),
        ("Webhook 验签失败返回 401", "signature_invalid" in text),
    ]
    report.checks("认证与未授权访问", checks)


def run_qa_tests(root: Path, minimum: int, report: Report) -> None:
    details: list[str] = []
    suite = unittest.TestSuite()
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    for relative in QA_TEST_FILES:
        path = root / relative
        text = read_text(path)
        if not text:
            details.append(f"无法加载: {relative}")
            continue
        for token in SKIP_TOKENS:
            if token in text:
                details.append(f"{relative}: 存在跳过/未完成标记 {token}")
        try:
            spec = importlib.util.spec_from_file_location(f"_qa02_{path.stem}", path)
            if spec is None or spec.loader is None:
                raise ImportError("无法创建模块加载器")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            suite.addTests(unittest.defaultTestLoader.loadTestsFromModule(module))
        except Exception as exc:  # noqa: BLE001 - 导入失败必须作为验证失败显示
            details.append(f"{relative}: 导入失败 {type(exc).__name__}: {exc}")
    result = unittest.TextTestRunner(stream=io.StringIO()).run(suite)
    details.extend(f"失败: {test}" for test, _ in result.failures)
    details.extend(f"错误: {test}" for test, _ in result.errors)
    details.extend(f"跳过: {test}" for test, _ in result.skipped)
    if result.testsRun < minimum:
        details.append(f"用例数 {result.testsRun} < {minimum}")
    ok = not details and result.wasSuccessful() and not result.skipped and result.testsRun >= minimum
    report.add(
        f"QA-02 套件执行 {result.testsRun}/{minimum} 项，全绿={result.wasSuccessful()}",
        ok,
        details,
    )


def check_report(root: Path, args: argparse.Namespace, report: Report) -> None:
    text = read_text(root / REPORT_FILE)
    details = [f"缺少字段: {field}" for field in REPORT_FIELDS if field not in text]
    details += [f"缺少需求追溯: {nfr}" for nfr in NFR_IDS if nfr not in text]
    details += [f"模糊措辞: {word}" for word in VAGUE_WORDS if word in text]
    thresholds = (
        args.max_attempts,
        args.initial_backoff_ms,
        args.token_refresh_seconds,
        args.webhook_replays,
        args.session_idle_minutes,
        args.min_test_count,
    )
    details += [f"报告未写阈值: {value}" for value in thresholds if not has_number(text, value)]
    if not all(token in text for token in ("Mock", "真实平台", "不等于")):
        details.append("必须明确：Mock/离线故障注入不等于真实平台异常处理现场验收")
    report.add("异常用例报告 1/1" if not details else "异常用例报告 0/1", not details, details)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="QA-02 异常与边界测试验证器")
    parser.add_argument("--root", help="待检查的仓库根目录（默认本脚本所在仓库）")
    parser.add_argument("--min-test-count", type=int, default=MIN_TEST_COUNT)
    parser.add_argument("--max-attempts", type=int, default=MAX_ATTEMPTS)
    parser.add_argument("--initial-backoff-ms", type=int, default=INITIAL_BACKOFF_MS)
    parser.add_argument("--token-refresh-seconds", type=int, default=TOKEN_REFRESH_SECONDS)
    parser.add_argument("--webhook-replays", type=int, default=WEBHOOK_REPLAYS)
    parser.add_argument("--session-idle-minutes", type=int, default=SESSION_IDLE_MINUTES)
    args = parser.parse_args(argv)
    if min(
        args.min_test_count, args.max_attempts, args.initial_backoff_ms,
        args.token_refresh_seconds, args.webhook_replays, args.session_idle_minutes,
    ) <= 0:
        parser.error("所有数量与时间阈值必须为正整数")
    root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parents[2]

    report = Report()
    fault_text, auth_text = check_files(root, report)
    check_rate_limit(fault_text, args, report)
    check_token_expiry(fault_text, args, report)
    check_duplicate_webhook(fault_text, args, report)
    check_timeout(fault_text, args, report)
    check_auth(auth_text, args, report)
    run_qa_tests(root, args.min_test_count, report)
    check_report(root, args, report)
    return report.finish()


if __name__ == "__main__":
    raise SystemExit(main())
