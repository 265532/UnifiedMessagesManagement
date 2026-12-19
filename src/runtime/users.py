"""PROD-09 多用户与角色（admin / agent）。

与运行时消息同库同连接（SQLite 离线/演示，MySQL 正式运行）；由 ``create_app`` 在启动装配时
用 ``repo.store.conn`` 初始化 ``users`` 表（``CREATE TABLE IF NOT EXISTS``，可重复调用）。

- 口令：只存 SHA-256 摘要（与既有 ``UM_ADMIN_PASSWORD_SHA256`` 同口径），任何列表/详情/
  登录响应都不回显口令或摘要；校验用 ``hmac.compare_digest``。
- 角色：仅 ``admin`` 与 ``agent``。admin 可管理用户与系统配置；agent 可处理日常消息，
  但不能改用户/系统配置（越权由 ``app.py`` 的 ``require_admin`` 返回 403）。
- 引导账号：``UM_ADMIN_*`` 环境变量仍可登录（app.py 在 users 表无同名行时调用
  ``provision_bootstrap_admin`` 落一条 admin 行）。一旦落库，启停、角色与口令都以库内为准：
  改密或停用后旧环境变量口令不再生效。
- 边界：会话本身仍为进程内存（Redis 会话不在本任务范围）；本模块不实现登录限速/CSRF，
  这些边界与 ``auth.py`` 的声明一致，离线单测通过不等于线上认证已被外部渗透验证。
"""

from __future__ import annotations

import hashlib
import hmac
import re
import threading
from datetime import datetime, timezone

from ..core.db import IntegrityError

ROLES = ("admin", "agent")
DEFAULT_ROLE = "agent"
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128
MAX_USERNAME_LENGTH = 32
MAX_DISPLAY_NAME_LENGTH = 64
_USERNAME_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")

# SQLite / MySQL 两套建表语句：同列同语义，时间列沿用 ISO-8601 文本（与运行时既有表一致）。
_SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT NOT NULL UNIQUE,
  display_name TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'agent',
  password_hash TEXT NOT NULL,
  active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
"""

_MYSQL_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  username VARCHAR(64) NOT NULL,
  display_name VARCHAR(128) NOT NULL,
  role VARCHAR(16) NOT NULL DEFAULT 'agent',
  password_hash CHAR(64) NOT NULL,
  active TINYINT(1) NOT NULL DEFAULT 1,
  created_at VARCHAR(40) NOT NULL,
  updated_at VARCHAR(40) NOT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_users_username (username)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
"""

_PUBLIC_COLUMNS = "id, username, display_name, role, active, created_at, updated_at"


class UserError(ValueError):
    """用户参数校验失败（API 映射为 422）。"""


class UserConflict(RuntimeError):
    """用户名已存在（API 映射为 409）。"""


class UserNotFound(KeyError):
    """用户不存在（API 映射为 404）。"""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def hash_password(password: str) -> str:
    """口令摘要：SHA-256 十六进制小写，与 ``UM_ADMIN_PASSWORD_SHA256`` 完全同口径。"""
    return hashlib.sha256(str(password).encode("utf-8")).hexdigest()


class UserStore:
    """运行时 users 表访问层；不持有任何明文口令。"""

    def __init__(self, conn, lock=None):
        self.conn = conn
        self.lock = lock if lock is not None else threading.RLock()
        self._init_schema()

    # --- schema -----------------------------------------------------------
    def _init_schema(self) -> None:
        with self.lock:
            self.conn.executescript(_MYSQL_SCHEMA if self.conn.is_mysql else _SQLITE_SCHEMA)
            self.conn.commit()

    # --- 内部工具 ---------------------------------------------------------
    @staticmethod
    def _public(row) -> dict:
        return {
            "user_id": int(row["id"]),
            "username": row["username"],
            "display_name": row["display_name"],
            "role": row["role"],
            "active": bool(row["active"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def _row(self, user_id):
        return self.conn.execute(
            f"SELECT {_PUBLIC_COLUMNS}, password_hash FROM users WHERE id = ?",
            (int(user_id),),
        ).fetchone()

    def _row_by_username(self, username: str):
        return self.conn.execute(
            f"SELECT {_PUBLIC_COLUMNS}, password_hash FROM users WHERE username = ?",
            (str(username),),
        ).fetchone()

    @staticmethod
    def _validate_username(username: str) -> None:
        if not username or len(username) > MAX_USERNAME_LENGTH:
            raise UserError(f"用户名长度需为 1~{MAX_USERNAME_LENGTH} 个字符")
        if not _USERNAME_PATTERN.fullmatch(username):
            raise UserError("用户名仅允许字母/数字/点/下划线/连字符，且以字母或数字开头")

    @staticmethod
    def _validate_password(password) -> None:
        if not isinstance(password, str) or len(password) < MIN_PASSWORD_LENGTH:
            raise UserError(f"口令长度至少 {MIN_PASSWORD_LENGTH} 位")
        if len(password) > MAX_PASSWORD_LENGTH:
            raise UserError(f"口令长度不能超过 {MAX_PASSWORD_LENGTH} 位")

    @staticmethod
    def _validate_display_name(display_name) -> str:
        value = str(display_name if display_name is not None else "").strip()
        if not value or len(value) > MAX_DISPLAY_NAME_LENGTH:
            raise UserError(f"显示名长度需为 1~{MAX_DISPLAY_NAME_LENGTH} 个字符")
        return value

    def _active_admin_count(self, exclude_id: int | None = None) -> int:
        sql = "SELECT COUNT(*) FROM users WHERE role = 'admin' AND active = 1"
        params: tuple = ()
        if exclude_id is not None:
            sql += " AND id != ?"
            params = (int(exclude_id),)
        return int(self.conn.execute(sql, params).fetchone()[0])

    # --- 查询 -------------------------------------------------------------
    def list_users(self) -> list[dict]:
        with self.lock:
            rows = self.conn.execute(
                f"SELECT {_PUBLIC_COLUMNS} FROM users ORDER BY id"
            ).fetchall()
        return [self._public(row) for row in rows]

    def get_user(self, user_id: int) -> dict | None:
        with self.lock:
            row = self._row(user_id)
        return self._public(row) if row is not None else None

    def get_by_username(self, username: str) -> dict | None:
        """按用户名取公开信息（不含口令摘要）；不存在返回 None。"""
        with self.lock:
            row = self._row_by_username(str(username or "").strip())
        return self._public(row) if row is not None else None

    # --- 认证与引导 -------------------------------------------------------
    def authenticate(self, username, password) -> dict | None:
        """口令校验：仅库内存在的启用账号可登录；失败统一返回 None（不区分原因）。"""
        with self.lock:
            row = self._row_by_username(str(username or ""))
        if row is None or not bool(row["active"]):
            return None
        expected = str(row["password_hash"])
        provided = hash_password(str(password or ""))
        if not hmac.compare_digest(provided, expected):
            return None
        return self._public(row)

    def provision_bootstrap_admin(self, username: str, password_hash: str) -> dict | None:
        """``UM_ADMIN_*`` 引导账号首次登录落库：仅当 users 表不存在同名行时插入 admin。

        已有同名行时返回 None（不覆盖、不绕过库内的停用/改密结果）。
        """
        username = str(username or "").strip()
        self._validate_username(username)
        with self.lock:
            if self._row_by_username(username) is not None:
                return None
            now = _now_iso()
            cursor = self.conn.execute(
                "INSERT INTO users (username, display_name, role, password_hash, active, "
                "created_at, updated_at) VALUES (?, ?, 'admin', ?, 1, ?, ?)",
                (username, username, str(password_hash), now, now),
            )
            self.conn.commit()
            row = self._row(cursor.lastrowid)
        return self._public(row) if row is not None else None

    # --- 管理操作 ---------------------------------------------------------
    def create_user(self, username, password, role: str = DEFAULT_ROLE,
                    display_name: str | None = None) -> dict:
        username = str(username or "").strip()
        self._validate_username(username)
        role = str(role or DEFAULT_ROLE).strip()
        if role not in ROLES:
            raise UserError("role 只能是 admin 或 agent")
        self._validate_password(password)
        display = self._validate_display_name(display_name if display_name not in (None, "") else username)
        now = _now_iso()
        with self.lock:
            try:
                cursor = self.conn.execute(
                    "INSERT INTO users (username, display_name, role, password_hash, active, "
                    "created_at, updated_at) VALUES (?, ?, ?, ?, 1, ?, ?)",
                    (username, display, role, hash_password(password), now, now),
                )
                self.conn.commit()
            except IntegrityError as exc:
                raise UserConflict(f"用户名已存在: {username}") from exc
            row = self._row(cursor.lastrowid)
        return self._public(row)

    def update_user(self, user_id: int, *, role: str | None = None, active: bool | None = None,
                    password: str | None = None, display_name: str | None = None) -> dict:
        """更新显示名/角色/启停/口令；任何一项变化都写 updated_at，last-admin 保护生效。"""
        with self.lock:
            row = self._row(user_id)
            if row is None:
                raise UserNotFound(f"用户不存在: {user_id}")
            assignments: list[str] = []
            params: list = []
            if display_name is not None:
                assignments.append("display_name = ?")
                params.append(self._validate_display_name(display_name))
            if role is not None:
                role = str(role)
                if role not in ROLES:
                    raise UserError("role 只能是 admin 或 agent")
                assignments.append("role = ?")
                params.append(role)
            if active is not None:
                if not isinstance(active, bool):
                    raise UserError("active 必须是布尔值")
                assignments.append("active = ?")
                params.append(1 if active else 0)
            if password is not None:
                self._validate_password(password)
                assignments.append("password_hash = ?")
                params.append(hash_password(password))
            if not assignments:
                raise UserError("至少提供一个可更新字段: display_name / role / active / password")

            new_role = role if role is not None else row["role"]
            new_active = active if active is not None else bool(row["active"])
            was_active_admin = row["role"] == "admin" and bool(row["active"])
            if was_active_admin and (new_role != "admin" or not new_active):
                if self._active_admin_count(exclude_id=user_id) == 0:
                    raise UserError("不能停用或降级最后一个可用管理员")

            self.conn.execute(
                f"UPDATE users SET {', '.join(assignments)}, updated_at = ? WHERE id = ?",
                params + [_now_iso(), int(user_id)],
            )
            self.conn.commit()
            updated = self._row(user_id)
        return self._public(updated)


__all__ = [
    "DEFAULT_ROLE", "MIN_PASSWORD_LENGTH", "ROLES", "UserConflict", "UserError",
    "UserNotFound", "UserStore", "hash_password",
]
