#!/usr/bin/env python3
"""DP-02 纯净 Linux 从零部署演练独立验证器（Harness 治理层，非产品代码）。

由 Arch/Super 依据 DP-02 DoD（两次使用独立干净环境；命令、日志、健康检查和
时间记录完整；失败记录不得删除）、DP-01 部署包实况（docker-compose.yml 6 服务、
scripts/deploy_health_check.py）与 DevOps-Agent 角色规则定义；本文件位于受保护
路径，DevOps-Agent 无权修改，改动阈值等同改动验收标准，须 Super Agent 批准并
经 CODEOWNERS Owner 审查。

量化阈值（8 项，全部硬性；任一不满足即退出码 1）：
  1. 演练证据         2/2：.harness/evidence/DP-02/drill-1|drill-2/drill.json
                             存在、可解析、task=DP-02、drill 编号互异
  2. 独立干净环境     2/2：两次 environment.env_id 互异且非空；clean_baseline
                             声明 fresh_environment=true、docker_preinstalled=false；
                             os 与 kernel 非空（干净基线可复核）
  3. 命令记录完整     2/2：phases 覆盖 install-docker / fetch-package /
                             build-or-load / compose-up / health-check 五阶段，
                             每阶段 commands 非空且每条含 cmd 与整数 exit_code
  4. 健康检查证据     2/2：health.services 覆盖 web/api/worker/mysql/redis/nginx
                             6/6 且全部 ok=true；health.checks 非空且至少一条
                             HTTP 探测 http_code=200（含边缘代理链路）
  5. 时间记录         2/2：started_at / finished_at 为可解析 ISO 时间且
                             finished > started；duration_seconds > 0
  6. 失败记录保留     1/1：每次演练 failures 为列表（可为空但必须存在）；
                             phases 中任何 exit_code != 0 的命令必须在 failures
                             中有同 cmd 记录（失败不得删除）；每次演练
                             session.log 原始日志存在且非空
  7. 演练报告         1/1：docs/testing/deploy-drill-report.md 含命令/退出码/
                             环境/时间/证据路径/结论六字段，写明两次独立环境，
                             并声明演练环境不等于比赛指定服务器、以人工批准为准
  8. 凭据扫描         0 处：演练 JSON、原始日志与报告无凭据字面量

边界说明（不得夸大）：
- 本验证器只判定证据的结构、一致性与完整性，**不执行部署、不访问远程仓库**；
  证据须由 DevOps 在真实干净环境中执行产生，静态检查通过不等于部署已演练。
- 演练环境为本机全新 WSL2 发行版（2026-12-09 Owner 批准的替代方案），其内核
  与比赛指定服务器不同；「可在指定纯净服务器零依赖启动」的最终确认属决赛现场
  演示与人工批准范围，本验证器与 drill 证据均不冒充比赛指定服务器实测。
- DP-02 human_required=true：verify 须 --human-approved-by（真人姓名），
  AI 不得代填批准人；失败记录不得删除，不得以重试成功掩盖首次失败。
- 只用 Python 标准库，跨平台、可重跑；--root 仅用于自测夹具。
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime
from pathlib import Path

MIN_DRILLS = 2
REQUIRED_PHASES = ("install-docker", "fetch-package", "build-or-load", "compose-up", "health-check")
REQUIRED_SERVICES = ("web", "api", "worker", "mysql", "redis", "nginx")
REPORT_FILE = "docs/testing/deploy-drill-report.md"
REPORT_FIELDS = ("命令", "退出码", "环境", "时间", "证据路径", "结论")
HARDCODED_CREDENTIAL = re.compile(
    r"(?i)(?:app[_-]?secret|client[_-]?secret|access[_-]?token|api[_-]?key|"
    r"encrypt[_-]?key|aes[_-]?key|verification[_-]?token)[\"']?\s*[:=]\s*"
    r"['\"]?[A-Za-z0-9_\-]{16,}['\"]?"
)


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
        print(f"DP-02 deploy drill check: {'PASS' if passed == total else 'FAIL'} ({passed}/{total} 项通过)")
        return 0 if passed == total else 1


def read_text(path: Path) -> str:
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8", errors="ignore")


def load_drills(root: Path, count: int) -> tuple[list[dict], list[str]]:
    drills: list[dict] = []
    errors: list[str] = []
    for index in range(1, count + 1):
        relative = f".harness/evidence/DP-02/drill-{index}/drill.json"
        path = root / relative
        text = read_text(path)
        if not text:
            errors.append(f"缺失或为空: {relative}")
            drills.append({})
            continue
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            errors.append(f"{relative}: JSON 解析失败 {exc}")
            drills.append({})
            continue
        if not isinstance(data, dict):
            errors.append(f"{relative}: 顶层必须是对象")
            drills.append({})
            continue
        if data.get("task") != "DP-02":
            errors.append(f"{relative}: task 必须为 DP-02")
        if data.get("drill") != index:
            errors.append(f"{relative}: drill 编号必须为 {index}")
        drills.append(data)
    return drills, errors


def check_evidence(drills: list[dict], errors: list[str], report: Report) -> None:
    ok = not errors and all(drill for drill in drills)
    report.add(f"演练证据 {len(drills)}/{len(drills)}" if ok else f"演练证据 0/{len(drills)}", ok, errors)


def check_clean_env(drills: list[dict], report: Report) -> None:
    details: list[str] = []
    env_ids: list[str] = []
    good = 0
    for index, drill in enumerate(drills, 1):
        env = drill.get("environment") if isinstance(drill.get("environment"), dict) else {}
        env_id = str(env.get("env_id") or "")
        baseline = env.get("clean_baseline") if isinstance(env.get("clean_baseline"), dict) else {}
        problems: list[str] = []
        if not env_id.strip():
            problems.append("environment.env_id 缺失")
        if not str(env.get("os") or "").strip():
            problems.append("environment.os 缺失")
        if not str(env.get("kernel") or "").strip():
            problems.append("environment.kernel 缺失")
        if baseline.get("fresh_environment") is not True:
            problems.append("clean_baseline.fresh_environment 必须为 true")
        if baseline.get("docker_preinstalled") is not False:
            problems.append("clean_baseline.docker_preinstalled 必须为 false")
        if problems:
            details.extend(f"drill-{index}: {p}" for p in problems)
        else:
            good += 1
            env_ids.append(env_id)
    if len(set(env_ids)) != len(drills):
        details.append("两次演练的 environment.env_id 必须互异（独立环境）")
        good = 0
    report.add(f"独立干净环境 {good}/{len(drills)}", good == len(drills) and not details, details)


def check_commands(drills: list[dict], report: Report) -> None:
    details: list[str] = []
    good = 0
    for index, drill in enumerate(drills, 1):
        phases = drill.get("phases")
        phases = [p for p in phases if isinstance(p, dict)] if isinstance(phases, list) else []
        by_name = {str(p.get("name")): p for p in phases}
        problems: list[str] = []
        for name in REQUIRED_PHASES:
            phase = by_name.get(name)
            if phase is None:
                problems.append(f"缺少阶段 {name}")
                continue
            commands = phase.get("commands")
            commands = [c for c in commands if isinstance(c, dict)] if isinstance(commands, list) else []
            if not commands:
                problems.append(f"阶段 {name} 无命令记录")
                continue
            for cmd in commands:
                if not str(cmd.get("cmd") or "").strip():
                    problems.append(f"阶段 {name} 存在空 cmd")
                if not isinstance(cmd.get("exit_code"), int):
                    problems.append(f"阶段 {name} 命令缺少整数 exit_code: {str(cmd.get('cmd'))[:60]}")
        if problems:
            details.extend(f"drill-{index}: {p}" for p in problems)
        else:
            good += 1
    report.add(f"命令记录完整 {good}/{len(drills)}", good == len(drills), details)


def check_health(drills: list[dict], report: Report) -> None:
    details: list[str] = []
    good = 0
    for index, drill in enumerate(drills, 1):
        health = drill.get("health") if isinstance(drill.get("health"), dict) else {}
        services = health.get("services")
        services = [s for s in services if isinstance(s, dict)] if isinstance(services, list) else []
        by_service = {str(s.get("service")): s for s in services}
        problems: list[str] = []
        for name in REQUIRED_SERVICES:
            service = by_service.get(name)
            if service is None:
                problems.append(f"健康记录缺少服务 {name}")
            elif service.get("ok") is not True:
                problems.append(f"服务 {name} 健康检查未通过")
        checks = health.get("checks")
        checks = [c for c in checks if isinstance(c, dict)] if isinstance(checks, list) else []
        if not checks:
            problems.append("health.checks 为空（须有 HTTP 探测记录）")
        elif not any(c.get("http_code") == 200 for c in checks):
            problems.append("health.checks 无 http_code=200 的探测记录")
        if problems:
            details.extend(f"drill-{index}: {p}" for p in problems)
        else:
            good += 1
    report.add(f"健康检查证据 {good}/{len(drills)}", good == len(drills), details)


def parse_iso(value: object) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def check_times(drills: list[dict], report: Report) -> None:
    details: list[str] = []
    good = 0
    for index, drill in enumerate(drills, 1):
        started = parse_iso(drill.get("started_at"))
        finished = parse_iso(drill.get("finished_at"))
        duration = drill.get("duration_seconds")
        problems: list[str] = []
        if started is None:
            problems.append("started_at 缺失或不可解析")
        if finished is None:
            problems.append("finished_at 缺失或不可解析")
        if started and finished and finished <= started:
            problems.append("finished_at 必须晚于 started_at")
        if not isinstance(duration, (int, float)) or duration <= 0:
            problems.append("duration_seconds 必须为正数")
        if problems:
            details.extend(f"drill-{index}: {p}" for p in problems)
        else:
            good += 1
    report.add(f"时间记录 {good}/{len(drills)}", good == len(drills), details)


def check_failures(root: Path, drills: list[dict], report: Report) -> None:
    details: list[str] = []
    for index, drill in enumerate(drills, 1):
        failures = drill.get("failures")
        if not isinstance(failures, list):
            details.append(f"drill-{index}: failures 必须为列表（可为空但必须存在，失败记录不得删除）")
            failures = []
        failed_cmds = {str(f.get("cmd") or "") for f in failures if isinstance(f, dict)}
        phases = drill.get("phases")
        phases = [p for p in phases if isinstance(p, dict)] if isinstance(phases, list) else []
        for phase in phases:
            commands = phase.get("commands")
            commands = [c for c in commands if isinstance(c, dict)] if isinstance(commands, list) else []
            for cmd in commands:
                if isinstance(cmd.get("exit_code"), int) and cmd["exit_code"] != 0:
                    if str(cmd.get("cmd") or "") not in failed_cmds:
                        details.append(
                            f"drill-{index}: 失败命令未保留在 failures: {str(cmd.get('cmd'))[:60]}"
                        )
        log = root / f".harness/evidence/DP-02/drill-{index}/session.log"
        if not read_text(log):
            details.append(f"drill-{index}: session.log 原始日志缺失或为空")
    report.add("失败记录保留 1/1" if not details else "失败记录保留 0/1", not details, details)


def check_report(root: Path, report: Report) -> None:
    text = read_text(root / REPORT_FILE)
    details = [f"缺少字段: {field}" for field in REPORT_FIELDS if field not in text]
    if "独立" not in text or "两次" not in text:
        details.append("报告必须写明两次独立干净环境")
    if "指定服务器" not in text or not ("不等于" in text or "不等同" in text):
        details.append("报告必须声明：演练环境不等于比赛指定服务器，以人工批准为准")
    if "人工" not in text:
        details.append("报告必须写明人工批准边界")
    report.add("演练报告 1/1" if not details else "演练报告 0/1", not details, details)


def check_credentials(root: Path, drills: list[dict], report: Report) -> None:
    hits: list[str] = []
    targets: list[Path] = [root / REPORT_FILE]
    for index in range(1, len(drills) + 1):
        targets.append(root / f".harness/evidence/DP-02/drill-{index}/drill.json")
        targets.append(root / f".harness/evidence/DP-02/drill-{index}/session.log")
    for path in targets:
        if not path.is_file() or path.stat().st_size > 2_000_000:
            continue
        for number, line in enumerate(read_text(path).splitlines(), 1):
            if HARDCODED_CREDENTIAL.search(line):
                hits.append(f"{path.relative_to(root).as_posix()}:{number}")
    report.add(
        "凭据扫描 0 处",
        not hits,
        [f"命中位置: {', '.join(hits)}"] if hits else ["已扫描演练证据、原始日志与报告"],
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="DP-02 纯净 Linux 从零部署演练验证器")
    parser.add_argument("--root", help="待检查的仓库根目录（默认本脚本所在仓库）")
    parser.add_argument("--min-drills", type=int, default=MIN_DRILLS)
    args = parser.parse_args(argv)
    if args.min_drills != MIN_DRILLS:
        parser.error(f"--min-drills 必须为 {MIN_DRILLS}（DoD 至少两次，不得裁剪）")
    root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parents[2]

    report = Report()
    drills, errors = load_drills(root, args.min_drills)
    check_evidence(drills, errors, report)
    check_clean_env(drills, report)
    check_commands(drills, report)
    check_health(drills, report)
    check_times(drills, report)
    check_failures(root, drills, report)
    check_report(root, report)
    check_credentials(root, drills, report)
    return report.finish()


if __name__ == "__main__":
    raise SystemExit(main())