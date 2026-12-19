"""PROD-07：worker 心跳文件读写（轻量模块，不依赖平台 SDK）。

worker 每轮补偿后写 ``.runtime/worker-heartbeat.json``；API 的 /api/v1/health 读取
心跳年龄，如实报告 ok / stale / absent（无 worker 的部署报告 absent，不谎称 ok）。
compose 的 worker healthcheck 也据此文件判断进程是否仍在推进。
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_HEARTBEAT_FILE = str(ROOT / ".runtime" / "worker-heartbeat.json")
HEARTBEAT_MAX_AGE = 90.0


def heartbeat_path() -> str:
    return os.environ.get("UM_WORKER_HEARTBEAT_FILE", DEFAULT_HEARTBEAT_FILE)


def write_heartbeat(path, now: float | None = None, extra: dict | None = None) -> dict:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"ts": time.time() if now is None else float(now), "pid": os.getpid()}
    if extra:
        payload.update(extra)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return payload


def read_worker_heartbeat(path, now: float | None = None,
                          max_age: float = HEARTBEAT_MAX_AGE) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        ts = float(data.get("ts") or 0)
    except (OSError, ValueError, TypeError):
        return {"status": "absent", "age_seconds": None}
    age = (time.time() if now is None else float(now)) - ts
    return {"status": "ok" if age <= max_age else "stale", "age_seconds": round(age, 1)}