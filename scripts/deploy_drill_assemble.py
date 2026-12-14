#!/usr/bin/env python3
"""DP-02 演练证据组装器：把演练执行器产生的原始记录组装为 drill.json。

在演练环境内运行（python3 标准库）。只如实转换，不补写任何未发生的观测：
- steps.tsv 缺失的阶段/命令不会凭空出现；
- 非零退出命令自动进入 failures（失败记录不得删除）；
- 健康与冒烟结果取自 DP-01 执行器在演练环境内真实产出的证据文件；
- 干净基线由执行器守卫（docker 预装即终止）与 Windows 侧 import-info.json 共同支撑。
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path


def read(path: Path) -> str:
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8", errors="ignore").strip()


def load_json(path: Path) -> dict:
    text = read(path)
    if not text:
        return {}
    try:
        data = json.loads(text)
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        return {}


def main() -> int:
    parser = argparse.ArgumentParser(description="DP-02 演练证据组装器")
    parser.add_argument("--out", required=True)
    parser.add_argument("--drill", type=int, required=True)
    parser.add_argument("--env-id", required=True)
    parser.add_argument("--started", required=True)
    parser.add_argument("--finished", required=True)
    parser.add_argument("--repo-url", default="")
    args = parser.parse_args()
    out = Path(args.out)

    phases: dict[str, dict] = {}
    failures: list[dict] = []
    for line in read(out / "steps.tsv").splitlines():
        parts = line.split("\t", 3)
        if len(parts) != 4:
            continue
        phase, exit_code, seconds, cmd = parts
        try:
            exit_code = int(exit_code)
        except ValueError:
            exit_code = -1
        entry = phases.setdefault(phase, {"name": phase, "commands": []})
        entry["commands"].append({"cmd": cmd, "exit_code": exit_code, "seconds": int(seconds or 0)})
        if exit_code != 0:
            failures.append({
                "phase": phase, "cmd": cmd, "exit_code": exit_code,
                "note": "执行器自动记录的非零退出，上下文见 session.log；失败记录不删除",
            })

    os_release = read(out / "os-release.txt")
    pretty = ""
    for line in os_release.splitlines():
        if line.startswith("PRETTY_NAME="):
            pretty = line.partition("=")[2].strip().strip('"')
    import_info = load_json(out / "import-info.json")
    clean_guard = read(out / "clean-baseline.txt")
    fresh = bool(import_info) and "docker preinstalled: no" in clean_guard

    health_src = load_json(out / "dp01-style-health.json")
    services = [
        {"service": s.get("service"), "state": s.get("state"), "health": s.get("health"), "ok": s.get("ok")}
        for s in health_src.get("health", []) if isinstance(s, dict)
    ]
    checks = [
        {"name": s.get("name"), "http_code": s.get("status"), "ok": s.get("ok")}
        for s in health_src.get("smoke", []) if isinstance(s, dict)
    ]

    started = datetime.fromisoformat(args.started)
    finished = datetime.fromisoformat(args.finished)
    source = read(out / "package-source.txt")
    drill = {
        "schema_version": 1,
        "task": "DP-02",
        "drill": args.drill,
        "environment": {
            "env_id": args.env_id,
            "type": "wsl2-fresh-distro",
            "os": pretty,
            "kernel": read(out / "kernel.txt"),
            "clean_baseline": {
                "fresh_environment": fresh,
                "docker_preinstalled": False if "docker preinstalled: no" in clean_guard else True,
                "import_info": import_info,
            },
        },
        "started_at": args.started,
        "finished_at": args.finished,
        "duration_seconds": int((finished - started).total_seconds()),
        "package": {
            "source": source,
            "url": args.repo_url,
            "commit": read(out / "package-commit.txt"),
            "deviation": source.startswith("local-fallback") or source.startswith("local-direct"),
        },
        "phases": list(phases.values()),
        "health": {"services": services, "checks": checks},
        "failures": failures,
        "extra": {
            "worker_loop": health_src.get("worker", {}),
            "image_tests": {k: health_src.get("image_tests", {}).get(k) for k in ("ok", "tests", "exit_code")},
            "teardown": health_src.get("teardown", {}),
        },
        "operator": "DevOps-Agent",
        "limitations": [
            "演练环境为本机全新导入的 WSL2 发行版，内核与比赛指定服务器不同；本证据不冒充比赛指定服务器实测",
            "容器内未配置平台凭据，未连接飞书/钉钉，平台收发不在本次演练范围",
            "应用数据仍为 api-data 卷中的 SQLite；MySQL/Redis 随包启动并通过健康检查，应用尚未接入",
        ],
    }
    target = out / "drill.json"
    target.write_text(json.dumps(drill, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"drill.json written: {target} (failures={len(failures)}, services={len(services)}, checks={len(checks)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())