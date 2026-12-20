"""PROD-16 运行时备份脚本：SQLite 一致性快照 + MySQL 备份/恢复命令生成。

用法：
    python scripts/backup_runtime.py --backend sqlite --source .runtime/unified.sqlite3 --dest backups/umm.sqlite3
    python scripts/backup_runtime.py --backend mysql --database umm --dest backups/umm.sql

口径（如实登记，不冒充已执行的能力）：
- SQLite 分支**真的执行**本地文件备份（``sqlite3.Connection.backup``，WAL 下的一致性快照），
  并输出目标字节数、表清单与恢复命令；不改动源库。
- MySQL 分支**只生成** ``mysqldump`` / ``mysql`` 命令文本，不执行外部命令、不接触凭据；
  口令由运维在环境中通过 ``MYSQL_PWD`` 提供，绝不写进脚本、命令、日志或 JSON 输出。
- 恢复命令是给运维的操作模板，脚本本身不覆盖线上数据库；执行前须人工确认目标与停机窗口。
- 不新增第三方依赖；Windows / Linux 均可跑（SQLite 分支依赖本地文件，MySQL 分支纯文本生成）。
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 3306
DEFAULT_USER = "umm"


class BackupError(ValueError):
    """备份参数或源库不可用。"""


def mysql_dump_command(database: str, output: str, host: str = DEFAULT_HOST,
                       port: int = DEFAULT_PORT, user: str = DEFAULT_USER) -> str:
    """生成 mysqldump 命令；口令只从环境变量读取，不出现在命令里。"""
    return (
        f"mysqldump --host={host} --port={port} --user={user} "
        f"--single-transaction --routines --databases {database} > {output}"
    )


def restore_command(backend: str, destination: str, source: str = "",
                    database: str = "", host: str = DEFAULT_HOST,
                    port: int = DEFAULT_PORT, user: str = DEFAULT_USER) -> str:
    """返回可复制执行的恢复命令模板（不执行）。"""
    if backend == "sqlite":
        target = source or "<运行时 SQLite 数据库路径>"
        return (f'cp -- "{destination}" "{target}"  '
                f'# 恢复前先停止服务；SQLite 以文件副本整体替换')
    if backend == "mysql":
        return f"mysql --host={host} --port={port} --user={user} {database} < {destination}"
    raise BackupError(f"不支持的备份后端: {backend}")


def sqlite_backup(source: str, destination: str) -> dict:
    """用 sqlite3 在线备份 API 复制本地 SQLite 库，返回可复核的备份摘要。"""
    origin = Path(source)
    if not origin.is_file():
        raise BackupError(f"源数据库不存在: {source}")
    target = Path(destination)
    target.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(str(origin))) as src, closing(sqlite3.connect(str(target))) as dst:
        src.backup(dst)
        tables = [row[0] for row in dst.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
        ).fetchall()]
    return {
        "backend": "sqlite",
        "executed": True,
        "source": str(origin),
        "destination": str(target),
        "bytes": target.stat().st_size,
        "tables": tables,
        "restore_command": restore_command("sqlite", str(target), str(origin)),
        "note": "sqlite3.Connection.backup 一致性快照；恢复命令仅为模板，脚本不覆盖源库",
    }


def mysql_backup(database: str, output: str, host: str = DEFAULT_HOST,
                 port: int = DEFAULT_PORT, user: str = DEFAULT_USER) -> dict:
    """只生成 MySQL 备份与恢复命令，不执行、不读取任何口令。"""
    if not database:
        raise BackupError("MySQL 备份需要 --database")
    return {
        "backend": "mysql",
        "executed": False,
        "source": database,
        "destination": output,
        "command": mysql_dump_command(database, output, host, port, user),
        "restore_command": restore_command("mysql", output, database=database,
                                           host=host, port=port, user=user),
        "note": "命令文本仅供参考，脚本未执行 mysqldump；口令由运维通过环境变量提供，不写入文件",
    }


def build_plan(backend: str, source: str, destination: str, database: str = "",
               host: str = DEFAULT_HOST, port: int = DEFAULT_PORT,
               user: str = DEFAULT_USER, dry_run: bool = False) -> dict:
    """统一入口：SQLite 可实备（dry_run 时只给计划），MySQL 永远只给命令。"""
    if backend == "mysql":
        return mysql_backup(database, destination, host, port, user)
    if backend != "sqlite":
        raise BackupError(f"不支持的备份后端: {backend}")
    if dry_run:
        return {
            "backend": "sqlite",
            "executed": False,
            "source": source,
            "destination": destination,
            "restore_command": restore_command("sqlite", destination, source),
            "note": "dry-run：未写任何文件",
        }
    return sqlite_backup(source, destination)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="运行时数据库备份与恢复命令（PROD-16）")
    parser.add_argument("--backend", choices=("sqlite", "mysql"), default="sqlite")
    parser.add_argument("--source", default="", help="SQLite 源库路径")
    parser.add_argument("--dest", required=True, help="备份输出路径")
    parser.add_argument("--database", default="", help="MySQL 库名")
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--user", default=DEFAULT_USER)
    parser.add_argument("--dry-run", action="store_true", help="只输出计划，不写文件")
    args = parser.parse_args(argv)
    try:
        plan = build_plan(args.backend, args.source, args.dest, database=args.database,
                          host=args.host, port=args.port, user=args.user, dry_run=args.dry_run)
    except BackupError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(plan, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
