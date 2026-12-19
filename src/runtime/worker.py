"""后台工作进程（compose 的 worker 服务）：周期执行回执超时补偿。

职责有意收窄，原因如下：
- 只扫描 ``replied``：超过回执时限仍未确认的消息先经 PROD-01 只读回执查询通道
  尝试平台证据驱动 confirmed；查询不可用/失败/无权限时降级登记 ``receipt_timeout``，
  在失败列表中保持可见，不伪造回执。
- 不碰 ``replying``：发送线程运行在 API 进程内，两个进程之间没有共享锁。工作进程若在
  发送进行期间把 ``replying`` 改成 ``send_failed``，会与稍后返回的发送结果冲突。
  进程崩溃遗留的 ``replying`` 由 API 启动时的 ``recover_interrupted`` 处理。
- 与 API 共用同一个数据库（MySQL，compose 中两个服务各自连接 mysql 服务；本机未配置
  数据库时回退 SQLite 文件）。API 进程内的事件推送不会包含本进程写入的记录，
  前端按 cursor 轮询时补拉。

边界：本模块只做只读回执查询（PROD-01），不做任何平台发送；凭据仅用于查询鉴权，
缺凭据的平台查询通道缺席并降级为超时登记。
"""

from __future__ import annotations

import argparse
import logging
import signal
import sqlite3
import threading
import time
from pathlib import Path

from ..core.db import OperationalError as DatabaseOperationalError, resolve_database_url
from .credentials import load_credentials
from .heartbeat import heartbeat_path, read_worker_heartbeat, write_heartbeat
from .receipt_query import make_query
from .repo import RuntimeRepo
from .serve import build_adapters

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB = str(ROOT / ".runtime" / "unified.sqlite3")
COMPENSATED_STATUSES = ("replied",)
logger = logging.getLogger("runtime.worker")


def run_once(repo: RuntimeRepo, now=None) -> dict:
    """执行一轮回执超时补偿，只处理 ``replied``；返回补偿报告。"""
    with repo.lock:
        return repo.feedback.compensate_timeout(now=now, statuses=COMPENSATED_STATUSES)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="统一消息后台工作进程（回执超时补偿）")
    parser.add_argument("--db", default=DEFAULT_DB, help="未配置 MySQL 时使用的 SQLite 文件")
    parser.add_argument("--database-url", default=None, help="MySQL 连接地址；缺省读 UM_DATABASE_URL / UM_DB_BACKEND")
    parser.add_argument("--interval", type=float, default=15.0, help="两轮补偿之间的间隔秒数")
    parser.add_argument("--once", action="store_true", help="只执行一轮后退出")
    parser.add_argument("--heartbeat-file", default=None,
                        help="PROD-07 心跳文件；缺省读 UM_WORKER_HEARTBEAT_FILE 或 .runtime/worker-heartbeat.json")
    args = parser.parse_args(argv)

    if args.interval <= 0:
        parser.error("--interval 必须大于 0")
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    database_url = resolve_database_url(args.database_url)
    if database_url:
        repo = RuntimeRepo(database_url=database_url)
        logger.info("数据库后端: mysql")
    else:
        Path(args.db).parent.mkdir(parents=True, exist_ok=True)
        repo = RuntimeRepo(args.db)
        logger.info("数据库后端: sqlite (%s)", args.db)
    adapters = build_adapters(load_credentials())
    repo.feedback.query = make_query(repo, adapters)
    logger.info("回执查询通道装配: platforms=%s", ",".join(sorted(adapters)) or "none（降级为超时登记）")

    stopping = threading.Event()
    heartbeat_file = args.heartbeat_file or heartbeat_path()

    def _stop(_signum, _frame):
        stopping.set()

    for name in ("SIGTERM", "SIGINT"):
        handler = getattr(signal, name, None)
        if handler is not None:
            signal.signal(handler, _stop)

    while not stopping.is_set():
        started = time.monotonic()
        try:
            report = run_once(repo)
        except (sqlite3.OperationalError, DatabaseOperationalError) as exc:
            # 数据库暂时不可用（忙碌/断连）时放弃本轮，下一轮再试，不让工作进程退出
            logger.warning("本轮补偿跳过（数据库忙）: %s", exc)
        else:
            logger.info(
                "补偿完成: receipt_timeouts=%d confirmed=%d",
                len(report["receipt_timeouts"]),
                len(report["confirmed"]),
            )
        # PROD-07：无论本轮补偿是否因数据库忙跳过，都写心跳证明进程仍在推进。
        write_heartbeat(heartbeat_file)
        if args.once:
            break
        stopping.wait(max(1.0, args.interval - (time.monotonic() - started)))
    repo.store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
