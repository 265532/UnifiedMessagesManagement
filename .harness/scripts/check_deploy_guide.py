#!/usr/bin/env python3
"""DP-03 从零到一部署指南独立验证器（Harness 治理层，非产品代码）。

由 Super 依据 DP-03 DoD（精确到每条命令；新环境仅按文档即可复现；包含故障排查
与回滚）、DevOps-Agent 角色规则与 DP-02 两次真实演练记录定义；本文件位于受保护
路径，DevOps 无权修改。

量化阈值（8 项，全部硬性；任一不满足即退出码 1）：
  1. 指南文件与规模     1/1：docs/deployment/deploy-guide.md 存在、非空、
                             >= --min-chars 字符，且标注任务号 DP-03
  2. 必备章节           8/8：前置条件 / 安装 Docker / 获取部署包 / 配置凭据 /
                             构建与启动 / 健康检查与冒烟 / 故障排查 / 回滚
                             各有一个 Markdown 标题
  3. 命令规模           >= --min-commands：bash 代码块内非空非注释命令行数
  4. 关键命令           7/7：git clone / apt-get install / cp .env.example .env /
                             docker compose build / docker compose up -d /
                             /api/v1/health / docker compose down 均出现在代码块内
  5. 与冻结部署包一致   4/4：6 服务名齐全；80:80 端口映射如实引用；
                             引用的 6 个部署包文件真实存在；.env 六个必填键齐全
  6. 演练证据绑定       2/2：指南引用 drill-1/drill-2 的 drill.json 路径，
                             登记其 SHA-256 与实际一致，且 failures 为空列表
                             （命令来源于真实演练，而非凭空编写）
  7. 故障排查           >= --min-troubleshoot 条条目，且覆盖四类真实失败：
                             npm registry / pip(PyPI) 超时 / 端口占用 / 镜像拉取
  8. 回滚与红线         3/3 子项：回滚含 compose down、-v 数据丢失警示、数据备份；
                             指南硬编码凭据 0 处；边界声明含 WSL2/不等于/比赛

边界说明：
- 「新环境仅按文档即可复现」的证据链是：指南命令与 DP-02 两次干净环境演练实际
  执行的命令一致（第 6 项哈希绑定 drill.json）。本验证器不重跑 Docker，也不
  冒充第三次演练；指南须如实声明演练环境为 WSL2、不等于比赛指定服务器实测。
- 只用 Python 标准库，跨平台、可重跑；--root 仅用于自测夹具。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

MIN_CHARS = 6000
MIN_COMMANDS = 30
MIN_TROUBLESHOOT = 5

GUIDE_FILE = "docs/deployment/deploy-guide.md"
SECTIONS = (
    "前置条件",
    "安装 Docker",
    "获取部署包",
    "配置凭据",
    "构建与启动",
    "健康检查与冒烟",
    "故障排查",
    "回滚",
)
KEY_COMMANDS = (
    "git clone",
    "apt-get install",
    "cp .env.example .env",
    "docker compose build",
    "docker compose up -d",
    "/api/v1/health",
    "docker compose down",
)
COMPOSE_SERVICES = ("web", "api", "worker", "mysql", "redis", "nginx")
PACKAGE_FILES = (
    "docker-compose.yml",
    ".env.example",
    "deploy/nginx.conf",
    "deploy/api.Dockerfile",
    "deploy/worker.Dockerfile",
    "web/Dockerfile",
)
ENV_KEYS = (
    "MYSQL_DATABASE",
    "MYSQL_USER",
    "MYSQL_PASSWORD",
    "MYSQL_ROOT_PASSWORD",
    "UM_ADMIN_USERNAME",
    "UM_ADMIN_PASSWORD",
)
DRILL_EVIDENCE = (
    ".harness/evidence/DP-02/drill-1/drill.json",
    ".harness/evidence/DP-02/drill-2/drill.json",
)
TROUBLE_CLASSES = (
    ("npm", ("npm",)),
    ("pip/PyPI 超时", ("pip", "PyPI", "pythonhosted")),
    ("端口占用", ("端口",)),
    ("镜像拉取", ("镜像拉取", "registry-mirrors", "拉取失败", "pull")),
)
HARDCODED_CREDENTIAL = re.compile(
    r"(?i)(?:app[_-]?secret|client[_-]?secret|access[_-]?token|api[_-]?key|"
    r"encrypt[_-]?key|aes[_-]?key|verification[_-]?token|password)[\"']?\s*[:=]\s*"
    r"['\"][^'\"\s]{8,}['\"]"
)
BASH_BLOCK = re.compile(r"```bash\s*\n(.*?)```", re.DOTALL)
HEADING = re.compile(r"^(#{1,6})\s+(.*)$")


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
        print(f"DP-03 deploy guide check: {'PASS' if passed == total else 'FAIL'} ({passed}/{total} 项通过)")
        return 0 if passed == total else 1


def read_text(path: Path) -> str:
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8", errors="ignore")


def code_block_text(guide: str) -> str:
    return "\n".join(BASH_BLOCK.findall(guide))


def command_lines(guide: str) -> list[str]:
    lines: list[str] = []
    for block in BASH_BLOCK.findall(guide):
        for line in block.splitlines():
            stripped = line.strip()
            if stripped and not stripped.startswith("#"):
                lines.append(stripped)
    return lines


def section_text(guide: str, keyword: str) -> str:
    """取包含 keyword 的标题到下一个同级或更高级标题之间的正文。"""
    lines = guide.splitlines()
    start = None
    level = 0
    for index, line in enumerate(lines):
        match = HEADING.match(line)
        if match and keyword in match.group(2):
            start = index + 1
            level = len(match.group(1))
            break
    if start is None:
        return ""
    body: list[str] = []
    for line in lines[start:]:
        match = HEADING.match(line)
        if match and len(match.group(1)) <= level:
            break
        body.append(line)
    return "\n".join(body)


def check_guide_file(root: Path, guide: str, minimum: int, report: Report) -> None:
    details: list[str] = []
    if not guide:
        details.append(f"缺失或为空: {GUIDE_FILE}")
    else:
        if len(guide) < minimum:
            details.append(f"字符数 {len(guide)} < {minimum}")
        if "DP-03" not in guide:
            details.append("指南须标注任务号 DP-03")
    report.add("指南文件与规模 1/1" if not details else "指南文件与规模 0/1", not details, details)


def check_sections(guide: str, report: Report) -> None:
    headings = [match.group(2) for line in guide.splitlines() if (match := HEADING.match(line))]
    checks = [
        (f"章节「{keyword}」", any(keyword in heading for heading in headings))
        for keyword in SECTIONS
    ]
    report.checks("必备章节", checks)


def check_commands(guide: str, minimum: int, report: Report) -> None:
    lines = command_lines(guide)
    report.add(
        f"命令规模 {len(lines)}/{minimum}",
        len(lines) >= minimum,
        [] if len(lines) >= minimum else [f"bash 代码块命令行数 {len(lines)} < {minimum}"],
    )


def check_key_commands(guide: str, report: Report) -> None:
    code = code_block_text(guide)
    checks = [(f"代码块含「{command}」", command in code) for command in KEY_COMMANDS]
    report.checks("关键命令", checks)


def check_package_consistency(root: Path, guide: str, report: Report) -> None:
    missing_files = [relative for relative in PACKAGE_FILES if not (root / relative).is_file()]
    missing_keys = [key for key in ENV_KEYS if key not in guide]
    checks = [
        ("6 服务名齐全", all(name in guide for name in COMPOSE_SERVICES)),
        ("如实引用 80:80 端口映射", "80:80" in guide),
        (f"引用的部署包文件存在（缺失: {missing_files or '无'}）", not missing_files),
        (f".env 必填键齐全（缺失: {missing_keys or '无'}）", not missing_keys),
    ]
    report.checks("与冻结部署包一致", checks)


def check_drill_binding(root: Path, guide: str, report: Report) -> None:
    checks: list[tuple[str, bool]] = []
    for relative in DRILL_EVIDENCE:
        label = relative.split("/")[-2]
        path = root / relative
        ok = relative in guide
        detail = f"{label}: 指南未引用 {relative}"
        if ok and not path.is_file():
            ok, detail = False, f"{label}: 证据文件不存在 {relative}"
        if ok:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            if digest not in guide:
                ok, detail = False, f"{label}: 指南登记的 SHA-256 与证据实际不一致"
            else:
                try:
                    data = json.loads(read_text(path))
                    failures = data.get("failures")
                    if not isinstance(failures, list) or failures:
                        ok, detail = False, f"{label}: failures 须为空列表（真实演练 0 失败）"
                except json.JSONDecodeError:
                    ok, detail = False, f"{label}: drill.json 解析失败"
        checks.append((f"{label} 证据绑定（{detail}）" if not ok else f"{label} 证据绑定", ok))
    report.checks("演练证据绑定", checks)


def check_troubleshoot(guide: str, minimum: int, report: Report) -> None:
    body = section_text(guide, "故障排查")
    entries = [
        line for line in body.splitlines()
        if re.match(r"^\s*(?:\d+\.|[-*]|\|)\s*\S", line) and not re.match(r"^\s*\|[\s:-]+\|", line)
    ]
    # 表头行不计入条目
    entries = [line for line in entries if not re.match(r"^\s*\|\s*(?:症状|现象|问题|故障)\s*\|", line)]
    details: list[str] = []
    if len(entries) < minimum:
        details.append(f"故障排查条目 {len(entries)} < {minimum}")
    for label, keywords in TROUBLE_CLASSES:
        if not any(keyword in body for keyword in keywords):
            details.append(f"未覆盖真实失败类别: {label}")
    report.add(
        f"故障排查 {len(entries)}/{minimum} 条且覆盖四类",
        not details,
        details,
    )


def check_rollback_and_redline(root: Path, guide: str, report: Report) -> None:
    rollback = section_text(guide, "回滚")
    hits = [
        f"{GUIDE_FILE}:{number}"
        for number, line in enumerate(guide.splitlines(), 1)
        if HARDCODED_CREDENTIAL.search(line)
    ]
    checks = [
        (
            "回滚 3/3（compose down / -v 数据警示 / 备份）",
            "docker compose down" in rollback
            and "-v" in rollback
            and any(token in rollback for token in ("数据丢失", "不可恢复", "清空"))
            and any(token in rollback for token in ("mysqldump", "备份")),
        ),
        (f"硬编码凭据 0 处（命中: {hits or '无'}）", not hits),
        (
            "边界声明（WSL2/不等于/比赛）",
            all(token in guide for token in ("WSL2", "不等于", "比赛")),
        ),
    ]
    report.checks("回滚与红线", checks)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="DP-03 从零到一部署指南验证器")
    parser.add_argument("--root", help="待检查的仓库根目录（默认本脚本所在仓库）")
    parser.add_argument("--min-chars", type=int, default=MIN_CHARS)
    parser.add_argument("--min-commands", type=int, default=MIN_COMMANDS)
    parser.add_argument("--min-troubleshoot", type=int, default=MIN_TROUBLESHOOT)
    args = parser.parse_args(argv)
    if args.min_chars <= 0 or args.min_commands <= 0 or args.min_troubleshoot <= 0:
        parser.error("阈值必须为正整数")
    root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parents[2]
    guide = read_text(root / GUIDE_FILE)

    report = Report()
    check_guide_file(root, guide, args.min_chars, report)
    check_sections(guide, report)
    check_commands(guide, args.min_commands, report)
    check_key_commands(guide, report)
    check_package_consistency(root, guide, report)
    check_drill_binding(root, guide, report)
    check_troubleshoot(guide, args.min_troubleshoot, report)
    check_rollback_and_redline(root, guide, report)
    return report.finish()


if __name__ == "__main__":
    raise SystemExit(main())