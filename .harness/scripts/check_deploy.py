#!/usr/bin/env python3
"""DP-01 Docker 独立部署包独立验证器（Harness 治理层，非产品代码）。

由 Arch/Super 依据 DP-01 DoD（前后端 Dockerfile 与 compose 完整；配置外部化；
纯净环境可从零构建并通过健康检查）、DevOps-Agent 角色规则、NFR-08 与
docker-compose.yml 既定 6 服务拓扑定义；本文件位于受保护路径，DevOps 无权修改。

量化阈值（8 项，全部硬性；任一不满足即退出码 1）：
  1. 部署包文件         6/6：api/worker/web Dockerfile、nginx.conf、compose、.env.example
  2. Compose 拓扑与引用 4/4：6 服务齐全；api/worker 指向 deploy Dockerfile；nginx 挂载 conf
  3. Dockerfile 完整    3/3：三个 Dockerfile 各含 FROM/COPY/RUN 与 CMD 或 ENTRYPOINT
  4. 配置外部化         3/3：compose 凭据走 ${VAR}/env_file；${VAR} 全部登记于
                             .env.example；示例文件无非空敏感赋值
  5. 健康检查接线       4/4：mysql/redis healthcheck；api 健康检查（compose 或
                             Dockerfile HEALTHCHECK，指向 /api/v1/health 或 /healthz）；
                             nginx.conf 含 proxy_pass
  6. 构建与健康证据     1/1：.harness/evidence/DP-01/build-health.json 登记真实
                             docker 构建命令、exit_code=0、>= --min-health-services
                             个服务健康 ok=true、环境与 Git HEAD
  7. 构建报告与绑定     1/1：报告含命令/退出码/环境/证据路径/健康检查，登记证据
                             SHA-256 与实际一致，明确本机构建不等于纯净 Linux 演练
  8. 部署包硬编码凭据   0 处：deploy/、web/Dockerfile、compose 无凭据字面量
                             （忽略注释行；Dockerfile ENV/ARG 不得写敏感值）

边界说明：
- 第 6/7 项要求**真实执行** docker build / compose up / 健康检查后归档的证据；
  AI 不得虚构命令输出或健康结果。本验证器只校验证据结构与哈希绑定，不重跑
  docker（AGENTS.md 第 9 节：commands 跨平台可重跑，不依赖 Docker 与 cwd，
  沿用 IM-01 对 `docker compose config` 的裁决）。
- DP-01 通过表示部署包完整且有一次真实从零构建+健康检查记录；**不等于**
  「纯净 Linux 从零部署演练至少两次」——后者由 DP-02（human_required）承担。
- 只用 Python 标准库，跨平台、可重跑；--root 仅用于自测夹具。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

MIN_HEALTH_SERVICES = 4

DEPLOY_FILES = (
    "deploy/api.Dockerfile",
    "deploy/worker.Dockerfile",
    "web/Dockerfile",
    "deploy/nginx.conf",
    "docker-compose.yml",
    ".env.example",
)
DOCKERFILES = ("deploy/api.Dockerfile", "deploy/worker.Dockerfile", "web/Dockerfile")
COMPOSE_SERVICES = ("web", "api", "worker", "mysql", "redis", "nginx")
HEALTH_SERVICES = ("api", "mysql", "redis", "nginx")
EVIDENCE_FILE = ".harness/evidence/DP-01/build-health.json"
REPORT_FILE = "docs/deployment/build-health-report.md"
REPORT_FIELDS = ("命令", "退出码", "环境", "证据路径", "健康检查")

NON_SECRET_DEFAULTS = {"TOKEN_REFRESH_SKEW_SECONDS", "SESSION_IDLE_MINUTES"}
ENV_LINE = re.compile(r"^([A-Z][A-Z0-9_]*)=(.*)$")
SERVICE_LINE = re.compile(r"^  ([A-Za-z0-9_-]+):\s*$")
COMPOSE_VAR = re.compile(r"\$\{([A-Z][A-Z0-9_]*)\}")
HARDCODED_CREDENTIAL = re.compile(
    r"(?i)(?:app[_-]?secret|client[_-]?secret|access[_-]?token|api[_-]?key|"
    r"encrypt[_-]?key|aes[_-]?key|verification[_-]?token|password)[\"']?\s*[:=]\s*"
    r"['\"][^'\"\s]{8,}['\"]"
)
DOCKERFILE_SECRET_ENV = re.compile(
    r"(?i)^\s*(?:ENV|ARG)\s+\S*(?:secret|password|token|api[_-]?key)\S*\s*[=\s]\s*\S+"
)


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
        print(f"DP-01 deploy check: {'PASS' if passed == total else 'FAIL'} ({passed}/{total} 项通过)")
        return 0 if passed == total else 1


def read_text(path: Path) -> str:
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8", errors="ignore")


def check_files(root: Path, report: Report) -> None:
    details: list[str] = []
    present = 0
    for relative in DEPLOY_FILES:
        path = root / relative
        if not path.is_file() or path.stat().st_size == 0:
            details.append(f"缺失或为空: {relative}")
        else:
            present += 1
    report.add(f"部署包文件 {present}/{len(DEPLOY_FILES)}", present == len(DEPLOY_FILES), details)


def compose_service_blocks(root: Path) -> dict[str, str]:
    """按服务名切分 compose 文本块（两空格缩进约定，与 check_scaffold 一致）。"""
    text = read_text(root / "docker-compose.yml")
    blocks: dict[str, str] = {}
    current: str | None = None
    in_services = False
    for line in text.splitlines():
        if re.match(r"^services:\s*$", line):
            in_services = True
            continue
        if not in_services:
            continue
        if line.strip() and not line.startswith(" "):
            break
        match = SERVICE_LINE.match(line)
        if match:
            current = match.group(1)
            blocks[current] = ""
        elif current:
            blocks[current] += line + "\n"
    return blocks


def check_topology(root: Path, report: Report) -> None:
    blocks = compose_service_blocks(root)
    compose = read_text(root / "docker-compose.yml")
    checks = [
        ("6/6 服务齐全", all(name in blocks for name in COMPOSE_SERVICES)),
        ("api 构建指向 deploy/api.Dockerfile", "deploy/api.Dockerfile" in blocks.get("api", "")),
        ("worker 构建指向 deploy/worker.Dockerfile", "deploy/worker.Dockerfile" in blocks.get("worker", "")),
        ("nginx 挂载 deploy/nginx.conf", "deploy/nginx.conf" in blocks.get("nginx", "")),
    ]
    report.checks("Compose 拓扑与引用", checks)
    if not compose:
        report.items[-1] = (report.items[-1][0], False, ["docker-compose.yml 不存在"])


def check_dockerfiles(root: Path, report: Report) -> None:
    details: list[str] = []
    present = 0
    for relative in DOCKERFILES:
        text = read_text(root / relative)
        if not text:
            details.append(f"缺失或为空: {relative}")
            continue
        missing = [marker for marker in ("FROM", "COPY", "RUN") if marker not in text]
        if "CMD" not in text and "ENTRYPOINT" not in text:
            missing.append("CMD/ENTRYPOINT")
        if missing:
            details.append(f"{relative} 缺少: {', '.join(missing)}")
        else:
            present += 1
    report.add(f"Dockerfile 完整 {present}/{len(DOCKERFILES)}", present == len(DOCKERFILES), details)


def check_externalization(root: Path, report: Report) -> None:
    compose = read_text(root / "docker-compose.yml")
    example = read_text(root / ".env.example")
    variables = set(COMPOSE_VAR.findall(compose))
    example_keys = {
        match.group(1)
        for line in example.splitlines()
        if (match := ENV_LINE.match(line.strip()))
    }
    unregistered = sorted(variables - example_keys)
    literal_secret = re.search(
        r"(?i)(MYSQL_PASSWORD|MYSQL_ROOT_PASSWORD):\s*[\"']?[^\s$\"'][^\n]*", compose
    )
    bad_defaults: list[str] = []
    for line in example.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        match = ENV_LINE.match(line)
        if match and match.group(2).strip() and match.group(1) not in NON_SECRET_DEFAULTS:
            bad_defaults.append(match.group(1))
    checks = [
        ("compose 凭据走 ${VAR}，无字面量", "env_file" in compose and literal_secret is None),
        (f"compose ${{VAR}} 全部登记于 .env.example（未登记: {unregistered or '无'}）", not unregistered and bool(variables)),
        (".env.example 无非空敏感赋值", not bad_defaults),
    ]
    report.checks("配置外部化", checks)


def check_health_wiring(root: Path, report: Report) -> None:
    blocks = compose_service_blocks(root)
    api_dockerfile = read_text(root / "deploy/api.Dockerfile")
    api_health = (
        "healthcheck" in blocks.get("api", "")
        or "HEALTHCHECK" in api_dockerfile
    ) and (
        "/api/v1/health" in blocks.get("api", "") + api_dockerfile
        or "/healthz" in blocks.get("api", "") + api_dockerfile
    )
    checks = [
        ("mysql healthcheck 已配置", "healthcheck" in blocks.get("mysql", "")),
        ("redis healthcheck 已配置", "healthcheck" in blocks.get("redis", "")),
        ("api 健康检查指向 /api/v1/health 或 /healthz", api_health),
        ("nginx.conf 含 proxy_pass 反代", "proxy_pass" in read_text(root / "deploy/nginx.conf")),
    ]
    report.checks("健康检查接线", checks)


def check_build_evidence(root: Path, minimum: int, report: Report) -> tuple[dict, str]:
    path = root / EVIDENCE_FILE
    text = read_text(path)
    details: list[str] = []
    evidence: dict = {}
    digest = ""
    if not text:
        details.append(f"缺失或为空: {EVIDENCE_FILE}")
    else:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        try:
            parsed = json.loads(text)
            evidence = parsed if isinstance(parsed, dict) else {}
            if not evidence:
                details.append("证据顶层必须是对象")
        except json.JSONDecodeError as exc:
            details.append(f"JSON 解析失败: {exc}")
    if evidence:
        meta = evidence.get("meta") or {}
        for field in ("command", "environment", "git_head"):
            value = meta.get(field)
            if not isinstance(value, str) or not value.strip():
                details.append(f"meta 缺少: {field}")
        build = evidence.get("build") or {}
        if build.get("exit_code") != 0:
            details.append("build.exit_code 必须为 0（真实构建成功）")
        if "docker" not in str(build.get("command", "")):
            details.append("build.command 必须是真实 docker 构建命令")
        health = evidence.get("health")
        entries = [item for item in health if isinstance(item, dict)] if isinstance(health, list) else []
        ok_services = {
            str(item.get("service")) for item in entries
            if item.get("ok") is True and item.get("service")
        }
        covered = [name for name in HEALTH_SERVICES if name in ok_services]
        if len(covered) < minimum:
            details.append(f"健康 ok=true 服务 {len(covered)} < {minimum}（要求覆盖 api/mysql/redis/nginx）")
    report.add("构建与健康证据 1/1" if not details else "构建与健康证据 0/1", not details, details)
    return evidence, digest


def check_report(root: Path, digest: str, report: Report) -> None:
    text = read_text(root / REPORT_FILE)
    details = [f"缺少字段: {field}" for field in REPORT_FIELDS if field not in text]
    if not digest:
        details.append("证据缺失，无法核对 SHA-256")
    elif digest not in text:
        details.append("报告登记的证据 SHA-256 与实际文件不一致（证据变更后须重新归档并更新报告）")
    if not all(token in text for token in ("纯净", "DP-02", "不等于")):
        details.append("必须明确：本机构建通过不等于纯净 Linux 从零演练（DP-02 承担）")
    report.add("构建报告与绑定 1/1" if not details else "构建报告与绑定 0/1", not details, details)


def check_no_credentials(root: Path, report: Report) -> None:
    hits: list[str] = []
    targets = [root / "docker-compose.yml", root / "web/Dockerfile"]
    deploy_dir = root / "deploy"
    if deploy_dir.is_dir():
        targets.extend(sorted(path for path in deploy_dir.rglob("*") if path.is_file()))
    for path in targets:
        if not path.is_file() or path.stat().st_size > 1_000_000:
            continue
        for number, line in enumerate(read_text(path).splitlines(), 1):
            stripped = line.lstrip()
            if stripped.startswith("#"):
                continue
            if HARDCODED_CREDENTIAL.search(line):
                hits.append(f"{path.relative_to(root).as_posix()}:{number}")
            if path.suffix == ".Dockerfile" or path.name == "Dockerfile":
                if DOCKERFILE_SECRET_ENV.match(line):
                    hits.append(f"{path.relative_to(root).as_posix()}:{number} (ENV/ARG 敏感赋值)")
    report.add(
        "部署包硬编码凭据 0 处",
        not hits,
        [f"命中位置: {', '.join(hits)}"] if hits else ["已扫描 compose、web/Dockerfile 与 deploy/ 全部文件"],
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="DP-01 Docker 独立部署包验证器")
    parser.add_argument("--root", help="待检查的仓库根目录（默认本脚本所在仓库）")
    parser.add_argument("--min-health-services", type=int, default=MIN_HEALTH_SERVICES)
    args = parser.parse_args(argv)
    if args.min_health_services <= 0 or args.min_health_services > len(HEALTH_SERVICES):
        parser.error(f"--min-health-services 须在 1..{len(HEALTH_SERVICES)} 之间")
    root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parents[2]

    report = Report()
    check_files(root, report)
    check_topology(root, report)
    check_dockerfiles(root, report)
    check_externalization(root, report)
    check_health_wiring(root, report)
    _, digest = check_build_evidence(root, args.min_health_services, report)
    check_report(root, digest, report)
    check_no_credentials(root, report)
    return report.finish()


if __name__ == "__main__":
    raise SystemExit(main())
