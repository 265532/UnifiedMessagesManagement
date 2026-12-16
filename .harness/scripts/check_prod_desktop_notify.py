"""PROD-03 受保护验证器：桌面通知（8 项量化阈值）。

阈值：
1. 交付物 2/2：设计文档 md >= 1500 字符且标注 PROD-03；证据 JSON 可解析且含 task/sha256/reminders
2. 三类可配置提醒 3/3：new_message / send_failed / receipt_pending 各自在纯逻辑模块、
   设计文档与证据 JSON 中登记，证据项含 enabled 布尔与 ws_event（WS 事件类型）
3. WS 事件接线 2/2：App.vue 引用 notifyFromEvent 并接入 stream 事件；
   web/src/api/stream.js 的 EVENT_TYPES 含契约 5 种事件类型
4. 标题角标未读计数 2/2：纯逻辑模块含 updateBadge 与 document.title 逻辑；
   证据 JSON 的 badge 场景 >= 2 且含 unread=0 清零场景
5. 权限拒绝优雅降级 3/3：模块覆盖 default/denied/granted 三态与 requestPermission；
   证据 JSON denied 分支为 degraded=true 且 notify_called=false；设计文档声明降级
6. 离线单测 4/4：node --test 命令退出码 0 登记；测试文件 >= 8 个 test() 用例；
   覆盖触发/降级/角标/可配置四类；无真实平台发送与网络调用
7. 证据绑定 3/3：design/module/test 的 SHA-256 与 LF 规范化字节一致；
   method/commands 齐全；报告登记证据 JSON SHA-256
8. 报告与红线 4/4：六字段齐全 + 硬编码凭据 0 处 + 「离线单测≠真机浏览器实测」口径声明
   + 不引用真实凭据文件、不声明真实发送

Dev 无权修改本验证器；passes 只由 harness.py verify 写入。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

MIN_DESIGN_CHARS = 1500
MIN_TEST_CASES = 8

PROD03_SPEC = {
    "task": "PROD-03",
    "design": "docs/design/desktop-notification-design.md",
    "module": "web/src/notify/desktop.js",
    "wiring": "web/src/App.vue",
    "stream": "web/src/api/stream.js",
    "test": "web/src/notify/desktop.test.js",
    "evidence": ".harness/evidence/PROD-03/desktop-notify.json",
    "report": "docs/testing/prod03-desktop-notify-report.md",
    "reminders": {
        "new_message": "新消息",
        "send_failed": "失败",
        "receipt_pending": "待回执",
    },
    "ws_events": (
        "message.created",
        "message.status_changed",
        "message.reply_accepted",
        "message.send_failed",
        "connection.ready",
    ),
    "report_fields": ("命令", "退出码", "用例数", "环境", "证据路径", "阈值"),
    "test_topics": ("notifyFromEvent", "denied", "badge", "prefs"),
    "test_command": "node --test web/src/notify/desktop.test.js",
}

HARDCODED_CREDENTIAL = re.compile(
    r"(?i)(?:app[_-]?secret|client[_-]?secret|access[_-]?token|api[_-]?key|"
    r"encrypt[_-]?key|aes[_-]?key|verification[_-]?token|password)[\"']?\s*[:=]\s*"
    r"['\"][^'\"\s]{8,}['\"]"
)
TEST_CASE = re.compile(r"\btest\s*\(")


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
        print(f"prod03 desktop notify check: {'PASS' if passed == total else 'FAIL'} ({passed}/{total} 项通过)")
        return 0 if passed == total else 1


def read_text(path: Path) -> str:
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8", errors="ignore")


def sha256(path: Path) -> str:
    """Canonicalize text to LF so Git EOL conversion cannot invalidate hashes."""
    if not path.is_file():
        return ""
    data = path.read_bytes()
    if b"\0" not in data:
        data = data.replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


def load_evidence(path: Path):
    try:
        value = json.loads(read_text(path))
    except (json.JSONDecodeError, TypeError):
        return None
    return value if isinstance(value, dict) else None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PROD-03 桌面通知验证器")
    parser.add_argument("--root", help="待检查的仓库根目录（默认本脚本所在仓库）")
    parser.add_argument("--min-design-chars", type=int, default=MIN_DESIGN_CHARS)
    parser.add_argument("--min-test-cases", type=int, default=MIN_TEST_CASES)
    args = parser.parse_args(argv)
    if min(args.min_design_chars, args.min_test_cases) <= 0:
        parser.error("阈值必须为正整数")
    root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parents[2]

    paths = {key: root / PROD03_SPEC[key] for key in
             ("design", "module", "wiring", "stream", "test", "evidence", "report")}
    text = {key: read_text(path) for key, path in paths.items()}
    evidence = load_evidence(paths["evidence"])
    report = Report()

    report.checks("交付物", [
        (f"设计文档 >= {args.min_design_chars} 字符且含 PROD-03（实测 {len(text['design'])}）",
         len(text["design"]) >= args.min_design_chars and "PROD-03" in text["design"]),
        ("证据 JSON 可解析且含 task/sha256/reminders",
         isinstance(evidence, dict) and evidence.get("task") == "PROD-03"
         and isinstance(evidence.get("sha256"), dict)
         and isinstance(evidence.get("reminders"), dict)),
    ])

    reminders = evidence.get("reminders", {}) if isinstance(evidence, dict) else {}
    kind_checks = []
    for kind, label in PROD03_SPEC["reminders"].items():
        entry = reminders.get(kind, {})
        kind_checks.append((
            f"{kind}: 代码/设计/证据三处登记且 enabled 布尔 + ws_event",
            f'"{kind}"' in text["module"] and label in text["design"]
            and isinstance(entry, dict) and isinstance(entry.get("enabled"), bool)
            and bool(entry.get("ws_event"))
            and entry.get("ws_event") in PROD03_SPEC["ws_events"],
        ))
    report.checks("三类可配置提醒", kind_checks)

    report.checks("WS 事件接线", [
        ("App.vue 引用 notifyFromEvent 并接入 stream 事件",
         "notifyFromEvent" in text["wiring"] and "createStream" in text["wiring"]),
        (f"stream.js EVENT_TYPES 含契约 {len(PROD03_SPEC['ws_events'])} 种事件",
         all(f'"{event}"' in text["stream"] for event in PROD03_SPEC["ws_events"])),
    ])

    badge = evidence.get("badge", []) if isinstance(evidence, dict) else []
    badge_ok = (isinstance(badge, list) and len(badge) >= 2
                and all(isinstance(item, dict) and isinstance(item.get("unread"), int)
                        and isinstance(item.get("title"), str) for item in badge)
                and any(item.get("unread") == 0 for item in badge))
    report.checks("标题角标未读计数", [
        ("模块含 updateBadge 与 document.title 逻辑",
         "updateBadge" in text["module"] and "document.title" in text["module"]),
        ("证据登记 >= 2 个角标场景且含 unread=0 清零", badge_ok),
    ])

    permission = evidence.get("permission", {}) if isinstance(evidence, dict) else {}
    denied = permission.get("denied", {}) if isinstance(permission, dict) else {}
    report.checks("权限拒绝优雅降级", [
        ("模块覆盖 default/denied/granted 三态与 requestPermission",
         all(token in text["module"] for token in
             ("Notification.permission", '"default"', '"denied"', '"granted"', "requestPermission"))),
        ("证据 denied 分支 degraded=true 且 notify_called=false",
         isinstance(denied, dict) and denied.get("degraded") is True
         and denied.get("notify_called") is False),
        ("设计文档声明权限拒绝降级", "权限" in text["design"] and "降级" in text["design"]),
    ])

    commands = evidence.get("commands", []) if isinstance(evidence, dict) else []
    cmd_ok = isinstance(commands, list) and any(
        isinstance(item, dict) and PROD03_SPEC["test_command"] in str(item.get("command", ""))
        and item.get("exit_code") == 0 for item in commands)
    cases = len(TEST_CASE.findall(text["test"]))
    no_network = not any(token in text["test"] for token in ("fetch(", "XMLHttpRequest", "WebSocket"))
    report.checks("离线单测", [
        (f"node --test 退出码 0 已登记（阈值 {PROD03_SPEC['test_command']}）", cmd_ok),
        (f"测试文件 >= {args.min_test_cases} 个 test() 用例（实测 {cases}）", cases >= args.min_test_cases),
        ("覆盖触发/降级/角标/可配置四类",
         all(topic in text["test"] for topic in PROD03_SPEC["test_topics"])),
        ("离线：无网络/真实平台发送调用", no_network and "node:test" in text["test"]),
    ])

    hashes = evidence.get("sha256", {}) if isinstance(evidence, dict) else {}
    bind_ok = (isinstance(hashes, dict)
               and all(paths[key].is_file() and hashes.get(key) == sha256(paths[key])
                       for key in ("design", "module", "test")))
    meta_ok = (isinstance(evidence, dict) and bool(evidence.get("method"))
               and isinstance(evidence.get("commands"), list))
    report.checks("证据绑定", [
        ("design/module/test SHA-256 与 LF 规范化字节一致", bind_ok),
        ("method/commands 齐全", meta_ok),
        ("报告登记证据 JSON SHA-256 且一致",
         paths["evidence"].is_file() and sha256(paths["evidence"]) in text["report"]),
    ])

    fields_ok = all(field in text["report"] for field in PROD03_SPEC["report_fields"])
    credential_hits = [
        f"{key}:{number}"
        for key, content in text.items()
        for number, line in enumerate(content.splitlines(), 1)
        if HARDCODED_CREDENTIAL.search(line)
    ]
    caliber_ok = "离线单测" in text["report"] and "真机" in text["report"]
    redline_ok = (all("多平台连接器-信息.txt" not in content for content in text.values())
                  and "真实发送" in text["report"])
    report.checks("报告与红线", [
        ("报告六字段齐全", fields_ok),
        (f"硬编码凭据 0 处（命中: {credential_hits or '无'}）", not credential_hits),
        ("报告含离线单测与真机口径声明", caliber_ok),
        ("不引用真实凭据文件且如实声明无真实发送", redline_ok),
    ])

    return report.finish()


if __name__ == "__main__":
    raise SystemExit(main())
