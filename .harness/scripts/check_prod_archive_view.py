"""PROD-05 受保护验证器：历史归档视图（8 项量化阈值）。

阈值：
1. 交付物 2/2：设计文档 md >= 1500 字符且标注 PROD-05；证据 JSON 可解析且含 task/sha256/scenarios
2. 归档状态口径 2/2：纯逻辑模块 ARCHIVE_STATUSES 精确为 confirmed/dead；
   证据 JSON archive_statuses 一致，且设计文档声明活跃/归档互斥
3. 复用现有搜索 3/3：模块含 keyword/status/platform 三类条件；工作台组件保留三个筛选控件
   并调用 filterMessages；证据 JSON 三类筛选字段齐全
4. 时间范围筛选 2/2：模块含 occurred_at 与 from/to 闭区间边界逻辑；
   证据 JSON time_ranges >= 2 场景且含边界命中与空结果
5. 主工作台默认活跃 2/2：工作台组件默认 view="active" 且模板有归档切换控件；
   证据 JSON default_view="active" 且含 archive_visible 说明
6. 离线单测 4/4：node --test 命令退出码 0 登记；测试文件 >= 8 个 test() 用例；
   覆盖归档边界/时间边界/关键词/默认活跃四类；无网络调用
7. 证据绑定 3/3：design/module/component/test 的 SHA-256 与 LF 规范化字节一致；
   method/commands 齐全；报告登记证据 JSON SHA-256
8. 报告与红线 4/4：六字段齐全 + 硬编码凭据 0 处 + 「离线单测≠真机浏览器实测」口径声明
   + 不引用真实凭据文件、如实声明未做真实发送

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

PROD05_SPEC = {
    "task": "PROD-05",
    "design": "docs/design/archive-view-design.md",
    "module": "web/src/archive/filter.js",
    "component": "web/src/components/MessageWorkbench.vue",
    "test": "web/src/archive/filter.test.js",
    "evidence": ".harness/evidence/PROD-05/archive-view.json",
    "report": "docs/testing/prod05-archive-view-report.md",
    "archive_statuses": ("confirmed", "dead"),
    "report_fields": ("命令", "退出码", "用例数", "环境", "证据路径", "阈值"),
    "test_topics": ("ARCHIVE_STATUSES", "occurred_at", "filterMessages", '"active"'),
    "test_command": "node --test web/src/archive/filter.test.js",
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
        print(f"prod05 archive view check: {'PASS' if passed == total else 'FAIL'} ({passed}/{total} 项通过)")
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
    parser = argparse.ArgumentParser(description="PROD-05 历史归档视图验证器")
    parser.add_argument("--root", help="待检查的仓库根目录（默认本脚本所在仓库）")
    parser.add_argument("--min-design-chars", type=int, default=MIN_DESIGN_CHARS)
    parser.add_argument("--min-test-cases", type=int, default=MIN_TEST_CASES)
    args = parser.parse_args(argv)
    if min(args.min_design_chars, args.min_test_cases) <= 0:
        parser.error("阈值必须为正整数")
    root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parents[2]

    keys = ("design", "module", "component", "test", "evidence", "report")
    paths = {key: root / PROD05_SPEC[key] for key in keys}
    text = {key: read_text(path) for key, path in paths.items()}
    evidence = None
    try:
        value = json.loads(text["evidence"])
        if isinstance(value, dict):
            evidence = value
    except (json.JSONDecodeError, TypeError):
        pass
    report = Report()

    report.checks("交付物", [
        (f"设计文档 >= {args.min_design_chars} 字符且含 PROD-05（实测 {len(text['design'])}）",
         len(text["design"]) >= args.min_design_chars and "PROD-05" in text["design"]),
        ("证据 JSON 可解析且含 task/sha256/scenarios",
         isinstance(evidence, dict) and evidence.get("task") == "PROD-05"
         and isinstance(evidence.get("sha256"), dict) and isinstance(evidence.get("scenarios"), list)),
    ])

    statuses = evidence.get("archive_statuses", []) if isinstance(evidence, dict) else []
    status_ok = (isinstance(statuses, list) and tuple(statuses) == PROD05_SPEC["archive_statuses"])
    module_status_ok = ("ARCHIVE_STATUSES" in text["module"]
                        and all(f'"{s}"' in text["module"] for s in PROD05_SPEC["archive_statuses"]))
    report.checks("归档状态口径", [
        ("模块 ARCHIVE_STATUSES 精确为 confirmed/dead", module_status_ok and status_ok),
        ("设计文档声明活跃/归档互斥", "活跃" in text["design"] and "归档" in text["design"]
         and ("互斥" in text["design"] or "不重叠" in text["design"])),
    ])

    filters = evidence.get("filters", {}) if isinstance(evidence, dict) else {}
    report.checks("复用现有搜索", [
        ("模块含 keyword/status/platform 三类条件",
         all(token in text["module"] for token in ("keyword", "status", "platform"))),
        ("工作台保留三个筛选控件并调用 filterMessages",
         all(token in text["component"] for token in ("keyword", "statusFilter", "platformFilter", "filterMessages"))
         and "aria-label=\"搜索消息内容\"" in text["component"]),
        ("证据 JSON 三类筛选字段齐全",
         isinstance(filters, dict) and all(key in filters for key in ("keyword", "status", "platform"))),
    ])

    ranges = evidence.get("time_ranges", []) if isinstance(evidence, dict) else []
    range_ok = (isinstance(ranges, list) and len(ranges) >= 2
                and any(isinstance(r, dict) and r.get("boundary_hit") is True for r in ranges)
                and any(isinstance(r, dict) and r.get("matched") == 0 for r in ranges))
    report.checks("时间范围筛选", [
        ("模块含 occurred_at 与 from/to 闭区间边界逻辑",
         "occurred_at" in text["module"] and "from" in text["module"] and "to" in text["module"]
         and ("return false" in text["module"])),
        ("证据登记 >= 2 个时间场景且含边界命中与空结果", range_ok),
    ])

    default_view = evidence.get("default_view") if isinstance(evidence, dict) else None
    report.checks("主工作台默认活跃", [
        ("工作台默认 view=\"active\" 且有归档切换控件",
         'ref("active")' in text["component"] and "archive" in text["component"]
         and ("查看归档" in text["component"] or "返回工作台" in text["component"])),
        ("证据 default_view=active 且登记 archive_visible 说明",
         default_view == "active" and isinstance(evidence, dict) and bool(evidence.get("archive_visible"))),
    ])

    commands = evidence.get("commands", []) if isinstance(evidence, dict) else []
    cmd_ok = isinstance(commands, list) and any(
        isinstance(item, dict) and PROD05_SPEC["test_command"] in str(item.get("command", ""))
        and item.get("exit_code") == 0 for item in commands)
    cases = len(TEST_CASE.findall(text["test"]))
    no_network = not any(token in text["test"] for token in ("fetch(", "XMLHttpRequest", "WebSocket"))
    report.checks("离线单测", [
        (f"node --test 退出码 0 已登记（阈值 {PROD05_SPEC['test_command']}）", cmd_ok),
        (f"测试文件 >= {args.min_test_cases} 个 test() 用例（实测 {cases}）", cases >= args.min_test_cases),
        ("覆盖归档边界/时间边界/关键词/默认活跃四类",
         all(topic in text["test"] for topic in PROD05_SPEC["test_topics"])),
        ("离线：node:test 且无网络调用", "node:test" in text["test"] and no_network),
    ])

    hashes = evidence.get("sha256", {}) if isinstance(evidence, dict) else {}
    bind_ok = (isinstance(hashes, dict)
               and all(paths[key].is_file() and hashes.get(key) == sha256(paths[key])
                       for key in ("design", "module", "component", "test")))
    report.checks("证据绑定", [
        ("design/module/component/test SHA-256 与 LF 规范化字节一致", bind_ok),
        ("method/commands 齐全", isinstance(evidence, dict) and bool(evidence.get("method"))
         and isinstance(evidence.get("commands"), list)),
        ("报告登记证据 JSON SHA-256 且一致",
         paths["evidence"].is_file() and sha256(paths["evidence"]) in text["report"]),
    ])

    fields_ok = all(field in text["report"] for field in PROD05_SPEC["report_fields"])
    hits = [f"{key}:{number}" for key, content in text.items()
            for number, line in enumerate(content.splitlines(), 1) if HARDCODED_CREDENTIAL.search(line)]
    caliber_ok = "离线单测" in text["report"] and "真机" in text["report"]
    redline_ok = (all("多平台连接器-信息.txt" not in content for content in text.values())
                  and "真实发送" in text["report"])
    report.checks("报告与红线", [
        ("报告六字段齐全", fields_ok),
        (f"硬编码凭据 0 处（命中: {hits or '无'}）", not hits),
        ("报告含离线单测与真机口径声明", caliber_ok),
        ("不引用真实凭据文件且如实声明无真实发送", redline_ok),
    ])

    return report.finish()


if __name__ == "__main__":
    raise SystemExit(main())
