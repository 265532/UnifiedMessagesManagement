"""PROD-06 受保护验证器：AI 供应商管理模块（含模型快捷切换，8 项量化阈值）。

阈值：
1. 交付物 3/3：设计文档 md >= 2000 字符且标注 PROD-06；ADR-0004 已批准（status/approved_by
   非空且列出四条增量路由）；证据 JSON 可解析且含 task/sha256/scenarios
2. 契约增量合规 4/4：openapi.json 含四条新路由；既有 13 条路由路径全部保留；
   app.py 接线四条路由；client.js 含四条新路由且无契约外路由
3. 供应商注册与运行时切换 3/3：registry 含供应商/模型注册表 + set_active + 按场景默认；
   证据登记 >= 2 供应商 >= 3 模型且切换 before != after、restarted=false（同进程生效）；
   面板有切换控件并调用切换 API，工作台挂载该面板
4. 摘要可回溯 2/2：service 摘要结果带 message_id 且设计文档声明回溯口径；
   证据摘要场景 message_id 与 source_message_id 一致
5. 异常降级不阻断 3/3：service 含异常捕获与规则式兜底；证据 >= 3 类故障注入
   （provider_error/timeout/missing_key）均 degraded=true 且 main_loop_blocked=false；
   离线单测覆盖降级分支
6. 指标入库与预算护栏 3/3：建 ai_calls 表并记录 latency_ms/degraded；
   证据 metrics 三指标齐全且 degrade_rate 与 degraded_calls/calls 实算一致；
   预算超限降级场景已登记且 registry 含预算阈值逻辑
7. 离线单测 4/4：python 与 node 两条测试命令退出码 0 已登记；
   后端 >= 8 个 test_ 用例、前端 >= 8 个 test() 用例；覆盖切换/降级/预算/回溯四类；无网络调用
8. 证据绑定与红线 4/4：八份交付物 SHA-256 与 LF 规范化字节一致 + method/commands 齐全
   + 报告登记证据 JSON SHA-256；报告六字段齐全；硬编码凭据 0 处且前端不出现 api_key；
   口径声明「离线单测 + Mock 供应商 != 真实供应商实测」并如实声明未做真实发送

Dev 无权修改本验证器；passes 只由 harness.py verify 写入。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

MIN_DESIGN_CHARS = 2000
MIN_PY_CASES = 8
MIN_JS_CASES = 8
MIN_PROVIDERS = 2
MIN_MODELS = 3
MIN_FAILURE_KINDS = 3

NEW_ROUTES = (
    "/api/v1/ai/providers",
    "/api/v1/ai/active",
    "/api/v1/messages/{messageId}/summary",
    "/api/v1/ai/metrics",
)
BASELINE_ROUTES = (
    "/api/v1/auth/login",
    "/api/v1/auth/logout",
    "/api/v1/auth/me",
    "/api/v1/messages",
    "/api/v1/messages/{messageId}",
    "/api/v1/messages/{messageId}/process",
    "/api/v1/messages/{messageId}/reply",
    "/api/v1/messages/{messageId}/retry",
    "/api/v1/messages/{messageId}/confirm",
    "/api/v1/todos",
    "/api/v1/stats",
    "/webhooks/{platform}",
    "/api/v1/health",
)
FAILURE_KINDS = ("provider_error", "timeout", "missing_key")

PROD06_SPEC = {
    "task": "PROD-06",
    "design": "docs/design/ai-provider-design.md",
    "adr": "docs/design/adr/0004-ai-provider-endpoints.md",
    "contract": "contracts/openapi.json",
    "registry": "src/runtime/ai/registry.py",
    "service": "src/runtime/ai/service.py",
    "app": "src/runtime/app.py",
    "test": "tests/test_ai_provider.py",
    "fe_module": "web/src/ai/provider.js",
    "fe_test": "web/src/ai/provider.test.js",
    "panel": "web/src/components/AiProviderPanel.vue",
    "workbench": "web/src/components/MessageWorkbench.vue",
    "client": "web/src/api/client.js",
    "evidence": ".harness/evidence/PROD-06/ai-provider.json",
    "report": "docs/testing/prod06-ai-provider-report.md",
    "report_fields": ("命令", "退出码", "用例数", "环境", "证据路径", "阈值"),
    "py_topics": ("set_active", "degraded", "message_id", "budget"),
    "js_topics": ("providers", "active", "degraded"),
    "py_test_command": 'python -m unittest discover -s tests -p "test_ai_provider.py"',
    "js_test_command": "node --test web/src/ai/provider.test.js",
    "bound_keys": ("design", "adr", "registry", "service", "panel", "fe_module", "test", "fe_test"),
}

HARDCODED_CREDENTIAL = re.compile(
    r"(?i)(?:app[_-]?secret|client[_-]?secret|access[_-]?token|api[_-]?key|"
    r"encrypt[_-]?key|aes[_-]?key|verification[_-]?token|password)[\"']?\s*[:=]\s*"
    r"['\"]([^'\"\s]{8,})['\"]"
)
# 冻结契约的 schema 示例用 "password": "replace-me" 占位；只放行显式占位值，真实密钥仍拦截。
PLACEHOLDER_VALUE = re.compile(
    r"(?i)^(?:replace[-_]?me|changeme|your[-_].+|<.+>|x{3,}|todo.*|example.*|dummy.*|placeholder.*)$"
)
PY_CASE = re.compile(r"^\s*def test_", re.MULTILINE)
JS_CASE = re.compile(r"\btest\s*\(")
NETWORK_PY = ("import requests", "urlopen", "httpx", "socket.", "http.client")
NETWORK_JS = ("fetch(", "XMLHttpRequest", "WebSocket")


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
        print(f"prod06 ai provider check: {'PASS' if passed == total else 'FAIL'} ({passed}/{total} 项通过)")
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


def is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PROD-06 AI 供应商管理模块验证器")
    parser.add_argument("--root", help="待检查的仓库根目录（默认本脚本所在仓库）")
    parser.add_argument("--min-design-chars", type=int, default=MIN_DESIGN_CHARS)
    parser.add_argument("--min-py-cases", type=int, default=MIN_PY_CASES)
    parser.add_argument("--min-js-cases", type=int, default=MIN_JS_CASES)
    args = parser.parse_args(argv)
    if min(args.min_design_chars, args.min_py_cases, args.min_js_cases) <= 0:
        parser.error("阈值必须为正整数")
    root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parents[2]

    keys = tuple(key for key in PROD06_SPEC if key not in {
        "task", "report_fields", "py_topics", "js_topics",
        "py_test_command", "js_test_command", "bound_keys",
    })
    paths = {key: root / PROD06_SPEC[key] for key in keys}
    text = {key: read_text(path) for key, path in paths.items()}
    evidence = None
    try:
        value = json.loads(text["evidence"])
        if isinstance(value, dict):
            evidence = value
    except (json.JSONDecodeError, TypeError):
        pass
    ev = evidence if isinstance(evidence, dict) else {}
    contract = None
    try:
        value = json.loads(text["contract"])
        if isinstance(value, dict):
            contract = value
    except (json.JSONDecodeError, TypeError):
        pass
    report = Report()

    adr = text["adr"]
    adr_approved = (re.search(r"(?m)^status:\s*approved\s*$", adr) is not None
                    and re.search(r"(?m)^approved_by:\s*\S+", adr) is not None)
    report.checks("交付物", [
        (f"设计文档 >= {args.min_design_chars} 字符且含 PROD-06（实测 {len(text['design'])}）",
         len(text["design"]) >= args.min_design_chars and "PROD-06" in text["design"]),
        ("ADR-0004 已批准且列出四条增量路由",
         adr_approved and all(route in adr for route in NEW_ROUTES)),
        ("证据 JSON 可解析且含 task/sha256/scenarios",
         ev.get("task") == "PROD-06" and isinstance(ev.get("sha256"), dict)
         and isinstance(ev.get("scenarios"), list)),
    ])

    contract_paths = set((contract or {}).get("paths") or {})
    client_routes = set(re.findall(r"['\"](/api/v1/[^'\"]+)['\"]", text["client"]))
    report.checks("契约增量合规", [
        ("openapi.json 含四条新路由", all(route in contract_paths for route in NEW_ROUTES)),
        ("既有 13 条路由路径全部保留", all(route in contract_paths for route in BASELINE_ROUTES)),
        ("app.py 接线四条路由",
         all(route in text["app"] for route in NEW_ROUTES[:2] + NEW_ROUTES[3:])
         and "/summary" in text["app"]),
        ("client.js 含四条新路由且无契约外路由",
         all(route in client_routes for route in NEW_ROUTES)
         and not (client_routes - contract_paths)),
    ])

    providers = ev.get("providers") or []
    models = ev.get("models") or []
    switch = ev.get("switch") or {}
    switch_ok = (isinstance(switch, dict) and bool(switch.get("before"))
                 and bool(switch.get("after")) and switch.get("before") != switch.get("after")
                 and switch.get("restarted") is False)
    report.checks("供应商注册与运行时切换", [
        ("registry 含注册表 + set_active + 按场景默认",
         all(token in text["registry"] for token in ("PROVIDERS", "MODELS", "set_active", "scene"))),
        (f"证据 >= {MIN_PROVIDERS} 供应商 >= {MIN_MODELS} 模型且切换同进程生效（before != after, restarted=false）",
         isinstance(providers, list) and len(providers) >= MIN_PROVIDERS
         and isinstance(models, list) and len(models) >= MIN_MODELS and switch_ok),
        ("面板有切换控件并调用切换 API，工作台已挂载",
         "setActiveModel" in text["panel"] and "<select" in text["panel"]
         and "AiProviderPanel" in text["workbench"]),
    ])

    scenarios = ev.get("scenarios") or []
    summary_ok = any(
        isinstance(item, dict) and item.get("kind") == "summary"
        and is_number(item.get("message_id"))
        and item.get("message_id") == item.get("source_message_id")
        for item in scenarios
    )
    report.checks("摘要可回溯", [
        ("service 摘要结果带 message_id 且设计文档声明回溯口径",
         "message_id" in text["service"] and "回溯" in text["design"]),
        ("证据摘要场景 message_id 与 source_message_id 一致", summary_ok),
    ])

    degraded = [item for item in scenarios
                if isinstance(item, dict) and item.get("kind") in FAILURE_KINDS]
    kinds = {item.get("kind") for item in degraded}
    failure_ok = (len(kinds) >= MIN_FAILURE_KINDS
                  and all(item.get("degraded") is True and item.get("main_loop_blocked") is False
                          for item in degraded))
    report.checks("异常降级不阻断", [
        ("service 含异常捕获与规则式兜底",
         "except" in text["service"] and "rule_based" in text["service"]),
        (f"证据 >= {MIN_FAILURE_KINDS} 类故障注入均降级且主闭环不阻断（实测 {sorted(kinds)}）", failure_ok),
        ("离线单测覆盖降级分支", "degraded" in text["test"] and "rule_based" in text["test"]),
    ])

    metrics = ev.get("metrics") or {}
    calls = metrics.get("calls")
    degraded_calls = metrics.get("degraded_calls")
    rate_ok = (is_number(calls) and calls >= 3 and is_number(degraded_calls)
               and is_number(metrics.get("degrade_rate"))
               and abs(metrics["degrade_rate"] - degraded_calls / calls) < 1e-6)
    budget_ok = any(isinstance(item, dict) and item.get("kind") == "budget_exceeded"
                    and item.get("degraded") is True for item in scenarios)
    report.checks("指标入库与预算护栏", [
        ("建 ai_calls 表并记录 latency_ms/degraded",
         "ai_calls" in text["service"] and "CREATE TABLE" in text["service"]
         and "latency_ms" in text["service"] and "degraded" in text["service"]),
        ("证据三指标齐全且 degrade_rate 与 degraded_calls/calls 实算一致",
         rate_ok and is_number(metrics.get("success_rate")) and is_number(metrics.get("avg_latency_ms"))),
        ("预算超限降级已登记且 registry 含预算阈值逻辑",
         budget_ok and "budget" in text["registry"] and "limit" in text["registry"]),
    ])

    commands = ev.get("commands") or []

    def command_ok(expected: str) -> bool:
        return isinstance(commands, list) and any(
            isinstance(item, dict) and expected in str(item.get("command", ""))
            and item.get("exit_code") == 0 for item in commands)

    py_cases = len(PY_CASE.findall(text["test"]))
    js_cases = len(JS_CASE.findall(text["fe_test"]))
    offline_ok = ("unittest" in text["test"]
                  and not any(token in text["test"] for token in NETWORK_PY)
                  and "node:test" in text["fe_test"]
                  and not any(token in text["fe_test"] for token in NETWORK_JS))
    report.checks("离线单测", [
        ("后端单测命令退出码 0 已登记", command_ok(PROD06_SPEC["py_test_command"])),
        ("前端 node --test 命令退出码 0 已登记", command_ok(PROD06_SPEC["js_test_command"])),
        (f"后端 >= {args.min_py_cases} 用例（实测 {py_cases}）且前端 >= {args.min_js_cases} 用例（实测 {js_cases}）",
         py_cases >= args.min_py_cases and js_cases >= args.min_js_cases),
        ("覆盖切换/降级/预算/回溯四类且无网络调用",
         all(topic in text["test"] for topic in PROD06_SPEC["py_topics"])
         and all(topic in text["fe_test"] for topic in PROD06_SPEC["js_topics"])
         and offline_ok),
    ])

    hashes = ev.get("sha256") or {}
    bind_ok = (isinstance(hashes, dict)
               and all(paths[key].is_file() and hashes.get(key) == sha256(paths[key])
                       for key in PROD06_SPEC["bound_keys"]))
    hits = [f"{key}:{number}" for key, content in text.items()
            for number, line in enumerate(content.splitlines(), 1)
            for match in HARDCODED_CREDENTIAL.finditer(line)
            if not PLACEHOLDER_VALUE.match(match.group(1))]
    fe_clean = all("api_key" not in text[key] for key in ("panel", "fe_module", "fe_test", "client"))
    caliber_ok = ("离线单测" in text["report"] and "Mock" in text["report"]
                  and "真实供应商" in text["report"])
    redline_ok = (all("多平台连接器-信息.txt" not in content for content in text.values())
                  and "真实发送" in text["report"])
    report.checks("证据绑定与红线", [
        ("八份交付物 SHA-256 一致 + method/commands 齐全 + 报告登记证据 JSON SHA-256",
         bind_ok and bool(ev.get("method")) and isinstance(ev.get("commands"), list)
         and paths["evidence"].is_file() and sha256(paths["evidence"]) in text["report"]),
        (f"报告六字段齐全（缺: {[f for f in PROD06_SPEC['report_fields'] if f not in text['report']] or '无'}）",
         all(field in text["report"] for field in PROD06_SPEC["report_fields"])),
        (f"硬编码凭据 0 处（命中: {hits or '无'}）且前端不出现 api_key", not hits and fe_clean),
        ("口径声明离线/Mock 非真实供应商实测且不引用真实凭据文件、如实声明无真实发送",
         caliber_ok and redline_ok),
    ])

    return report.finish()


if __name__ == "__main__":
    raise SystemExit(main())