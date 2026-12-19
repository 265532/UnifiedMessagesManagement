"""数据库连接封装：同一套调用接口支持 SQLite 与 MySQL。

- 离线单测、演示入口（demo_serve）继续使用 SQLite（默认 ``:memory:`` 或临时文件）；
- 实时运行入口（serve / worker）与 docker-compose 部署使用 MySQL；
- 调用方仍使用 ``conn.execute(sql, params)``、``conn.commit()``、``conn.close()``，
  占位符统一写 ``?``，MySQL 下由此处转换为 ``%s``；查询结果统一返回可按列名或
  下标取值的 ``Row``。
"""

from __future__ import annotations

import os
import sqlite3
from urllib.parse import quote_plus, unquote, urlparse

__all__ = [
    "Database",
    "IntegrityError",
    "OperationalError",
    "Row",
    "parse_mysql_url",
    "resolve_database_url",
]


class IntegrityError(Exception):
    """唯一约束冲突（SQLite / MySQL 统一异常）。"""


class OperationalError(Exception):
    """数据库连接或运行期异常（SQLite / MySQL 统一异常）。"""


class Row(dict):
    """查询结果行：既支持 ``row["id"]``，也支持 ``row[0]``。"""

    def __getitem__(self, key):
        if isinstance(key, int):
            return list(self.values())[key]
        return super().__getitem__(key)


def _wrap(cursor) -> "Cursor":
    """把底层游标结果缓冲为统一游标对象，避免底层游标关闭后失效。"""
    description = cursor.description
    rowcount = cursor.rowcount
    lastrowid = getattr(cursor, "lastrowid", None)
    rows = []
    if description:
        columns = [item[0] for item in description]
        rows = [Row(zip(columns, item)) for item in cursor.fetchall()]
    return Cursor(rows, rowcount, lastrowid)


class Cursor:
    """统一游标：fetchone / fetchall 返回 Row 或 None。"""

    def __init__(self, rows, rowcount=-1, lastrowid=None):
        self._rows = rows
        self._index = 0
        self.rowcount = rowcount
        self.lastrowid = lastrowid

    def fetchone(self):
        if self._index >= len(self._rows):
            return None
        row = self._rows[self._index]
        self._index += 1
        return row

    def fetchall(self):
        rest = self._rows[self._index:]
        self._index = len(self._rows)
        return rest

    def __iter__(self):
        return iter(self._rows)


def parse_mysql_url(url: str) -> dict:
    """解析 ``mysql://user:password@host:port/database``（兼容 mysql+pymysql://）。"""
    normalized = url.strip()
    if normalized.startswith("mysql+pymysql://"):
        normalized = "mysql://" + normalized[len("mysql+pymysql://"):]
    if not normalized.startswith("mysql://"):
        raise ValueError("数据库 URL 必须以 mysql:// 或 mysql+pymysql:// 开头")
    parsed = urlparse(normalized)
    if not parsed.hostname or not parsed.path.lstrip("/") or not parsed.username:
        raise ValueError("MySQL URL 需包含用户、主机与数据库名")
    return {
        "host": parsed.hostname,
        "port": parsed.port or 3306,
        "user": unquote(parsed.username),
        "password": unquote(parsed.password or ""),
        "database": unquote(parsed.path.lstrip("/")),
        "charset": "utf8mb4",
    }


def resolve_database_url(explicit: str | None = None, env=None) -> str | None:
    """按显式参数 > UM_DATABASE_URL > UM_DB_BACKEND=mysql + MYSQL_* 解析 MySQL 地址。

    返回 None 表示继续使用 SQLite 文件（离线单测、演示入口与未配置数据库的本机开发）。
    """
    environment = os.environ if env is None else env
    if explicit:
        return explicit.strip()
    url = (environment.get("UM_DATABASE_URL") or "").strip()
    if url:
        return url
    backend = (environment.get("UM_DB_BACKEND") or "").strip().lower()
    if backend != "mysql":
        return None
    database = (environment.get("MYSQL_DATABASE") or "").strip()
    user = (environment.get("MYSQL_USER") or "").strip()
    if not database or not user:
        raise ValueError("UM_DB_BACKEND=mysql 需要同时设置 MYSQL_DATABASE 与 MYSQL_USER")
    host = (environment.get("MYSQL_HOST") or "127.0.0.1").strip()
    port = (environment.get("MYSQL_PORT") or "3306").strip()
    password = environment.get("MYSQL_PASSWORD") or ""
    return (
        f"mysql://{quote_plus(user)}:{quote_plus(password)}@{host}:{port}/"
        f"{quote_plus(database)}?charset=utf8mb4"
    )


def _translate_placeholders(sql: str) -> str:
    return sql.replace("?", "%s")


class Database:
    """SQLite / MySQL 统一连接。

    MySQL 连接开启 autocommit：API 与 worker 是独立进程，读操作后不会停留在旧快照；
    状态推进仍由单条乐观锁 UPDATE（``WHERE status=? AND version=?``）保证原子性。
    """

    def __init__(self, path: str = ":memory:", database_url: str | None = None):
        self.database_url = database_url
        self.is_mysql = bool(database_url)
        self._config = parse_mysql_url(database_url) if database_url else None
        if self.is_mysql:
            self._conn = self._connect_mysql()
        else:
            self._conn = sqlite3.connect(path, check_same_thread=False)

    def _connect_mysql(self):
        try:
            import pymysql
        except ImportError as exc:  # pragma: no cover - 依赖缺失时给出可操作提示
            raise OperationalError(
                "使用 MySQL 需要安装 PyMySQL：python -m pip install -r deploy/requirements.txt"
            ) from exc
        try:
            return pymysql.connect(
                **self._config,
                autocommit=True,
                connect_timeout=5,
                read_timeout=30,
                write_timeout=30,
            )
        except pymysql.err.MySQLError as exc:
            raise OperationalError(f"MySQL 连接失败: {exc}") from exc

    def execute(self, sql: str, params=()):
        params = tuple(params or ())
        if self.is_mysql:
            return self._execute_mysql(sql, params)
        try:
            cursor = self._conn.execute(sql, params)
        except sqlite3.IntegrityError as exc:
            raise IntegrityError(str(exc)) from exc
        except sqlite3.OperationalError as exc:
            raise OperationalError(str(exc)) from exc
        wrapped = _wrap(cursor)
        cursor.close()
        return wrapped

    def _execute_mysql(self, sql: str, params):
        import pymysql

        translated = _translate_placeholders(sql)
        for attempt in (0, 1):
            cursor = None
            try:
                if attempt:
                    self._conn = self._connect_mysql()
                cursor = self._conn.cursor()
                cursor.execute(translated, params)
                return _wrap(cursor)
            except pymysql.err.IntegrityError as exc:
                raise IntegrityError(str(exc)) from exc
            except (pymysql.err.OperationalError, pymysql.err.InterfaceError) as exc:
                code = exc.args[0] if exc.args else None
                # 连接被服务端断开（wait_timeout / 重启）时重连并重试一次
                if attempt == 0 and code in (2006, 2013):
                    continue
                raise OperationalError(str(exc)) from exc
            finally:
                if cursor is not None:
                    cursor.close()
        raise OperationalError("MySQL 执行失败")

    def executescript(self, script: str) -> None:
        if self.is_mysql:
            for statement in script.split(";"):
                statement = statement.strip()
                if statement:
                    self.execute(statement)
            return
        try:
            self._conn.executescript(script)
        except sqlite3.IntegrityError as exc:
            raise IntegrityError(str(exc)) from exc
        except sqlite3.OperationalError as exc:
            raise OperationalError(str(exc)) from exc

    def commit(self) -> None:
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()