"""PROD-16 导出、备份与数据保留回归：CSV 三种导出、脚本备份/恢复命令、留存清理与审计。

全部离线用例：内存库 + 临时目录 + TestClient + Mock 装配，不连接真实平台、
不向真实用户发送消息、不执行外部数据库命令（MySQL 分支只生成命令）。
关键口径（DoD / ADR-0007）：
- 消息 / 待办 / 统计导出 CSV；内部备注 note 不进导出文件；
- scripts/backup_runtime.py 备份 SQLite/MySQL 并给出恢复命令；
- 保留天数可配置，清理只删超期归档消息（confirmed / dead）且留审计；
- 契约增量与前端接线按 ADR-0007 登记，不新增契约外路由。
"""

import csv
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.core import schema  # noqa: E402
from src.runtime.repo import RuntimeRepo  # noqa: E402
from src.runtime.export import (  # noqa: E402
    EXPORT_KINDS,
    MAX_EXPORT_ROWS,
    MESSAGE_COLUMNS,
    STATS_COLUMNS,
    TODO_COLUMNS,
    ExportError,
    csv_safe,
    export_csv,
    export_file_name,
    message_rows,
    render_csv,
    stats_rows,
    todo_rows,
)
from src.runtime.retention import (  # noqa: E402
    ARCHIVE_STATUSES,
    DEFAULT_RETENTION_DAYS,
    LINKED_TABLES,
    MAX_RETENTION_DAYS,
    MIN_RETENTION_DAYS,
    RetentionError,
    RetentionStore,
    cutoff_date,
    existing_linked_tables,
    is_expired_archive,
    parse_days,
)

try:
    from fastapi.testclient import TestClient
except ImportError:
    TestClient = None

HAS_WEB_FRAMEWORK = TestClient is not None
ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "contracts" / "openapi.json"
APP_PY = ROOT / "src" / "runtime" / "app.py"
CLIENT = ROOT / "web" / "src" / "api" / "client.js"
CENTER_JS = ROOT / "web" / "src" / "settings" / "center.js"
SETTINGS_VUE = ROOT / "web" / "src" / "components" / "SettingsCenter.vue"
EXPORT_MODULE = ROOT / "src" / "runtime" / "export.py"
RETENTION_MODULE = ROOT / "src" / "runtime" / "retention.py"
BACKUP_SCRIPT = ROOT / "scripts" / "backup_runtime.py"
ADMIN_USER = "p16-admin"
ADMIN_PASSWORD = "admin-pass-16"

_spec = importlib.util.spec_from_file_location("backup_runtime_probe", BACKUP_SCRIPT)
backup = importlib.util.module_from_spec(_spec)
assert _spec.loader is not None
_spec.loader.exec_module(backup)


def read(path):
    return path.read_text(encoding="utf-8")


def _insert(repo, event_id, platform="dingtalk", occurred_at=None, text=None):
    payload = schema.sample_inbound(platform, event_id)
    if occurred_at:
        payload["occurred_at"] = occurred_at
    if text is not None:
        payload["content"] = {"text": text}
        payload["sender"]["display_name"] = text
    mid = repo.store.insert_inbound(payload)["message_id"]
    repo.store.update_status(mid, "received", "stored", 0, "ingest", "测试入库")
    return mid


def _advance(repo, mid, *targets):
    message = repo.get_message(mid)
    for target in targets:
        message = repo.store.update_status(
            mid, message["status"], target, message["version"], "test", "测试推进"
        )
    return message


def _archive(repo, mid):
    return _advance(repo, mid, "displayed", "processed", "replying", "replied", "confirmed")


def _csv(text):
    return list(csv.reader(io.StringIO(text)))


class CsvUnitTests(unittest.TestCase):
    def test_csv_safe_neutralizes_formula_injection(self):
        for risky in ("=1+1", "+SUM(A1)", "-2+3", "@SUM(1)", "\tcmd", "\rbad"):
            with self.subTest(risky=risky):
                self.assertTrue(csv_safe(risky).startswith("'"))
        self.assertEqual(csv_safe("普通文本"), "普通文本")
        self.assertEqual(csv_safe(None), "")
        self.assertEqual(csv_safe(0), "0")

    def test_render_csv_has_header_and_lf_without_bom(self):
        text = render_csv(["a", "b"], [{"a": "x", "b": "y"}, {"a": "z"}])
        self.assertEqual(_csv(text), [["a", "b"], ["x", "y"], ["z", ""]])
        self.assertNotIn("\r\n", text)
        self.assertFalse(text.startswith("\ufeff"), "不写 BOM，避免污染表头")

    def test_render_csv_quotes_newlines_and_commas(self):
        text = render_csv(["a"], [{"a": '含,逗号\n换行"引号'}])
        self.assertEqual(_csv(text)[1][0], '含,逗号\n换行"引号')

    def test_export_kinds_and_columns_are_frozen(self):
        self.assertEqual(EXPORT_KINDS, ("messages", "todos", "stats"))
        self.assertIn("message_id", MESSAGE_COLUMNS)
        self.assertIn("occurred_at", MESSAGE_COLUMNS)
        self.assertIn("due_at", TODO_COLUMNS)
        self.assertNotIn("note", TODO_COLUMNS, "内部备注不得进导出文件")
        self.assertEqual(STATS_COLUMNS, ("section", "key", "value"))

    def test_export_file_name_is_kinded_and_dated(self):
        name = export_file_name("todos", datetime(2026, 12, 20, tzinfo=timezone.utc))
        self.assertEqual(name, "umm-todos-20261220.csv")
        with self.assertRaises(ExportError):
            export_file_name("secrets")

    def test_max_export_rows_is_a_real_guard(self):
        self.assertGreaterEqual(MAX_EXPORT_ROWS, 1000)
        repo = RuntimeRepo(":memory:")
        self.addCleanup(repo.store.close)
        _insert(repo, "evt-p16-guard")
        with self.assertRaises(ExportError):
            message_rows(repo, max_rows=0)


class ExportServiceTests(unittest.TestCase):
    def setUp(self):
        self.repo = RuntimeRepo(":memory:")
        self.addCleanup(self.repo.store.close)
        self.mid = _insert(self.repo, "evt-p16-a", text="=SUM(1+1)")

    def test_message_rows_reuse_server_query_and_carry_flatten_fields(self):
        rows = message_rows(self.repo)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["message_id"], self.mid)
        self.assertEqual(rows[0]["status"], "stored")
        self.assertEqual(rows[0]["sender_name"], "=SUM(1+1)")

    def test_messages_csv_round_trip_and_injection_neutralized(self):
        rows = _csv(export_csv("messages", self.repo))
        self.assertEqual(rows[0], list(MESSAGE_COLUMNS))
        line = rows[1]
        self.assertEqual(int(line[MESSAGE_COLUMNS.index("message_id")]), self.mid)
        self.assertTrue(line[MESSAGE_COLUMNS.index("sender_name")].startswith("'"),
                        "CSV 公式注入必须被中和")

    def test_messages_csv_never_writes_passwords_or_credentials(self):
        text = export_csv("messages", self.repo)
        for token in (ADMIN_PASSWORD, "api_key", "AppSecret", "password"):
            self.assertNotIn(token, text)

    def test_todo_rows_decorated_but_without_internal_note(self):
        self.repo.todo_ext.apply(self.mid, {"note": "内部备注禁止外发", "assignee": "duty"}, "tester")
        rows = todo_rows(self.repo)
        self.assertTrue(rows)
        self.assertEqual(rows[0]["assignee"], "duty")
        self.assertNotIn("note", rows[0])
        text = export_csv("todos", self.repo)
        self.assertNotIn("内部备注禁止外发", text)
        self.assertEqual(_csv(text)[0], list(TODO_COLUMNS))

    def test_stats_rows_cover_summary_and_dimensions(self):
        _archive(self.repo, self.mid)
        rows = stats_rows(self.repo)
        sections = {row["section"] for row in rows}
        self.assertTrue({"summary", "by_platform", "by_status"} <= sections)
        self.assertIn({"section": "summary", "key": "total", "value": "1"},
                      [{k: str(v) for k, v in row.items()} for row in rows])
        self.assertEqual(_csv(export_csv("stats", self.repo))[0], list(STATS_COLUMNS))

    def test_unknown_export_kind_is_rejected(self):
        with self.assertRaises(ExportError):
            export_csv("secrets", self.repo)

    def test_export_does_not_change_message_status_or_version(self):
        before = self.repo.get_message(self.mid)
        export_csv("messages", self.repo)
        export_csv("todos", self.repo)
        export_csv("stats", self.repo)
        after = self.repo.get_message(self.mid)
        self.assertEqual((after["status"], after["version"]), (before["status"], before["version"]))


class RetentionUnitTests(unittest.TestCase):
    def test_parse_days_accepts_only_integer_in_range(self):
        self.assertEqual(parse_days(30), 30)
        self.assertEqual(parse_days("45"), 45)
        for bad in (0, -1, MAX_RETENTION_DAYS + 1, 1.5, True, "abc", None, "", "1e3"):
            with self.subTest(bad=bad):
                with self.assertRaises(RetentionError):
                    parse_days(bad)
        self.assertEqual(MIN_RETENTION_DAYS, 1)
        self.assertEqual(DEFAULT_RETENTION_DAYS, 90)

    def test_cutoff_date_is_utc_day_minus_days(self):
        now = datetime(2026, 12, 20, 3, 0, tzinfo=timezone.utc)
        self.assertEqual(cutoff_date(now, 90), "2026-09-21")
        self.assertEqual(cutoff_date(now, 1), "2026-12-19")

    def test_archive_statuses_match_frontend_archive_view(self):
        self.assertEqual(ARCHIVE_STATUSES, ("confirmed", "dead"))
        filter_js = read(ROOT / "web" / "src" / "archive" / "filter.js")
        self.assertIn('"confirmed"', filter_js)
        self.assertIn('"dead"', filter_js)

    def test_is_expired_archive_only_for_old_terminal_messages(self):
        cutoff = "2026-12-01"
        self.assertTrue(is_expired_archive("confirmed", "2026-11-30T23:59:00+08:00", cutoff))
        self.assertTrue(is_expired_archive("dead", "2026-11-01T00:00:00Z", cutoff))
        self.assertFalse(is_expired_archive("confirmed", "2026-12-01T00:00:00Z", cutoff))
        self.assertFalse(is_expired_archive("stored", "2026-01-01T00:00:00Z", cutoff))
        self.assertFalse(is_expired_archive("send_failed", "2026-01-01T00:00:00Z", cutoff))
        self.assertFalse(is_expired_archive("confirmed", None, cutoff))
        self.assertFalse(is_expired_archive("confirmed", "bad-date", cutoff))

    def test_linked_tables_cover_all_message_scoped_side_tables(self):
        names = {name for name, _column in LINKED_TABLES}
        self.assertTrue({"message_status_history", "outbox_events", "feedback_events",
                         "reply_contexts", "todo_extensions", "message_ignores",
                         "attachments"} <= names)
        self.assertTrue(all(column == "message_id" for _name, column in LINKED_TABLES))

    def test_existing_linked_tables_only_reports_real_tables(self):
        repo = RuntimeRepo(":memory:")
        self.addCleanup(repo.store.close)
        names = {name for name, _column in existing_linked_tables(repo.store.conn)}
        self.assertTrue({"message_status_history", "outbox_events", "feedback_events",
                         "todo_extensions"} <= names)
        self.assertNotIn("not_a_real_table", names)
        self.assertNotIn("attachments", names, "未装配的侧表不应被报告为存在")


class RetentionStoreTests(unittest.TestCase):
    def setUp(self):
        self.repo = RuntimeRepo(":memory:")
        self.addCleanup(self.repo.store.close)
        self.store = RetentionStore(self.repo.store.conn, lock=self.repo.lock)

    def test_default_config_comes_from_default_without_writing(self):
        config = self.store.config()
        self.assertEqual(config["retention_days"], DEFAULT_RETENTION_DAYS)
        self.assertEqual(config["source"], "default")
        self.assertEqual(config["archive_statuses"], list(ARCHIVE_STATUSES))
        self.assertIsNone(config["updated_at"])

    def test_set_days_is_persisted_with_actor_and_source(self):
        config = self.store.set_days(7, "admin")
        self.assertEqual(config["retention_days"], 7)
        self.assertEqual(config["source"], "config")
        self.assertEqual(config["updated_by"], "admin")
        self.assertIsNotNone(config["updated_at"])
        fresh = RetentionStore(self.repo.store.conn, lock=self.repo.lock).config()
        self.assertEqual((fresh["retention_days"], fresh["source"]), (7, "config"))

    def test_configurable_days_change_candidates(self):
        now = datetime(2026, 12, 20, tzinfo=timezone.utc)
        old = _insert(self.repo, "evt-p16-old",
                      occurred_at=(now - timedelta(days=60)).isoformat())
        _archive(self.repo, old)
        self.assertEqual(self.store.candidates(now=now), [])
        self.store.set_days(30, "admin")
        self.assertEqual(self.store.candidates(now=now), [old])

    def test_candidates_never_include_active_or_recent_or_unknown_time(self):
        now = datetime(2026, 12, 20, tzinfo=timezone.utc)
        self.store.set_days(30, "admin")
        active = _insert(self.repo, "evt-p16-active", occurred_at="2026-01-01T00:00:00+00:00")
        recent = _insert(self.repo, "evt-p16-recent", occurred_at="2026-12-19T00:00:00+00:00")
        _archive(self.repo, recent)
        no_time = _insert(self.repo, "evt-p16-notime")
        payload = self.repo.get_message(no_time)
        payload["occurred_at"] = None
        payload.pop("message_id", None)
        self.repo.store.conn.execute("UPDATE messages SET payload_json=? WHERE id=?",
                                     (json.dumps(payload, ensure_ascii=False), no_time))
        self.repo.store.conn.commit()
        _archive(self.repo, no_time)
        old_archived = _insert(self.repo, "evt-p16-old2", occurred_at="2026-01-01T00:00:00+00:00")
        _archive(self.repo, old_archived)
        self.assertEqual(self.store.candidates(now=now), [old_archived])
        self.assertIn(active, [r["id"] for r in self.repo.store.conn.execute("SELECT id FROM messages").fetchall()])

    def test_purge_removes_only_expired_archive_and_linked_rows(self):
        now = datetime(2026, 12, 20, tzinfo=timezone.utc)
        self.store.set_days(30, "admin")
        expired = _insert(self.repo, "evt-p16-purge-old", occurred_at="2026-01-01T00:00:00+00:00")
        _archive(self.repo, expired)
        active = _insert(self.repo, "evt-p16-purge-active", occurred_at="2026-01-01T00:00:00+00:00")
        result = self.store.purge(now=now)
        self.assertEqual(result["deleted"], 1)
        self.assertEqual(result["message_ids"], [expired])
        self.assertEqual(result["cutoff"], "2026-11-20")
        self.assertEqual(result["retention_days"], 30)
        ids = [r["id"] for r in self.repo.store.conn.execute("SELECT id FROM messages").fetchall()]
        self.assertNotIn(expired, ids)
        self.assertIn(active, ids)
        history = self.repo.store.conn.execute(
            "SELECT COUNT(*) AS n FROM message_status_history WHERE message_id = ?", (expired,)
        ).fetchone()["n"]
        self.assertEqual(int(history), 0, "关联状态历史必须一并清理，避免孤儿行")

    def test_purge_is_idempotent_and_reports_zero_deleted(self):
        self.store.set_days(30, "admin")
        now = datetime(2026, 12, 20, tzinfo=timezone.utc)
        self.assertEqual(self.store.purge(now=now)["deleted"], 0)
        self.assertEqual(self.store.purge(now=now)["deleted"], 0)

    def test_clear_all_resets_config_for_demo_isolation(self):
        self.store.set_days(7, "admin")
        self.assertEqual(self.store.clear_all(), 1)
        self.assertEqual(self.store.config()["source"], "default")


class BackupScriptTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.source = Path(self.tmp.name) / "runtime.sqlite3"
        repo = RuntimeRepo(str(self.source))
        _insert(repo, "evt-p16-backup")
        repo.store.close()
        self.dest = Path(self.tmp.name) / "backups" / "umm.sqlite3"

    def test_sqlite_backup_is_a_real_consistent_copy(self):
        import sqlite3
        from contextlib import closing

        result = backup.sqlite_backup(str(self.source), str(self.dest))
        self.assertTrue(result["executed"])
        self.assertEqual(result["backend"], "sqlite")
        self.assertTrue(self.dest.is_file())
        self.assertGreater(result["bytes"], 0)
        with closing(sqlite3.connect(str(self.dest))) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0], 1)
        self.assertIn("messages", result["tables"])

    def test_sqlite_backup_refuses_missing_source(self):
        with self.assertRaises(backup.BackupError):
            backup.sqlite_backup(str(Path(self.tmp.name) / "missing.db"), str(self.dest))

    def test_restore_command_is_returned_for_both_backends(self):
        sqlite_cmd = backup.restore_command("sqlite", str(self.dest), source=str(self.source))
        self.assertIn(str(self.dest), sqlite_cmd)
        self.assertIn("sqlite", sqlite_cmd.lower())
        mysql_cmd = backup.restore_command("mysql", "dump.sql", database="umm")
        self.assertIn("mysql", mysql_cmd)
        self.assertIn("<", mysql_cmd)

    def test_mysql_plan_generates_commands_without_executing_or_leaking_secrets(self):
        plan = backup.mysql_backup("umm", "dump.sql", host="db.internal", port=3306, user="umm_user")
        self.assertFalse(plan["executed"])
        self.assertIn("mysqldump", plan["command"])
        self.assertIn("db.internal", plan["command"])
        self.assertNotIn("password", plan["command"].lower())
        self.assertNotIn("MYSQL_PWD=", plan["command"], "口令只走环境变量，不写进命令文本")
        self.assertIn("mysql", plan["restore_command"])

    def test_build_plan_dry_run_does_not_touch_disk(self):
        plan = backup.build_plan("sqlite", str(self.source), str(self.dest), dry_run=True)
        self.assertFalse(plan["executed"])
        self.assertFalse(self.dest.exists())
        self.assertIn("restore_command", plan)
        mysql_plan = backup.build_plan("mysql", "", "dump.sql", database="umm", dry_run=True)
        self.assertFalse(mysql_plan["executed"])

    def test_cli_prints_json_plan_with_restore_command(self):
        completed = subprocess.run(
            [sys.executable, str(BACKUP_SCRIPT), "--backend", "sqlite",
             "--source", str(self.source), "--dest", str(self.dest)],
            cwd=str(ROOT), capture_output=True, text=True,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        plan = json.loads(completed.stdout)
        self.assertEqual(plan["backend"], "sqlite")
        self.assertTrue(plan["executed"])
        self.assertTrue(plan["restore_command"])
        self.assertTrue(self.dest.is_file())


@unittest.skipUnless(HAS_WEB_FRAMEWORK, "需要 fastapi.testclient")
class ExportRetentionHttpTests(unittest.TestCase):
    def setUp(self):
        from src.runtime.app import create_app
        from src.runtime.hub import EventHub

        self.repo = RuntimeRepo(":memory:")
        self.addCleanup(self.repo.store.close)
        self.env = patch.dict(os.environ, {
            "UM_ADMIN_USERNAME": ADMIN_USER, "UM_ADMIN_PASSWORD": ADMIN_PASSWORD,
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        self.app = create_app(self.repo, EventHub(), outbox=None, adapters={})
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)
        login = self.client.post("/api/v1/auth/login", json={
            "username": ADMIN_USER, "password": ADMIN_PASSWORD,
        })
        self.assertEqual(login.status_code, 200, login.text)
        self.mid = _insert(self.repo, "evt-p16-http-1", text="导出用消息")

    def _new_client(self, login_as=None):
        client = TestClient(self.app)
        self.addCleanup(client.close)
        if login_as:
            client.post("/api/v1/auth/login", json={
                "username": ADMIN_USER, "password": ADMIN_PASSWORD,
            })
        return client

    def test_export_requires_auth_and_rejects_unknown_kind(self):
        anonymous = self._new_client()
        self.assertEqual(anonymous.get("/api/v1/export/messages").status_code, 401)
        self.assertEqual(self.client.get("/api/v1/export/secrets").status_code, 422)

    def test_all_three_exports_return_csv_with_safe_headers(self):
        for kind in EXPORT_KINDS:
            with self.subTest(kind=kind):
                response = self.client.get(f"/api/v1/export/{kind}")
                self.assertEqual(response.status_code, 200, response.text)
                self.assertIn("text/csv", response.headers["content-type"])
                self.assertIn(f"umm-{kind}-", response.headers["content-disposition"])
                self.assertIn(".csv", response.headers["content-disposition"])
                self.assertEqual(response.headers["x-content-type-options"], "nosniff")
                self.assertEqual(_csv(response.text)[0][0],
                                 {"messages": "message_id", "todos": "message_id",
                                  "stats": "section"}[kind])
                self.assertFalse(response.text.startswith("\ufeff"))

    def test_export_writes_csv_audit_entry(self):
        self.client.get("/api/v1/export/messages")
        response = self.client.get("/api/v1/audit", params={"action": "export.csv"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["total"], 1)
        self.assertEqual(response.json()["items"][0]["object_id"], "messages")
        self.assertEqual(response.json()["items"][0]["actor"], ADMIN_USER)

    def test_retention_get_is_readable_by_logged_in_user(self):
        response = self.client.get("/api/v1/retention")
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["retention_days"], DEFAULT_RETENTION_DAYS)
        self.assertEqual(body["source"], "default")
        self.assertEqual(body["archive_statuses"], list(ARCHIVE_STATUSES))
        self.assertIsInstance(body["purgeable"], int)
        self.assertTrue(body["cutoff"])

    def test_retention_put_validates_days_and_writes_audit(self):
        for bad in (0, -1, MAX_RETENTION_DAYS + 1, "abc", 1.5):
            with self.subTest(bad=bad):
                self.assertEqual(self.client.put("/api/v1/retention",
                                                 json={"retention_days": bad}).status_code, 422)
        ok = self.client.put("/api/v1/retention", json={"retention_days": 30})
        self.assertEqual(ok.status_code, 200, ok.text)
        self.assertEqual(ok.json()["retention_days"], 30)
        self.assertEqual(ok.json()["source"], "config")
        audit = self.client.get("/api/v1/audit", params={"action": "retention.update"}).json()
        self.assertEqual(audit["total"], 1)

    def test_agent_cannot_change_config_or_run_cleanup(self):
        created = self.client.post("/api/v1/users", json={
            "username": "p16-agent", "password": "agent-pass-16",
        })
        self.assertEqual(created.status_code, 201, created.text)
        agent = self._new_client()
        login = agent.post("/api/v1/auth/login", json={
            "username": "p16-agent", "password": "agent-pass-16",
        })
        self.assertEqual(login.status_code, 200, login.text)
        self.assertEqual(agent.get("/api/v1/retention").status_code, 200, "只读配置允许值班员查看")
        self.assertEqual(agent.put("/api/v1/retention", json={"retention_days": 3}).status_code, 403)
        self.assertEqual(agent.post("/api/v1/retention/cleanup").status_code, 403)

    def test_cleanup_only_deletes_expired_archive_and_audits_even_when_empty(self):
        now = datetime.now(timezone.utc)
        old = _insert(self.repo, "evt-p16-http-old",
                      occurred_at=(now - timedelta(days=120)).isoformat())
        _archive(self.repo, old)
        active = _insert(self.repo, "evt-p16-http-active",
                         occurred_at=(now - timedelta(days=120)).isoformat())
        self.client.put("/api/v1/retention", json={"retention_days": 30})
        response = self.client.post("/api/v1/retention/cleanup")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["deleted"], 1)
        self.assertEqual(response.json()["message_ids"], [old])
        ids = [r["id"] for r in self.repo.store.conn.execute("SELECT id FROM messages").fetchall()]
        self.assertNotIn(old, ids)
        self.assertIn(active, ids)
        audit = self.client.get("/api/v1/audit", params={"action": "retention.cleanup"}).json()
        self.assertEqual(audit["total"], 1)
        self.assertEqual(audit["items"][0]["result"], "deleted:1")
        empty = self.client.post("/api/v1/retention/cleanup")
        self.assertEqual(empty.json()["deleted"], 0)
        self.assertEqual(self.client.get("/api/v1/audit",
                                         params={"action": "retention.cleanup"}).json()["total"], 2)

    def test_cleanup_does_not_change_remaining_messages_status(self):
        before = self.repo.get_message(self.mid)
        self.client.post("/api/v1/retention/cleanup")
        after = self.repo.get_message(self.mid)
        self.assertEqual((after["status"], after["version"]), (before["status"], before["version"]))


class ContractAndFrontendTests(unittest.TestCase):
    def test_contract_registers_four_approved_routes(self):
        contract = json.loads(read(CONTRACT))
        paths = contract["paths"]
        for route in ("/api/v1/export/{kind}", "/api/v1/retention", "/api/v1/retention/cleanup"):
            self.assertIn(route, paths)
        self.assertEqual(len(paths), 50, "PROD-16 新增 4 条（27 -> 31），PROD-20 新增 3 条（31 -> 34），PROD-21 新增 4 条（34 -> 38），PROD-23 新增 5 条（38 -> 43），PROD-24 新增 1 条（43 -> 44），PROD-25 新增 6 条（44 -> 50）")
        self.assertIn("get", paths["/api/v1/export/{kind}"])
        self.assertIn("put", paths["/api/v1/retention"])
        self.assertIn("post", paths["/api/v1/retention/cleanup"])

    def test_contract_registers_schemas_and_audit_actions(self):
        contract = json.loads(read(CONTRACT))
        schemas = contract["components"]["schemas"]
        for name in ("RetentionConfig", "RetentionUpdateRequest", "RetentionCleanupResult"):
            self.assertIn(name, schemas)
        actions = schemas["AuditLogEntry"]["properties"]["action"]["enum"]
        for action in ("export.csv", "retention.update", "retention.cleanup"):
            self.assertIn(action, actions)

    def test_audit_module_registers_three_new_actions(self):
        from src.runtime.audit import ACTIONS

        for action in ("export.csv", "retention.update", "retention.cleanup"):
            self.assertIn(action, ACTIONS)
        self.assertEqual(len(ACTIONS), len(set(ACTIONS)))

    def test_client_routes_are_all_in_contract_and_methods_exist(self):
        client = read(CLIENT)
        contract = json.loads(read(CONTRACT))
        import re

        literals = set(re.findall(r"['\"](/api/v1/[^'\"]+)['\"]", client))
        self.assertTrue(literals <= set(contract["paths"]), f"契约外路由: {literals - set(contract['paths'])}")
        for token in ("exportUrl", "retention", "updateRetention", "cleanupRetention",
                      "/api/v1/export/{kind}", "/api/v1/retention/cleanup"):
            self.assertIn(token, client)

    def test_settings_center_exposes_export_and_retention_controls(self):
        vue = read(SETTINGS_VUE)
        for token in ("导出", "保留天数", "立即清理", "exportUrl", "updateRetention", "cleanupRetention"):
            self.assertIn(token, vue)
        center = read(CENTER_JS)
        self.assertIn("EXPORT_OPTIONS", center)
        self.assertIn("validateRetentionDays", center)
        self.assertNotIn("尚未开放在线修改", center, "PROD-16 已开放在线配置，旧只读声明须撤销")

    def test_design_and_backup_files_carry_required_markers(self):
        self.assertIn("csv", read(EXPORT_MODULE))
        self.assertIn("backup", read(BACKUP_SCRIPT))
        self.assertIn("retention", read(APP_PY))
        self.assertTrue((ROOT / "docs" / "design" / "export-backup-retention-design.md").is_file())

    def test_pinned_contract_route_counts_were_updated(self):
        for name in ("test_prod14_batch.py", "test_prod18_notifications.py"):
            text = read(ROOT / "tests" / name)
            self.assertIn('len(contract["paths"]), 50', text)
            self.assertIn("PROD-16", text)
            self.assertIn("PROD-20", text)
            self.assertIn("PROD-21", text)
            self.assertIn("PROD-23", text)
            self.assertIn("PROD-24", text)
            self.assertIn("PROD-25", text)


if __name__ == "__main__":
    unittest.main()
