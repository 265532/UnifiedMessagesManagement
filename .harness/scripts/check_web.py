#!/usr/bin/env python3
"""IM-05 Web 统一入口与实时推送独立验证器（Harness 治理层，非产品代码）。

由 Arch/Super 依据冻结契约（contracts/openapi.json、docs/design/websocket-events.md、
docs/design/ui-prototype.md）定义量化阈值；本文件位于受保护路径，Dev-FE 无权修改。

量化阈值（8 项，全部硬性；任一不满足即退出码 1）：
  1. 前端入口文件      8/8 存在、非空、含约定标记
  2. 界面组件          6/6 存在、非空，覆盖消息流/回复/待办/状态/异常/登录
  3. API 路由          8/8 覆盖且全部落在 openapi.json 的 paths 内
  4. WebSocket 事件    5/5 与 websocket-events.md 一致
  5. 断线补拉          cursor / reconnect / 补拉 / 去重 4/4
  6. 登录与失败可见性  401 拦截 1/1、发送中/失败/重试 3/3、无乐观假报成功
  7. 平台隔离          web/src 0 处平台专有地址或凭据
  8. 测试套件          2/2 存在、含 unittest 与异常分支断言

边界说明：
- 只做静态结构 + 标准库单测判定，不依赖 node/npm/浏览器；`npm run build`、真实联调
  与登录认证的实际生效由后续 QA/DP 任务与 CI 必需检查承担，不得据 8/8 PASS 声称已联调。
- `verification.commands` 不写入 ci 本身（ci 会重跑已通过任务的 commands，自引用会递归）。
- 只用 Python 标准库，跨平台、可重跑；`--root` 仅用于自测夹具。
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

WEB_ENTRY_FILES = {
    "web/package.json": ("vue", "vite", "lint"),
    "web/index.html": ('id="app"', "main.js"),
    "web/src/main.js": ("createApp", "App.vue"),
    "web/src/App.vue": ("MessageWorkbench", "LoginView"),
    "web/src/config.js": ("API_BASE", "WS_URL"),
    "web/src/api/client.js": ("API_ROUTES", "401", "reply"),
    "web/src/api/stream.js": ("/ws/v1", "cursor", "reconnect"),
    "web/src/store/state.js": ("replying", "send_failed", "unauthorized"),
}

WEB_COMPONENTS = (
    "web/src/components/MessageWorkbench.vue",
    "web/src/components/ConversationReply.vue",
    "web/src/components/TodoCenter.vue",
    "web/src/components/StatusTimeline.vue",
    "web/src/components/FailureCenter.vue",
    "web/src/components/LoginView.vue",
)

REQUIRED_ROUTES = (
    "/api/v1/auth/login",
    "/api/v1/auth/logout",
    "/api/v1/auth/me",
    "/api/v1/messages",
    "/api/v1/messages/{messageId}/process",
    "/api/v1/messages/{messageId}/reply",
    "/api/v1/messages/{messageId}/retry",
    "/api/v1/todos",
)

WS_EVENTS = (
    "message.created",
    "message.status_changed",
    "message.reply_accepted",
    "message.send_failed",
    "connection.ready",
)

RECOVERY_TOKENS = ("cursor", "reconnect", "cursor=", "dedupe")

PLATFORM_TOKENS = (
    "open.feishu.cn",
    "oapi.dingtalk.com",
    "api.dingtalk.com",
    "dingtalk_stream",
    "app_secret",
    "appSecret",
    "access_token=",
)

OPTIMISTIC_SUCCESS = re.compile(r"(?:status|state)\s*[:=]\s*['\"]replied['\"]")

TEST_FILES = ("tests/test_web_contract.py", "tests/test_web_state.py")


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
        print(f"IM-05 web check: {'PASS' if passed == total else 'FAIL'} ({passed}/{total} 项通过)")
        return 0 if passed == total else 1


def read_text(path: Path) -> str:
    """文件尚未实现时返回空串，保证补规则阶段也能给出 0/8 FAIL 而非崩溃。"""
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8", errors="ignore")


def check_entry_files(root: Path, report: Report) -> None:
    details: list[str] = []
    present = 0
    for relative, markers in WEB_ENTRY_FILES.items():
        path = root / relative
        if not path.is_file() or path.stat().st_size == 0:
            details.append(f"缺失或为空: {relative}")
            continue
        text = read_text(path)
        missing = [marker for marker in markers if marker not in text]
        if missing:
            details.append(f"{relative} 缺少约定内容: {', '.join(missing)}")
            continue
        present += 1
    report.add(f"前端入口文件 {present}/{len(WEB_ENTRY_FILES)}", present == len(WEB_ENTRY_FILES), details)


def check_components(root: Path, report: Report) -> None:
    details: list[str] = []
    present = 0
    for relative in WEB_COMPONENTS:
        path = root / relative
        if not path.is_file() or path.stat().st_size == 0:
            details.append(f"缺失或为空: {relative}")
            continue
        present += 1
    report.add(f"界面组件 {present}/{len(WEB_COMPONENTS)}", present == len(WEB_COMPONENTS), details)


def check_api_routes(root: Path, report: Report) -> None:
    client = root / "web" / "src" / "api" / "client.js"
    contract = root / "contracts" / "openapi.json"
    if not client.is_file() or not contract.is_file():
        report.add("API 路由 0/8", False, ["client.js 或 openapi.json 不可用"])
        return
    try:
        paths = set(json.loads(read_text(contract))["paths"])
        found = set(re.findall(r"['\"](/api/v1/[^'\"]+)['\"]", read_text(client)))
        covered = [route for route in REQUIRED_ROUTES if route in found]
        unknown = sorted(found - paths)
        details = [f"缺失路由: {route}" for route in REQUIRED_ROUTES if route not in found]
        details += [f"契约外路由: {route}" for route in unknown]
        ok = len(covered) == len(REQUIRED_ROUTES) and not unknown
        report.add(f"API 路由 {len(covered)}/{len(REQUIRED_ROUTES)}", ok, details)
    except Exception as exc:
        report.add("API 路由 0/8", False, [f"执行异常: {exc}"])


def check_ws_events(root: Path, report: Report) -> None:
    stream = root / "web" / "src" / "api" / "stream.js"
    state = root / "web" / "src" / "store" / "state.js"
    texts = read_text(stream) + read_text(state)
    matched = [event for event in WS_EVENTS if event in texts]
    report.add(
        f"WebSocket 事件 {len(matched)}/{len(WS_EVENTS)}",
        len(matched) == len(WS_EVENTS),
        [f"缺失事件: {event}" for event in WS_EVENTS if event not in matched],
    )


def check_recovery(root: Path, report: Report) -> None:
    stream = root / "web" / "src" / "api" / "stream.js"
    text = read_text(stream)
    matched = [token for token in RECOVERY_TOKENS if token in text]
    report.add(
        f"断线补拉 {len(matched)}/{len(RECOVERY_TOKENS)}",
        len(matched) == len(RECOVERY_TOKENS),
        [f"缺失标记: {token}" for token in RECOVERY_TOKENS if token not in matched],
    )


def check_auth_and_failure_states(root: Path, report: Report) -> None:
    client = root / "web" / "src" / "api" / "client.js"
    state = root / "web" / "src" / "store" / "state.js"
    reply = root / "web" / "src" / "components" / "ConversationReply.vue"
    texts = {name: read_text(path) for name, path in (
        ("client", client), ("state", state), ("reply", reply),
    )}
    auth_ok = "401" in texts["client"] and "unauthorized" in texts["state"]
    state_tokens = ("replying", "send_failed", "retry")
    states_ok = all(token in texts["state"] or token in texts["reply"] for token in state_tokens)
    no_optimistic = OPTIMISTIC_SUCCESS.search(texts["reply"]) is None
    details = []
    if not auth_ok:
        details.append("缺少 401 拦截或未认证状态")
    if not states_ok:
        details.append("缺少发送中 / 失败 / 重试状态展示")
    if not no_optimistic:
        details.append("回复区存在把状态直接置为 replied 的乐观假报")
    report.add("登录与失败可见性 1/1" if auth_ok and states_ok and no_optimistic else "登录与失败可见性 0/1",
               bool(auth_ok and states_ok and no_optimistic), details)


def check_platform_isolation(root: Path, report: Report) -> None:
    source = root / "web" / "src"
    hits: list[str] = []
    if source.is_dir():
        for path in sorted(source.rglob("*")):
            if not path.is_file() or path.suffix.lower() not in {".js", ".vue", ".ts"}:
                continue
            text = read_text(path)
            for token in PLATFORM_TOKENS:
                if token in text:
                    hits.append(f"{path.relative_to(root).as_posix()}: {token}")
    report.add(
        "平台隔离 1/1" if not hits else "平台隔离 0/1",
        not hits,
        hits or ["web/src 无平台专有地址或凭据"],
    )


def check_test_suite(root: Path, report: Report) -> None:
    details: list[str] = []
    present = 0
    for relative in TEST_FILES:
        path = root / relative
        if not path.is_file() or path.stat().st_size == 0:
            details.append(f"缺失或为空: {relative}")
            continue
        text = read_text(path)
        if "unittest" not in text or "assertRaises" not in text:
            details.append(f"{relative} 缺少 unittest / assertRaises 异常分支断言")
            continue
        present += 1
    report.add(f"测试套件 {present}/{len(TEST_FILES)}", present == len(TEST_FILES), details)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="IM-05 Web 统一入口验证器")
    parser.add_argument("--root", help="待检查的仓库根目录（默认本脚本所在仓库）")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parents[2]

    report = Report()
    check_entry_files(root, report)
    check_components(root, report)
    check_api_routes(root, report)
    check_ws_events(root, report)
    check_recovery(root, report)
    check_auth_and_failure_states(root, report)
    check_platform_isolation(root, report)
    check_test_suite(root, report)
    return report.finish()


if __name__ == "__main__":
    raise SystemExit(main())
