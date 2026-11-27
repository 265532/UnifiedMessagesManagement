#!/usr/bin/env python3
"""IM-01 脚手架独立验证器（Harness 治理层，非产品代码）。

由 Arch/Super 依据 ADR-0001 的既定技术栈定义阈值；本文件位于受保护路径
`.harness/scripts/`，Dev-Core 无权修改。改动阈值等同改动验收标准，需 Super
Agent 批准并经 CODEOWNERS Owner 审查。本文件也是 IM-01 的 `verification.files`
证据之一；但 IM-01 尚未通过时 `harness.py ci` 不会因本文件改动触发「需重新
verify」，因此任何阈值改动必须随 Harness 规则变更单独提交并登记，不得静默改动。

量化阈值（8 项，全部硬性；任一不满足即退出码 1）：
  1. 必需脚手架文件      8/8 存在、非空、且各自包含约定标记
  2. Compose 服务        6/6：web / api / worker / mysql / redis / nginx
  3. 入库 .env 类文件     0 个（.env.example 除外；含任意子目录）
  4. .env.example 赋值    0 个非空值（仅 NON_SECRET_DEFAULTS 允许默认值）
  5. 源码硬编码凭据      0 处（含 JSON 形式赋值；忽略注释行）
  6. lint 接线           4/4：后端配置、前端脚本、CI 后端步骤、CI 前端步骤
  7. 分支规范            2/2：CODEOWNERS 非空 + README 声明 main 保护
  8. 一键启动说明        1/1：README 含 `docker compose up`

边界说明：
- lint 工具的实际执行由 `.github/workflows/` 的必需检查承担；本验证器只判定
  「lint 已接线」，不把配置存在冒充为 lint 已跑绿。AGENTS.md 第 9 节只要求
  `verification.commands` 跨平台可重跑，故未把 `ruff`/`npm` 调用写入 commands。
- 结构与密钥扫描由 feature_list.json 的 commands 中的 `validate` / `scan-secrets`
  执行；`harness.py ci` 由 CI 与 pre-commit 入口独立调用。commands 中不得写入
  `harness.py ci` 本身：ci 会重跑所有已通过任务的 commands，自引用会无限递归
  （2026-11-27 实现 IM-01 时发现并修复）。Compose 编排的静态判定由本验证器
  第 2 项承担；`docker compose config --quiet` 因不可重跑、依赖 Docker 与 cwd，
  已于 2026-11-27 裁决从 commands 移除。
- 「文件名 + 子串」属静态检查的设计边界：8/8 PASS 不等于脚手架可一键运行，
  可运行性由后续 DP/QA 的实际启动验证承担。
- 本验证器只用 Python 标准库，跨平台、可重跑；`--root` 仅用于自测夹具。
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

COMPOSE_SERVICES = ("web", "api", "worker", "mysql", "redis", "nginx")

REQUIRED_FILES = {
    "docker-compose.yml": ("services:",),
    "README.md": ("docker compose up", ".env.example"),
    ".env.example": ("FEISHU_APP_ID=",),
    ".gitignore": (".env", "!.env.example"),
    "pyproject.toml": ("fastapi", "ruff"),
    "web/package.json": ("vue", "vite"),
    "src/main.py": ("FastAPI",),
    ".github/workflows/harness.yml": ("harness.py ci",),
}

NON_SECRET_DEFAULTS = {"TOKEN_REFRESH_SKEW_SECONDS", "SESSION_IDLE_MINUTES"}
SOURCE_DIRS = ("src", "connectors", "web")
SOURCE_SUFFIXES = {".py", ".js", ".ts", ".vue"}

ENV_LINE = re.compile(r"^([A-Z][A-Z0-9_]*)=(.*)$")
SERVICE_LINE = re.compile(r"^  ([A-Za-z0-9_-]+):\s*$")
# 匹配任意目录层级下的 .env / .env.<name>（Git 路径统一用 / 分隔）。
TRACKED_ENV = re.compile(r"(?:^|/)\.env(?:\.|$)")
# 允许 JSON 形式的 "key": "value"；值前后的引号与键后的闭合引号均兼容。
HARDCODED_CREDENTIAL = re.compile(
    r"(?i)(?:app[_-]?secret|client[_-]?secret|access[_-]?token|api[_-]?key|"
    r"encrypt[_-]?key|aes[_-]?key|verification[_-]?token)[\"']?\s*[:=]\s*"
    r"['\"][^'\"\s]{8,}['\"]"
)


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore")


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
        verdict = "PASS" if passed == total else "FAIL"
        print(f"IM-01 scaffold check: {verdict} ({passed}/{total} 项通过)")
        return 0 if passed == total else 1


def check_required_files(root: Path, report: Report) -> None:
    details: list[str] = []
    present = 0
    for relative, markers in REQUIRED_FILES.items():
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
    report.add(
        f"必需脚手架文件 {present}/{len(REQUIRED_FILES)}",
        present == len(REQUIRED_FILES),
        details,
    )


def compose_service_names(root: Path) -> list[str]:
    path = root / "docker-compose.yml"
    if not path.is_file():
        return []
    names: list[str] = []
    in_services = False
    for line in read_text(path).splitlines():
        if re.match(r"^services:\s*$", line):
            in_services = True
            continue
        if not in_services:
            continue
        if line.strip() and not line.startswith(" "):
            break
        match = SERVICE_LINE.match(line)
        if match:
            names.append(match.group(1))
    return names


def check_compose_services(root: Path, report: Report) -> None:
    names = compose_service_names(root)
    missing = [name for name in COMPOSE_SERVICES if name not in names]
    details = []
    if missing:
        details.append(f"缺少服务: {', '.join(missing)}")
    if names:
        details.append(f"检出服务: {', '.join(names)}")
    if not (root / "docker-compose.yml").is_file():
        details.append("docker-compose.yml 不存在，无法解析 services 段")
    report.add(
        f"Compose 服务 {len(COMPOSE_SERVICES) - len(missing)}/{len(COMPOSE_SERVICES)}",
        not missing and bool(names),
        details,
    )


def tracked_env_files(root: Path) -> tuple[list[str], bool]:
    """返回 (命中的 .env 类文件, 是否使用 Git 元数据判定)。

    命中范围含任意子目录下的 .env*；`.env.example` 是受控模板，不计入。
    """
    if (root / ".git").exists():
        result = subprocess.run(
            ["git", "-c", "core.quotepath=false", "ls-files", "--cached"],
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if result.returncode != 0:
            return ["<git ls-files 执行失败>"], True
        hits = [
            name.strip()
            for name in result.stdout.splitlines()
            if name.strip()
            and name.strip().rsplit("/", 1)[-1] != ".env.example"
            and TRACKED_ENV.search(name.strip())
        ]
        return hits, True
    hits = [
        path.relative_to(root).as_posix()
        for path in root.rglob(".env*")
        if path.is_file()
        and ".git" not in path.relative_to(root).parts
        and path.name != ".env.example"
        and TRACKED_ENV.search(path.relative_to(root).as_posix())
    ]
    return hits, False


def check_env_not_tracked(root: Path, report: Report) -> None:
    hits, used_git = tracked_env_files(root)
    details = [f"命中的 .env 类文件: {', '.join(hits)}"] if hits else []
    if not used_git:
        details.append("无 Git 元数据，降级为检查工作区实体文件与 .gitignore 规则")
    gitignore = root / ".gitignore"
    if not gitignore.is_file() or ".env" not in read_text(gitignore):
        details.append(".gitignore 未声明 .env 排除规则")
        hits = hits or ["<.gitignore 规则缺失>"]
    report.add("入库 .env 类文件 0 个", not hits, details)


def check_env_example(root: Path, report: Report) -> None:
    path = root / ".env.example"
    if not path.is_file():
        report.add(".env.example 非空赋值 0 个", False, ["文件不存在"])
        return
    bad: list[str] = []
    for line in read_text(path).splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        match = ENV_LINE.match(line)
        if not match:
            continue
        key, value = match.group(1), match.group(2).strip()
        if value and key not in NON_SECRET_DEFAULTS:
            bad.append(f"{key}=<非空值>")
    report.add(
        ".env.example 非空赋值 0 个",
        not bad,
        [f"疑似写入示例文件的凭据: {', '.join(bad)}"] if bad else [
            f"允许的非敏感默认值: {', '.join(sorted(NON_SECRET_DEFAULTS))}"
        ],
    )


def check_hardcoded_credentials(root: Path, report: Report) -> None:
    hits: list[str] = []
    for dirname in SOURCE_DIRS:
        base = root / dirname
        if not base.is_dir():
            continue
        for path in base.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in SOURCE_SUFFIXES:
                continue
            if path.stat().st_size > 1_000_000:
                continue
            for number, line in enumerate(read_text(path).splitlines(), 1):
                stripped = line.lstrip()
                if stripped.startswith(("#", "//", "/*", "<!--")):
                    continue
                if HARDCODED_CREDENTIAL.search(line):
                    hits.append(f"{path.relative_to(root).as_posix()}:{number}")
    scanned = ", ".join(name for name in SOURCE_DIRS if (root / name).is_dir()) or "无源码目录"
    report.add(
        "源码硬编码凭据 0 处",
        not hits,
        [f"命中位置: {', '.join(hits)}"] if hits else [f"已扫描目录: {scanned}"],
    )


def check_lint_wiring(root: Path, report: Report) -> None:
    pyproject = root / "pyproject.toml"
    backend_config = pyproject.is_file() and "[tool.ruff" in read_text(pyproject)

    package = root / "web/package.json"
    frontend_script = False
    if package.is_file():
        try:
            data = json.loads(read_text(package))
            frontend_script = "lint" in (data.get("scripts") or {})
        except (json.JSONDecodeError, AttributeError, TypeError):
            frontend_script = False

    workflow_dir = root / ".github/workflows"
    workflows: list[Path] = []
    if workflow_dir.is_dir():
        workflows = sorted(workflow_dir.glob("*.yml")) + sorted(workflow_dir.glob("*.yaml"))
    texts = [read_text(path) for path in workflows]
    ci_backend = any("ruff" in text for text in texts)
    ci_frontend = any("npm run lint" in text for text in texts)

    flags = {
        "后端 lint 配置 [tool.ruff]": backend_config,
        "前端 lint 脚本 scripts.lint": frontend_script,
        "CI 后端 lint 步骤": ci_backend,
        "CI 前端 lint 步骤": ci_frontend,
    }
    details = [f"未满足: {name}" for name, ok in flags.items() if not ok]
    if not workflows:
        details.append("未检出任何 .github/workflows/*.yml")
    report.add(
        f"lint 接线 {sum(flags.values())}/4",
        all(flags.values()),
        details or ["lint 实际执行由 CI 必需检查承担；此处仅判定已接线"],
    )


def check_branch_policy(root: Path, report: Report) -> None:
    codeowners = root / ".github/CODEOWNERS"
    readme = root / "README.md"
    owner_ok = codeowners.is_file() and codeowners.stat().st_size > 0
    readme_text = read_text(readme) if readme.is_file() else ""
    branch_ok = "CODEOWNERS" in readme_text and "main" in readme_text
    details = []
    if not owner_ok:
        details.append(".github/CODEOWNERS 缺失或为空")
    if not branch_ok:
        details.append("README 未声明 main 分支保护与 CODEOWNERS 信任锚")
    report.add(
        f"分支规范 {int(owner_ok) + int(branch_ok)}/2",
        owner_ok and branch_ok,
        details,
    )


def check_one_command_startup(root: Path, report: Report) -> None:
    readme = root / "README.md"
    text = read_text(readme) if readme.is_file() else ""
    ok = "docker compose up" in text
    report.add(
        "一键启动说明 1/1",
        ok,
        [] if ok else ["README 未写明 `docker compose up` 启动命令"],
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="IM-01 脚手架验证器")
    parser.add_argument("--root", help="待检查的仓库根目录（默认本脚本所在仓库）")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parents[2]

    report = Report()
    check_required_files(root, report)
    check_compose_services(root, report)
    check_env_not_tracked(root, report)
    check_env_example(root, report)
    check_hardcoded_credentials(root, report)
    check_lint_wiring(root, report)
    check_branch_policy(root, report)
    check_one_command_startup(root, report)
    return report.finish()


if __name__ == "__main__":
    raise SystemExit(main())
