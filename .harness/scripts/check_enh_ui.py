#!/usr/bin/env python3
"""ENH-01 受保护验证器：决赛前前端重档重构（8 项量化阈值）。

由 Arch/Super 依据用户 2026-12-17 明确授权（冻结 ENH-01 规则、重档重构）与
AGENTS.md §4 冻结；本文件位于受保护路径，Dev 无权修改。passes 只由 harness.py verify 写入。

阈值：
1. 交付物 3/3：设计文档 >= 2000 字符且标注 ENH-01；ADR-0005 status/approved_by 非空
   且列出批准范围；证据 JSON 可解析且含 task/sha256/scenarios/cascade
2. 双主题与显示偏好 4/4：styles.css 含 >= 12 个 CSS 自定义属性 + 亮色主题覆盖；
   prefs.js 含 loadPrefs/savePrefs/theme/density/motion；App.vue 含主题切换并写
   documentElement.dataset.theme；离线单测含 node:test 且覆盖三类偏好
3. 三栏值班台 4/4：App.vue 含三个栏位标记；MessageWorkbench 保留 filterMessages/
   archive/AiProviderPanel；6 个界面组件文件非空；8 个入口文件仍含 IM-05 约定标记
4. 契约与路由不回归 4/4：client.js 的 /api/v1 字面量全部落在 openapi.json paths 内；
   8 条必需路由仍在；web/src 0 处平台专有地址或凭据；package.json 未新增依赖
5. 状态机诚实语义 4/4：ConversationReply 不含乐观 replied；state.js 保留 11 态标签
   与 replying/send_failed/unauthorized；stream.js 含 5 个 WS 事件与补拉标记；
   AiProviderPanel 保留 setActiveModel/select
6. 离线单测与回归命令 4/4：证据登记 check_web / check_cl01 / unittest 两条
   共 4 条 python 回归命令退出码 0（不含本验证器自身，避免自指不可满足）；
   node --test 四条退出码 0；prefs.test.js >= 8 个 test()；覆盖主题/密度/
   动效/无回归四类；新测试无网络调用
7. 主闭环回归与级联 3/3：证据 cascade 列出 11 个任务且均 passes=true；
   regression 登记 17 路由 / 273 单测口径与主闭环命令退出码；报告如实声明
   「离线单测 + headless 结构验证 != 真机浏览器联调」与「样式稿 != 产品实现闭环」
8. 证据绑定与红线 4/4：八份交付物 SHA-256 与 LF 规范化字节一致 + method/commands
   齐全 + 报告登记证据 JSON SHA-256；报告六字段齐全；硬编码凭据 0 处且前端不出现
   api_key；不引用真实凭据文件、如实声明未做真实发送

边界：只做静态结构 + 标准库/离线单测判定，不依赖浏览器与真实平台；
8/8 PASS 不等于真机联调或视觉确认。--root 仅用于自测夹具。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

MIN_DESIGN_CHARS = 2000
MIN_TOKENS = 12
MIN_JS_CASES = 8

CASCADE_TASKS = (
    "IM-05", "IM-06", "QA-03", "CL-01", "DP-01", "QA-04", "DP-02",
    "DP-03", "CL-03", "PROD-05", "PROD-06",
)

THREE_PANES = ("pane-stream", "pane-conversation", "pane-context")
PREF_TOKENS = ("loadPrefs", "savePrefs", "theme", "density", "motion")
JS_TEST_TOPICS = ("theme", "density", "motion", "fallback")

ENTRY_MARKERS = {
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
    "/api/v1/auth/login", "/api/v1/auth/logout", "/api/v1/auth/me",
    "/api/v1/messages", "/api/v1/messages/{messageId}/process",
    "/api/v1/messages/{messageId}/reply", "/api/v1/messages/{messageId}/retry",
    "/api/v1/todos",
)
WS_EVENTS = (
    "message.created", "message.status_changed", "message.reply_accepted",
    "message.send_failed", "connection.ready",
)
RECOVERY_TOKENS = ("cursor", "reconnect", "cursor=", "dedupe")
STATUS_KEYS = ("received", "stored", "displayed", "processed", "replying",
               "replied", "confirmed", "parse_failed", "ignored", "send_failed", "dead")
PLATFORM_TOKENS = (
    "open.feishu.cn", "oapi.dingtalk.com", "api.dingtalk.com",
    "dingtalk_stream", "app_secret", "appSecret", "access_token=",
)
# 冻结 web/package.json 现有的 7 个依赖（3 个运行时 + 4 个开发依赖），重档重构不得新增。
FROZEN_DEPS = (
    "vue", "element-plus", "axios", "vite",
    "@vitejs/plugin-vue", "eslint", "typescript",
)
OPTIMISTIC_SUCCESS = re.compile(r"(?:status|state)\s*[:=]\s*['\"]replied['\"]")
PY_CASE = re.compile(r"^\s*def test_", re.MULTILINE)
JS_CASE = re.compile(r"\btest\s*\(")
NETWORK_JS = ("fetch(", "XMLHttpRequest", "WebSocket")
HARDCODED_CREDENTIAL = re.compile(
    r"(?i)(?:app[_-]?secret|client[_-]?secret|access[_-]?token|api[_-]?key|"
    r"encrypt[_-]?key|aes[_-]?key|verification[_-]?token|password)[\"']?\s*[:=]\s*"
    r"['\"]([^'\"\s]{8,})['\"]"
)
PLACEHOLDER_VALUE = re.compile(
    r"(?i)^(?:replace[-_]?me|changeme|your[-_].+|<.+>|x{3,}|todo.*|example.*|dummy.*|placeholder.*)$"
)

ENH01_SPEC = {
    "task": "ENH-01",
    "design": "docs/design/enh01-ui-refactor-design.md",
    "adr": "docs/design/adr/0005-ui-refactor.md",
    "styles": "web/src/styles.css",
    "prefs": "web/src/ui/prefs.js",
    "prefs_test": "web/src/ui/prefs.test.js",
    "app": "web/src/App.vue",
    "workbench": "web/src/components/MessageWorkbench.vue",
    "reply": "web/src/components/ConversationReply.vue",
    "panel": "web/src/components/AiProviderPanel.vue",
    "state": "web/src/store/state.js",
    "stream": "web/src/api/stream.js",
    "client": "web/src/api/client.js",
    "contract": "contracts/openapi.json",
    "package": "web/package.json",
    "evidence": ".harness/evidence/ENH-01/enh-ui.json",
    "report": "docs/testing/enh01-ui-refactor-report.md",
    "report_fields": ("命令", "退出码", "用例数", "环境", "证据路径", "阈值"),
    "bound_keys": ("design", "adr", "styles", "prefs", "prefs_test", "app",
                   "workbench", "reply", "panel", "state", "stream", "client"),
    "node_commands": (
        "node --test web/src/ui/prefs.test.js",
        "node --test web/src/ai/provider.test.js",
        "node --test web/src/archive/filter.test.js",
        "node --test web/src/notify/desktop.test.js",
    ),
    "py_commands": (
        "python .harness/scripts/check_web.py",
        "python .harness/scripts/check_cl01.py --min-steps 7 --min-test-count 8",
        'python -m unittest discover -s tests -p "test_*.py"',
        'python -m unittest discover -s .harness/scripts -p "test_*.py"',
    ),
}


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
        print(f"enh01 ui check: {'PASS' if passed == total else 'FAIL'} ({passed}/{total} 项通过)")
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ENH-01 前端重档重构验证器")
    parser.add_argument("--root", help="待检查的仓库根目录（默认本脚本所在仓库）")
    parser.add_argument("--min-design-chars", type=int, default=MIN_DESIGN_CHARS)
    parser.add_argument("--min-tokens", type=int, default=MIN_TOKENS)
    parser.add_argument("--min-js-cases", type=int, default=MIN_JS_CASES)
    args = parser.parse_args(argv)
    if min(args.min_design_chars, args.min_tokens, args.min_js_cases) <= 0:
        parser.error("阈值必须为正整数")
    root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parents[2]

    keys = tuple(k for k in ENH01_SPEC if k not in {
        "task", "report_fields", "bound_keys", "node_commands", "py_commands",
    })
    paths = {key: root / ENH01_SPEC[key] for key in keys}
    text = {key: read_text(path) for key, path in paths.items()}
    for relative, markers in ENTRY_MARKERS.items():
        if relative not in text:
            text[relative] = read_text(root / relative)
    for relative in WEB_COMPONENTS:
        if relative not in text:
            text[relative] = read_text(root / relative)

    ev = {}
    try:
        value = json.loads(text["evidence"])
        if isinstance(value, dict):
            ev = value
    except (json.JSONDecodeError, TypeError):
        pass
    contract = {}
    try:
        value = json.loads(text["contract"])
        if isinstance(value, dict):
            contract = value
    except (json.JSONDecodeError, TypeError):
        pass
    package = {}
    try:
        value = json.loads(text["package"])
        if isinstance(value, dict):
            package = value
    except (json.JSONDecodeError, TypeError):
        pass

    report = Report()
    adr_approved = (re.search(r"(?m)^status:\s*approved\s*$", text["adr"]) is not None
                    and re.search(r"(?m)^approved_by:\s*\S+", text["adr"]) is not None)
    report.checks("交付物", [
        (f"设计文档 >= {args.min_design_chars} 字符且含 ENH-01（实测 {len(text['design'])}）",
         len(text["design"]) >= args.min_design_chars and "ENH-01" in text["design"]),
        ("ADR-0005 已批准且列出批准范围",
         adr_approved and "ENH-01" in text["adr"] and "重档" in text["adr"]),
        ("证据 JSON 可解析且含 task/sha256/scenarios/cascade",
         ev.get("task") == "ENH-01" and isinstance(ev.get("sha256"), dict)
         and isinstance(ev.get("scenarios"), list) and isinstance(ev.get("cascade"), list)),
    ])

    tokens = set(re.findall(r"(--[a-zA-Z][\w-]*)\s*:", text["styles"]))
    report.checks("双主题与显示偏好", [
        (f"styles.css >= {args.min_tokens} 个 CSS token 且含亮色主题覆盖（实测 {len(tokens)}）",
         len(tokens) >= args.min_tokens and "data-theme" in text["styles"]),
        (f"prefs.js 含 {'/'.join(PREF_TOKENS)}",
         all(token in text["prefs"] for token in PREF_TOKENS)),
        ("App.vue 含主题切换并写 documentElement.dataset.theme",
         "loadPrefs" in text["app"] and "dataset.theme" in text["app"]
         and "theme" in text["app"]),
        ("离线单测含 node:test 且覆盖主题/密度/动效/降级",
         "node:test" in text["prefs_test"]
         and all(topic in text["prefs_test"] for topic in JS_TEST_TOPICS)),
    ])

    entry_ok = all(
        (root / rel).is_file() and (root / rel).stat().st_size > 0
        and all(marker in text[rel] for marker in markers)
        for rel, markers in ENTRY_MARKERS.items()
    )
    report.checks("三栏值班台", [
        (f"App.vue 含三栏标记 {'/'.join(THREE_PANES)}",
         all(pane in text["app"] for pane in THREE_PANES)),
        ("MessageWorkbench 保留 filterMessages/archive/AiProviderPanel",
         all(token in text["workbench"] for token in ("filterMessages", "archive", "AiProviderPanel"))),
        ("6 个界面组件文件存在且非空",
         all((root / rel).is_file() and (root / rel).stat().st_size > 0 for rel in WEB_COMPONENTS)),
        ("8 个入口文件仍含 IM-05 约定标记", entry_ok),
    ])

    contract_paths = set(contract.get("paths") or {})
    client_routes = set(re.findall(r"['\"](/api/v1/[^'\"]+)['\"]", text["client"]))
    deps = set((package.get("dependencies") or {}) | (package.get("devDependencies") or {}))
    platform_hits = []
    for rel in sorted((root / "web" / "src").rglob("*")) if (root / "web" / "src").is_dir() else []:
        if rel.is_file() and rel.suffix.lower() in {".js", ".vue", ".ts"}:
            content = read_text(rel)
            platform_hits += [f"{rel.relative_to(root).as_posix()}: {t}"
                              for t in PLATFORM_TOKENS if t in content]
    report.checks("契约与路由不回归", [
        ("client.js 的 /api/v1 字面量全部落在 openapi.json paths 内",
         bool(client_routes) and not (client_routes - contract_paths)),
        ("8 条必需路由仍在", all(route in client_routes for route in REQUIRED_ROUTES)),
        (f"web/src 平台隔离 0 命中（命中: {platform_hits or '无'}）", not platform_hits),
        (f"package.json 未新增依赖（冻结 {sorted(FROZEN_DEPS)}）",
         bool(deps) and deps.issubset(set(FROZEN_DEPS))),
    ])

    report.checks("状态机诚实语义", [
        ("ConversationReply 不含乐观 replied", OPTIMISTIC_SUCCESS.search(text["reply"]) is None),
        (f"state.js 保留 11 态标签与 replying/send_failed/unauthorized",
         all(key in text["state"] for key in STATUS_KEYS)
         and all(key in text["state"] for key in ("replying", "send_failed", "unauthorized"))),
        ("stream.js 含 5 个 WS 事件与 4 个补拉标记",
         all(event in text["stream"] + text["state"] for event in WS_EVENTS)
         and all(token in text["stream"] for token in RECOVERY_TOKENS)),
        ("AiProviderPanel 保留 setActiveModel/select",
         "setActiveModel" in text["panel"] and "select" in text["panel"]),
    ])

    commands = ev.get("commands") or []

    def command_ok(expected: str) -> bool:
        return isinstance(commands, list) and any(
            isinstance(item, dict) and expected in str(item.get("command", ""))
            and item.get("exit_code") == 0 for item in commands)

    js_cases = len(JS_CASE.findall(text["prefs_test"]))
    report.checks("离线单测与回归命令", [
        ("证据登记 4 条 python 回归命令退出码 0",
         all(command_ok(cmd) for cmd in ENH01_SPEC["py_commands"])),
        ("证据登记 4 条 node --test 命令退出码 0",
         all(command_ok(cmd) for cmd in ENH01_SPEC["node_commands"])),
        (f"prefs.test.js >= {args.min_js_cases} 个 test()（实测 {js_cases}）",
         js_cases >= args.min_js_cases),
        ("覆盖主题/密度/动效/无回归四类且新测试无网络调用",
         all(topic in text["prefs_test"] for topic in JS_TEST_TOPICS)
         and not any(token in text["prefs_test"] for token in NETWORK_JS)),
    ])

    cascade = ev.get("cascade") or []
    cascade_ok = (isinstance(cascade, list)
                  and {item.get("task") for item in cascade if isinstance(item, dict)} >= set(CASCADE_TASKS)
                  and all(item.get("passes") is True for item in cascade if isinstance(item, dict)))
    regression = ev.get("regression") or {}
    report.checks("主闭环回归与级联", [
        (f"证据 cascade 覆盖 {len(CASCADE_TASKS)} 项且均 passes=true", cascade_ok),
        ("regression 登记 17 路由 / 273 单测与主闭环命令退出码",
         isinstance(regression, dict) and regression.get("routes") == 17
         and regression.get("unit_tests") == 273 and regression.get("main_loop_exit_code") == 0),
        ("报告如实声明离线/headless 非真机联调、样式稿非产品闭环",
         "离线单测" in text["report"] and "headless" in text["report"]
         and "真机浏览器联调" in text["report"] and "样式稿" in text["report"]),
    ])

    hashes = ev.get("sha256") or {}
    bind_ok = (isinstance(hashes, dict)
               and all(paths[key].is_file() and hashes.get(key) == sha256(paths[key])
                       for key in ENH01_SPEC["bound_keys"]))
    hits = [f"{key}:{number}" for key, content in text.items()
            for number, line in enumerate(content.splitlines(), 1)
            for match in HARDCODED_CREDENTIAL.finditer(line)
            if not PLACEHOLDER_VALUE.match(match.group(1))]
    fe_clean = all("api_key" not in text[key] for key in
                   ("prefs", "prefs_test", "app", "client", "panel"))
    redline_ok = (all("多平台连接器-信息.txt" not in content for content in text.values())
                  and "真实发送" in text["report"])
    report.checks("证据绑定与红线", [
        (f"{len(ENH01_SPEC['bound_keys'])} 份交付物 SHA-256 一致 + method/commands 齐全"
         " + 报告登记证据 JSON SHA-256",
         bind_ok and bool(ev.get("method")) and isinstance(ev.get("commands"), list)
         and paths["evidence"].is_file() and sha256(paths["evidence"]) in text["report"]),
        (f"报告六字段齐全（缺: {[f for f in ENH01_SPEC['report_fields'] if f not in text['report']] or '无'}）",
         all(field in text["report"] for field in ENH01_SPEC["report_fields"])),
        (f"硬编码凭据 0 处（命中: {hits or '无'}）且前端不出现 api_key", not hits and fe_clean),
        ("不引用真实凭据文件且如实声明无真实发送", redline_ok),
    ])

    return report.finish()


if __name__ == "__main__":
    raise SystemExit(main())
