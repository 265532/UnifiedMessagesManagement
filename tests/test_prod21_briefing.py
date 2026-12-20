"""PROD-21 交班简报 / 值班日报离线单测。

覆盖：时间窗校验与默认窗口、窗口内 8 项统计（新增/已办结/待处理/失败/超时/待回执/完成率/首响与办结时长）、
高频分类、links 回链、AI 摘要成功与四类降级（退纯数据版）、快照落库与历史、复制 Markdown / 导出 CSV、
人工交班确认（只记边界不改消息）、只读快照、五条 ADR-0009 路由认证与 HTTP 流程、契约与前端接线。

口径：离线单测 + Mock 供应商；不是真实模型/真实平台实测。
"""

import csv
import io
import json
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.core import schema  # noqa: E402
from src.runtime.ai import AiService  # noqa: E402
from src.runtime.ai.registry import Registry  # noqa: E402
from src.runtime.auth import is_protected_path  # noqa: E402
from src.runtime.briefing import (  # noqa: E402
    BriefingError,
    BriefingNotFound,
    BriefingService,
    build_counts,
    clear_briefings,
    export_briefing_file,
    normalize_window,
    render_csv,
    render_markdown,
)
from src.runtime.repo import RuntimeRepo  # noqa: E402

try:
    from fastapi.testclient import TestClient
except ImportError:  # pragma: no cover
    TestClient = None

HAS_WEB_FRAMEWORK = TestClient is not None
ROOT = Path(__file__).resolve().parents[1]
UTC = timezone.utc


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)


def iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class BriefingFixture(unittest.TestCase):
    """窗口 [2026-12-20T02:00:00Z, 2026-12-20T10:00:00Z] 内的 5 条消息 + 窗外 2 条。"""

    WINDOW_START = ts("2026-12-20T02:00:00Z")
    WINDOW_END = ts("2026-12-20T10:00:00Z")

    def setUp(self):
        self.repo = RuntimeRepo(":memory:")
        self.addCleanup(self.repo.store.close)
        self.seq = 0
        self.ids = {}
        # A：财务报销，已办结（首响 5 分钟、办结 20 分钟）
        self.ids["A"] = self.seed("报销单发票校验失败，请尽快处理", "2026-12-20T03:00:00Z", "confirmed",
                                  histories=[("replying", "2026-12-20T03:05:00Z"), ("confirmed", "2026-12-20T03:20:00Z")])
        # B：账号权限，待回执 + 回执超时（首响 10 分钟）
        self.ids["B"] = self.seed("新同事账号权限还没有开通", "2026-12-20T04:00:00Z", "replied",
                                  histories=[("replying", "2026-12-20T04:10:00Z")])
        self.add_timeout(self.ids["B"], "2026-12-20T04:40:00Z")
        # C：故障报修，待处理
        self.ids["C"] = self.seed("三楼打印机报错，错误码 0x80070005", "2026-12-20T05:00:00Z", "stored")
        # D：客户咨询，发送失败
        self.ids["D"] = self.seed("客户咨询合同报价与演示安排", "2026-12-20T06:00:00Z", "send_failed")
        # E：其他，重试耗尽
        self.ids["E"] = self.seed("下午的例会改到三点", "2026-12-20T06:30:00Z", "dead")
        # F：窗外（之前），已确认
        self.ids["F"] = self.seed("更早的消息，不该进入本班次窗口", "2026-12-20T01:00:00Z", "confirmed")
        # G：窗外（之后）
        self.ids["G"] = self.seed("更晚的消息，不该进入本班次窗口", "2026-12-20T11:00:00Z", "stored")

    def seed(self, text, occurred, status, histories=None, platform="dingtalk"):
        self.seq += 1
        payload = schema.sample_inbound(platform, f"evt-p21-{self.seq}")
        payload["content"]["text"] = text
        payload["occurred_at"] = occurred
        mid = self.repo.store.insert_inbound(payload)["message_id"]
        self.repo.store.conn.execute("UPDATE messages SET status = ? WHERE id = ?", (status, mid))
        for target, when in (histories or []):
            self.repo.store.conn.execute(
                "INSERT INTO message_status_history (message_id, from_status, to_status, reason, actor, occurred_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (mid, "stored", target, "test", "tester", when),
            )
        self.repo.store.conn.commit()
        return mid

    def add_timeout(self, message_id, created_at):
        self.repo.store.conn.execute(
            "INSERT INTO feedback_events (message_id, kind, status, payload_json, created_at) VALUES (?, ?, ?, ?, ?)",
            (message_id, "receipt_timeout", "replied", "{}", created_at),
        )
        self.repo.store.conn.commit()

    def service(self, client=None, registry=None):
        registry = registry if registry is not None else Registry(env={})
        ai = AiService(self.repo, registry, client=client)
        return BriefingService(self.repo, ai), registry

    def generate(self, **kwargs):
        service, registry = self.service()
        return service.generate(actor="duty-admin", window_start=iso(self.WINDOW_START),
                                window_end=iso(self.WINDOW_END), label="早班 08:00–16:00", **kwargs)


class WindowTests(unittest.TestCase):
    def test_default_window_is_last_eight_hours(self):
        now = ts("2026-12-20T10:00:00Z")
        start, end, label = normalize_window(now=now)
        self.assertEqual(end, now)
        self.assertEqual(start, now - timedelta(hours=8))
        self.assertEqual(label, "最近 8 小时")

    def test_explicit_window_and_label(self):
        start, end, label = normalize_window("2026-12-20T02:00:00Z", "2026-12-20T10:00:00Z", " 早班 ")
        self.assertEqual(start, ts("2026-12-20T02:00:00Z"))
        self.assertEqual(end, ts("2026-12-20T10:00:00Z"))
        self.assertEqual(label, "早班")
        _, _, default_label = normalize_window("2026-12-20T02:00:00Z", "2026-12-20T10:00:00Z")
        self.assertEqual(default_label, "自定义时间窗")

    def test_invalid_windows_rejected(self):
        with self.assertRaises(BriefingError):
            normalize_window("2026-12-20T02:00:00Z", None)
        with self.assertRaises(BriefingError):
            normalize_window(None, "2026-12-20T10:00:00Z")
        with self.assertRaises(BriefingError):
            normalize_window("2026-12-20T10:00:00Z", "2026-12-20T10:00:00Z")
        with self.assertRaises(BriefingError):
            normalize_window("2026-12-20T10:00:00Z", "2026-12-20T02:00:00Z")
        with self.assertRaises(BriefingError):
            normalize_window("not-a-time", "2026-12-20T10:00:00Z")
        with self.assertRaises(BriefingError):
            normalize_window("2026-11-01T00:00:00Z", "2026-12-20T10:00:00Z")
        with self.assertRaises(BriefingError):
            normalize_window("2026-12-20T02:00:00Z", "2026-12-20T10:00:00Z", "x" * 61)

    def test_window_bounds_are_inclusive_and_naive_time_is_utc(self):
        repo = RuntimeRepo(":memory:")
        self.addCleanup(repo.store.close)
        for i, occurred in enumerate(("2026-12-20T02:00:00Z", "2026-12-20T10:00:00Z", "2026-12-20T01:59:59Z",
                                      "2026-12-20T10:00:01Z")):
            payload = schema.sample_inbound("dingtalk", f"evt-bound-{i}")
            payload["occurred_at"] = occurred
            repo.store.insert_inbound(payload)
        data = build_counts(repo, ts("2026-12-20T02:00:00Z"), ts("2026-12-20T10:00:00Z"))
        self.assertEqual(data["counts"]["new"], 2)
        self.assertEqual(len(data["links"]["new"]), 2)
        start, end, _ = normalize_window("2026-12-20T10:00:00", "2026-12-20T18:00:00")
        self.assertEqual(start, ts("2026-12-20T10:00:00Z"))


class CountsTests(BriefingFixture):
    def test_counts_are_computed_from_store(self):
        data = build_counts(self.repo, self.WINDOW_START, self.WINDOW_END)
        counts = data["counts"]
        self.assertEqual(counts["new"], 5)
        self.assertEqual(counts["closed"], 1)
        self.assertEqual(counts["pending"], 1)
        self.assertEqual(counts["failed"], 2)
        self.assertEqual(counts["timeout"], 1)
        self.assertEqual(counts["awaiting_receipt"], 1)
        self.assertAlmostEqual(counts["completion_rate"], 0.2)
        self.assertEqual(counts["first_response_count"], 2)
        self.assertAlmostEqual(counts["first_response_avg_seconds"], 450.0)
        self.assertEqual(counts["closed_duration_count"], 1)
        self.assertAlmostEqual(counts["closed_avg_seconds"], 1200.0)

    def test_links_back_to_window_message_ids(self):
        data = build_counts(self.repo, self.WINDOW_START, self.WINDOW_END)
        links = data["links"]
        self.assertEqual(links["new"], sorted([self.ids[k] for k in "ABCDE"]))
        self.assertEqual(links["closed"], [self.ids["A"]])
        self.assertEqual(links["pending"], [self.ids["C"]])
        self.assertEqual(links["failed"], sorted([self.ids["D"], self.ids["E"]]))
        self.assertEqual(links["timeout"], [self.ids["B"]])
        self.assertEqual(links["awaiting_receipt"], [self.ids["B"]])
        self.assertNotIn(self.ids["F"], links["new"])
        self.assertNotIn(self.ids["G"], links["new"])

    def test_platform_status_and_top_categories(self):
        data = build_counts(self.repo, self.WINDOW_START, self.WINDOW_END)
        self.assertEqual(sum(data["by_platform"].values()), 5)
        self.assertEqual(sum(data["by_status"].values()), 5)
        self.assertEqual(data["by_status"].get("confirmed"), 1)
        self.assertEqual(data["by_status"].get("send_failed"), 1)
        categories = {item["category"]: item["count"] for item in data["top_categories"]}
        self.assertEqual(categories, {"财务报销": 1, "账号权限": 1, "故障报修": 1, "客户咨询": 1, "其他": 1})
        self.assertLessEqual(len(data["top_categories"]), 5)

    def test_empty_window_counts_are_zero_not_crash(self):
        data = build_counts(self.repo, ts("2027-01-01T00:00:00Z"), ts("2027-01-01T08:00:00Z"))
        counts = data["counts"]
        self.assertEqual(counts["new"], 0)
        self.assertEqual(counts["completion_rate"], 0.0)
        self.assertIsNone(counts["first_response_avg_seconds"])
        self.assertIsNone(counts["closed_avg_seconds"])
        self.assertEqual(data["links"]["new"], [])
        self.assertEqual(data["top_categories"], [])


class GenerateTests(BriefingFixture):
    def test_generate_returns_snapshot_with_ai_summary(self):
        snapshot = self.generate()
        self.assertGreaterEqual(snapshot["briefing_id"], 1)
        self.assertEqual(snapshot["window"]["label"], "早班 08:00–16:00")
        self.assertEqual(snapshot["window"]["start"], iso(self.WINDOW_START))
        self.assertEqual(snapshot["window"]["end"], iso(self.WINDOW_END))
        self.assertEqual(snapshot["generated_by"], "duty-admin")
        self.assertEqual(snapshot["counts"]["new"], 5)
        self.assertEqual(snapshot["links"]["closed"], [self.ids["A"]])
        self.assertEqual(snapshot["summary"]["source"], "ai")
        self.assertFalse(snapshot["summary"]["degraded"])
        self.assertEqual(snapshot["summary"]["error_kind"], "")
        self.assertTrue(snapshot["summary"]["text"])
        self.assertEqual(snapshot["summary"]["provider"], "mock")
        self.assertIn("disclaimer", snapshot)
        self.assertIn("不代替人工确认", snapshot["disclaimer"])
        self.assertEqual(snapshot["handover"], {"by": None, "at": None, "note": None})

    def test_generate_is_read_only(self):
        before = self._snapshot_state()
        self.generate()
        self.assertEqual(self._snapshot_state(), before)

    def _snapshot_state(self):
        rows = self.repo.store.conn.execute("SELECT id, status, version FROM messages ORDER BY id").fetchall()
        history = self.repo.store.conn.execute("SELECT COUNT(*) AS n FROM message_status_history").fetchone()["n"]
        outbox = self.repo.store.conn.execute("SELECT COUNT(*) AS n FROM outbox_events").fetchone()["n"]
        return ([tuple(row) for row in rows], int(history), int(outbox))

    def test_generate_persists_and_list_is_newest_first(self):
        service, _ = self.service()
        first = service.generate(actor="a", window_start=iso(self.WINDOW_START), window_end=iso(self.WINDOW_END))
        second = service.generate(actor="b", window_start=iso(self.WINDOW_START), window_end=iso(self.WINDOW_END))
        listed = service.list(limit=10)
        self.assertEqual(listed["total"], 2)
        self.assertEqual([item["briefing_id"] for item in listed["items"]], [second["briefing_id"], first["briefing_id"]])
        self.assertEqual(service.get(first["briefing_id"])["generated_by"], "a")
        self.assertEqual(service.get(second["briefing_id"])["generated_by"], "b")

    def test_snapshot_is_frozen_after_message_changes(self):
        snapshot = self.generate()
        self.repo.store.conn.execute("UPDATE messages SET status = 'confirmed' WHERE id = ?", (self.ids["C"],))
        self.repo.store.conn.commit()
        again = self.service()[0].get(snapshot["briefing_id"])
        self.assertEqual(again["counts"]["new"], 5)
        self.assertEqual(again["counts"]["closed"], 1)
        live = build_counts(self.repo, self.WINDOW_START, self.WINDOW_END)
        self.assertEqual(live["counts"]["closed"], 2)

    def test_unknown_briefing_raises_not_found(self):
        service, _ = self.service()
        with self.assertRaises(BriefingNotFound):
            service.get(999999)
        with self.assertRaises(BriefingNotFound):
            service.handover(999999, actor="x")
        with self.assertRaises(BriefingNotFound):
            service.export_text(999999, "markdown")

    def test_list_limit_validation(self):
        service, _ = self.service()
        with self.assertRaises(BriefingError):
            service.list(limit=0)
        with self.assertRaises(BriefingError):
            service.list(limit=101)
        with self.assertRaises(BriefingError):
            service.list(limit="abc")
        self.assertEqual(service.list(limit=1), {"items": [], "total": 0})

    def test_clear_briefings_for_demo_reset(self):
        service, _ = self.service()
        service.generate(actor="a", window_start=iso(self.WINDOW_START), window_end=iso(self.WINDOW_END))
        self.assertEqual(service.list()["total"], 1)
        cleared = clear_briefings(self.repo.store.conn, lock=self.repo.lock)
        self.assertEqual(cleared, 1)
        self.assertEqual(service.list()["total"], 0)


class SummaryDegradeTests(BriefingFixture):
    def test_budget_exceeded_falls_back_to_data_only(self):
        service, registry = self.service(registry=Registry(env={}, budget_limit=0))
        snapshot = service.generate(window_start=iso(self.WINDOW_START), window_end=iso(self.WINDOW_END))
        self.assertTrue(snapshot["summary"]["degraded"])
        self.assertEqual(snapshot["summary"]["error_kind"], "budget_exceeded")
        self.assertEqual(snapshot["summary"]["source"], "rule")
        self.assertEqual(snapshot["summary"]["text"], "")
        self.assertEqual(snapshot["counts"]["new"], 5)
        self.assertEqual(registry.state()["budget"]["used"], 1)

    def test_missing_key_falls_back_to_data_only(self):
        registry = Registry(env={})
        registry.set_active("deepseek/deepseek-chat")
        service, _ = self.service(registry=registry)
        snapshot = service.generate(window_start=iso(self.WINDOW_START), window_end=iso(self.WINDOW_END))
        self.assertTrue(snapshot["summary"]["degraded"])
        self.assertEqual(snapshot["summary"]["error_kind"], "missing_key")
        self.assertEqual(snapshot["summary"]["source"], "rule")
        self.assertEqual(snapshot["summary"]["text"], "")
        self.assertEqual(snapshot["counts"]["closed"], 1)

    def test_timeout_and_provider_error_fall_back(self):
        def slow(_model_id, _message):
            raise TimeoutError("provider_timeout")

        service, _ = self.service(client=slow)
        timeout = service.generate(window_start=iso(self.WINDOW_START), window_end=iso(self.WINDOW_END))
        self.assertEqual(timeout["summary"]["error_kind"], "timeout")
        self.assertEqual(timeout["summary"]["source"], "rule")
        self.assertEqual(timeout["summary"]["text"], "")

        def boom(_model_id, _message):
            raise RuntimeError("provider_http_500")

        service, _ = self.service(client=boom)
        failed = service.generate(window_start=iso(self.WINDOW_START), window_end=iso(self.WINDOW_END))
        self.assertEqual(failed["summary"]["error_kind"], "provider_error")
        self.assertEqual(failed["summary"]["source"], "rule")
        self.assertEqual(failed["summary"]["text"], "")

    def test_blank_model_output_degrades(self):
        def blank(_model_id, _message):
            return "   "

        service, _ = self.service(client=blank)
        snapshot = service.generate(window_start=iso(self.WINDOW_START), window_end=iso(self.WINDOW_END))
        self.assertTrue(snapshot["summary"]["degraded"])
        self.assertEqual(snapshot["summary"]["error_kind"], "provider_error")
        self.assertEqual(snapshot["summary"]["text"], "")

    def test_degraded_snapshot_is_still_persisted_and_listed(self):
        registry = Registry(env={}, budget_limit=0)
        service, _ = self.service(registry=registry)
        snapshot = service.generate(window_start=iso(self.WINDOW_START), window_end=iso(self.WINDOW_END))
        listed = service.list()
        self.assertEqual(listed["total"], 1)
        self.assertEqual(listed["items"][0]["summary"]["source"], "rule")
        self.assertEqual(service.get(snapshot["briefing_id"])["summary"]["degraded"], True)

    def test_markdown_marks_degraded_as_data_only(self):
        registry = Registry(env={}, budget_limit=0)
        service, _ = self.service(registry=registry)
        snapshot = service.generate(window_start=iso(self.WINDOW_START), window_end=iso(self.WINDOW_END))
        markdown = render_markdown(snapshot)
        self.assertIn("退回纯数据版", markdown)
        self.assertIn("budget_exceeded", markdown)


class HandoverAndExportTests(BriefingFixture):
    def setUp(self):
        super().setUp()
        self.svc, self.registry = self.service()
        self.snapshot = self.svc.generate(actor="duty-admin", window_start=iso(self.WINDOW_START),
                                          window_end=iso(self.WINDOW_END), label="早班 08:00–16:00")

    def test_handover_records_boundary_only(self):
        before = self._state()
        updated = self.svc.handover(self.snapshot["briefing_id"], actor="duty-admin", note="设备正常，待办 2 条")
        self.assertEqual(updated["handover"]["by"], "duty-admin")
        self.assertTrue(updated["handover"]["at"])
        self.assertEqual(updated["handover"]["note"], "设备正常，待办 2 条")
        self.assertEqual(self._state(), before)

    def test_handover_note_validation(self):
        with self.assertRaises(BriefingError):
            self.svc.handover(self.snapshot["briefing_id"], actor="x", note=123)
        with self.assertRaises(BriefingError):
            self.svc.handover(self.snapshot["briefing_id"], actor="x", note="n" * 201)

    def test_handover_without_note_and_repeat(self):
        first = self.svc.handover(self.snapshot["briefing_id"], actor="a")
        self.assertIsNone(first["handover"]["note"])
        second = self.svc.handover(self.snapshot["briefing_id"], actor="b", note="交接完成")
        self.assertEqual(second["handover"]["by"], "b")
        self.assertEqual(second["handover"]["note"], "交接完成")

    def _state(self):
        rows = self.repo.store.conn.execute("SELECT id, status, version FROM messages ORDER BY id").fetchall()
        history = self.repo.store.conn.execute("SELECT COUNT(*) AS n FROM message_status_history").fetchone()["n"]
        outbox = self.repo.store.conn.execute("SELECT COUNT(*) AS n FROM outbox_events").fetchone()["n"]
        return ([tuple(row) for row in rows], int(history), int(outbox))

    def test_markdown_contains_counts_links_summary_and_handover(self):
        markdown = render_markdown(self.snapshot)
        self.assertTrue(markdown.startswith("# 交班简报 · 早班 08:00–16:00"))
        for token in ("## 核心指标", "| 新增 | 5 |", "| 已办结 | 1 |", "20%", "## AI 摘要", "## 回链消息",
                      f"#{self.ids['A']}", "尚未确认交班", "不代替人工确认"):
            self.assertIn(token, markdown)
        confirmed = self.svc.handover(self.snapshot["briefing_id"], actor="duty-admin", note="交班给晚班")
        self.assertIn("已由 duty-admin", render_markdown(confirmed))
        self.assertIn("交班给晚班", render_markdown(confirmed))

    def test_csv_is_structured_with_bom_and_metrics(self):
        _text, media, filename = export_briefing_file(self.snapshot, "csv")
        self.assertIn("text/csv", media)
        self.assertTrue(filename.endswith(".csv"))
        text = render_csv(self.snapshot)
        self.assertTrue(text.startswith("\ufeff"))
        rows = list(csv.reader(io.StringIO(text.lstrip("\ufeff"))))
        self.assertEqual(rows[0], ["section", "item", "value"])
        flat = {tuple(row[:2]): row[2] for row in rows[1:]}
        self.assertEqual(flat[("count", "new")], "5")
        self.assertEqual(flat[("count", "closed")], "1")
        self.assertEqual(flat[("count", "completion_rate")], "0.2")
        self.assertEqual(flat[("summary", "source")], "ai")
        self.assertEqual(flat[("links", "closed")], str(self.ids["A"]))

    def test_export_invalid_format_raises(self):
        with self.assertRaises(BriefingError):
            export_briefing_file(self.snapshot, "pdf")
        with self.assertRaises(BriefingError):
            self.svc.export_text(self.snapshot["briefing_id"], "html")

    def test_export_markdown_endpoint_values(self):
        text, media, filename = self.svc.export_text(self.snapshot["briefing_id"], "markdown")
        self.assertIn("text/markdown", media)
        self.assertTrue(filename.endswith(".md"))
        self.assertIn("## 核心指标", text)


class BriefingContractTests(unittest.TestCase):
    NEW_PATHS = ("/api/v1/briefings", "/api/v1/briefings/{briefingId}",
                 "/api/v1/briefings/{briefingId}/export", "/api/v1/briefings/{briefingId}/handover")

    def test_new_routes_are_session_protected(self):
        for path in self.NEW_PATHS:
            self.assertTrue(is_protected_path(path), path)

    def test_contract_registers_four_paths_and_six_schemas(self):
        contract = json.loads(read(ROOT / "contracts" / "openapi.json"))
        paths = contract["paths"]
        self.assertEqual(len(paths), 44)
        self.assertEqual(len(contract["components"]["schemas"]), 83)
        self.assertEqual(set(paths["/api/v1/briefings"]), {"post", "get"})
        self.assertEqual(set(paths["/api/v1/briefings/{briefingId}"]), {"get"})
        self.assertEqual(set(paths["/api/v1/briefings/{briefingId}/export"]), {"get"})
        self.assertEqual(set(paths["/api/v1/briefings/{briefingId}/handover"]), {"post"})
        schemas = contract["components"]["schemas"]
        for name in ("BriefingGenerateRequest", "BriefingCounts", "BriefingSummary", "BriefingSnapshot",
                     "BriefingList", "BriefingHandoverRequest"):
            self.assertIn(name, schemas)
        snapshot = schemas["BriefingSnapshot"]
        for field in ("briefing_id", "window", "counts", "links", "summary", "handover", "disclaimer"):
            self.assertIn(field, snapshot["properties"])
        for field in ("new", "closed", "pending", "failed", "timeout", "awaiting_receipt", "completion_rate",
                      "first_response_avg_seconds", "closed_avg_seconds"):
            self.assertIn(field, schemas["BriefingCounts"]["properties"])
        self.assertEqual(schemas["BriefingSummary"]["properties"]["source"]["enum"], ["ai", "rule"])
        self.assertEqual(schemas["BriefingHandoverRequest"]["properties"]["note"]["maxLength"], 200)
        self.assertIn("markdown", json.dumps(paths["/api/v1/briefings/{briefingId}/export"], ensure_ascii=False))
        self.assertIn("csv", json.dumps(paths["/api/v1/briefings/{briefingId}/export"], ensure_ascii=False))

    def test_app_source_wires_routes(self):
        source = read(ROOT / "src" / "runtime" / "app.py")
        for path in ("/api/v1/briefings", "/api/v1/briefings/{briefing_id}",
                     "/api/v1/briefings/{briefing_id}/export", "/api/v1/briefings/{briefing_id}/handover"):
            self.assertIn(path, source)
        for token in ("BriefingService", "briefings.generate(", "briefings.list(", "briefings.handover(",
                      "briefings.export_text("):
            self.assertIn(token, source)

    def test_client_exposes_briefing_methods(self):
        client = read(ROOT / "web" / "src" / "api" / "client.js")
        for route in self.NEW_PATHS:
            self.assertIn(f'"{route}"', client)
        for method in ("listBriefings:", "createBriefing:", "briefingExport:", "handoverBriefing:"):
            self.assertIn(method, client)
        self.assertIn("{briefingId}", client)

    def test_briefing_panel_and_drill_wiring(self):
        panel = read(ROOT / "web" / "src" / "components" / "BriefingPanel.vue")
        for token in ("交班简报", "生成交班简报", "复制 Markdown", "导出 .md", "导出 .csv", "确认交班",
                      "只统计", "回链", "createBriefing", "listBriefings", "briefingExport",
                      "handoverBriefing", "drill", "durationText", "errorReason"):
            self.assertIn(token, panel)
        app = read(ROOT / "web" / "src" / "App.vue")
        self.assertIn('import BriefingPanel from "./components/BriefingPanel.vue"', app)
        self.assertIn('{ key: "briefing", label: "交班简报", icon: "clock" }', app)
        self.assertIn("state.activeView === 'briefing'", app)
        self.assertIn('@drill="focusFromBriefing"', app)
        self.assertIn(":focus-ids=", app)
        self.assertIn('@clear-focus="briefingFocus = null"', app)
        workbench = read(ROOT / "web" / "src" / "components" / "MessageWorkbench.vue")
        for token in ("focusIds", "focusLabel", "clear-focus", "focusSet", "briefing-focus", "focusExtra"):
            self.assertIn(token, workbench)
        help_js = read(ROOT / "web" / "src" / "ui" / "help.js")
        self.assertIn("1–8", help_js)
        self.assertIn("交班简报", help_js)

    def test_adr_0009_and_freeze_exist(self):
        adr = read(ROOT / "docs" / "design" / "adr" / "0009-shift-briefing.md")
        for token in ("PROD-21", "/api/v1/briefings", "继续下一动作", "BriefingSnapshot"):
            self.assertIn(token, adr)
        features = json.loads(read(ROOT / ".harness" / "feature_list.json"))
        task = next(item for item in features["features"] if item["id"] == "PROD-21")
        self.assertTrue(task["verification"]["ready"])
        self.assertIn("tests.test_prod21_briefing", " ".join(task["verification"]["commands"]))

    def test_briefing_source_never_confirms_messages(self):
        source = read(ROOT / "src" / "runtime" / "briefing.py")
        self.assertIn("handover", source)
        self.assertIn("不代替人工确认", source)
        for forbidden in ("accept_reply", "confirm_ack", "update_status(", "INSERT INTO outbox",
                          "INSERT INTO messages", "client.reply", "send_message"):
            self.assertNotIn(forbidden, source)


@unittest.skipUnless(HAS_WEB_FRAMEWORK, "解释器缺少 Web 框架测试客户端，跳过 HTTP 流程用例")
class BriefingHttpTests(unittest.TestCase):
    def setUp(self):
        from src.runtime.app import create_app
        from src.runtime.hub import EventHub

        self.repo = RuntimeRepo(":memory:")
        self.addCleanup(self.repo.store.close)
        self.mid = self._seed("报销单发票校验失败，麻烦今天下班前给结论。", "2026-12-20T03:00:00Z", "confirmed")
        self.mid2 = self._seed("账号权限没有开通", "2026-12-20T04:00:00Z", "stored")
        self.env = patch.dict(os.environ, {"UM_ADMIN_USERNAME": "brief-admin", "UM_ADMIN_PASSWORD": "placeholder-password"})
        self.env.start()
        self.addCleanup(self.env.stop)
        app = create_app(self.repo, EventHub(), outbox=None, adapters={})
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        login = self.client.post("/api/v1/auth/login", json={"username": "brief-admin", "password": "placeholder-password"})
        self.assertEqual(login.status_code, 200)
        self.window = {"window_start": "2026-12-20T02:00:00Z", "window_end": "2026-12-20T10:00:00Z", "label": "早班"}

    def _seed(self, text, occurred, status):
        payload = schema.sample_inbound("dingtalk", f"evt-p21-http-{occurred}")
        payload["content"]["text"] = text
        payload["occurred_at"] = occurred
        mid = self.repo.store.insert_inbound(payload)["message_id"]
        self.repo.store.conn.execute("UPDATE messages SET status = ? WHERE id = ?", (status, mid))
        self.repo.store.conn.commit()
        return mid

    def test_full_http_flow(self):
        created = self.client.post("/api/v1/briefings", json=self.window)
        self.assertEqual(created.status_code, 200)
        snapshot = created.json()
        self.assertEqual(snapshot["counts"]["new"], 2)
        self.assertEqual(snapshot["counts"]["closed"], 1)
        self.assertEqual(snapshot["window"]["label"], "早班")
        self.assertEqual(snapshot["summary"]["source"], "ai")
        self.assertEqual(snapshot["generated_by"], "brief-admin")
        bid = snapshot["briefing_id"]

        listed = self.client.get("/api/v1/briefings")
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(listed.json()["total"], 1)
        self.assertEqual(listed.json()["items"][0]["briefing_id"], bid)

        detail = self.client.get(f"/api/v1/briefings/{bid}")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["links"]["closed"], [self.mid])

        md = self.client.get(f"/api/v1/briefings/{bid}/export", params={"format": "markdown"})
        self.assertEqual(md.status_code, 200)
        self.assertIn("text/markdown", md.headers["content-type"])
        self.assertIn("attachment", md.headers["content-disposition"])
        self.assertIn("# 交班简报", md.text)
        self.assertIn("## 回链消息", md.text)
        csv_resp = self.client.get(f"/api/v1/briefings/{bid}/export", params={"format": "csv"})
        self.assertEqual(csv_resp.status_code, 200)
        self.assertIn("text/csv", csv_resp.headers["content-type"])
        self.assertIn("count,new,2", csv_resp.text)

        handover = self.client.post(f"/api/v1/briefings/{bid}/handover", json={"note": "交班给晚班"})
        self.assertEqual(handover.status_code, 200)
        self.assertEqual(handover.json()["handover"]["by"], "brief-admin")
        self.assertEqual(handover.json()["handover"]["note"], "交班给晚班")
        self.assertIn("已由 brief-admin", self.client.get(f"/api/v1/briefings/{bid}/export").text)

    def test_default_window_and_custom_label(self):
        created = self.client.post("/api/v1/briefings", json={})
        self.assertEqual(created.status_code, 200)
        self.assertEqual(created.json()["window"]["label"], "最近 8 小时")
        labelled = self.client.post("/api/v1/briefings", json={**self.window, "label": "夜班 00:00–08:00"})
        self.assertEqual(labelled.status_code, 200)
        self.assertEqual(labelled.json()["window"]["label"], "夜班 00:00–08:00")

    def test_invalid_requests_422(self):
        self.assertEqual(self.client.post("/api/v1/briefings", json={"window_start": "2026-12-20T02:00:00Z"}).status_code, 422)
        self.assertEqual(self.client.post("/api/v1/briefings", json={"window_start": "2026-12-20T10:00:00Z", "window_end": "2026-12-20T02:00:00Z"}).status_code, 422)
        self.assertEqual(self.client.post("/api/v1/briefings", json={"window_start": "bad", "window_end": "2026-12-20T02:00:00Z"}).status_code, 422)
        self.assertEqual(self.client.post("/api/v1/briefings", json={**self.window, "extra": 1}).status_code, 422)
        self.assertEqual(self.client.post("/api/v1/briefings", json={**self.window, "label": "x" * 61}).status_code, 422)
        self.assertEqual(self.client.get("/api/v1/briefings", params={"limit": 0}).status_code, 422)
        self.assertEqual(self.client.get("/api/v1/briefings", params={"limit": 101}).status_code, 422)
        bid = self.client.post("/api/v1/briefings", json=self.window).json()["briefing_id"]
        self.assertEqual(self.client.get(f"/api/v1/briefings/{bid}/export", params={"format": "pdf"}).status_code, 422)
        self.assertEqual(self.client.post(f"/api/v1/briefings/{bid}/handover", json={"note": 123}).status_code, 422)
        self.assertEqual(self.client.post(f"/api/v1/briefings/{bid}/handover", json={"other": 1}).status_code, 422)

    def test_unknown_briefing_404(self):
        self.assertEqual(self.client.get("/api/v1/briefings/999999").status_code, 404)
        self.assertEqual(self.client.get("/api/v1/briefings/999999/export").status_code, 404)
        self.assertEqual(self.client.post("/api/v1/briefings/999999/handover", json={}).status_code, 404)

    def test_snapshot_and_handover_do_not_change_messages(self):
        before = self._message_state()
        bid = self.client.post("/api/v1/briefings", json=self.window).json()["briefing_id"]
        self.client.post(f"/api/v1/briefings/{bid}/handover", json={"note": "ok"})
        self.assertEqual(self._message_state(), before)

    def _message_state(self):
        rows = self.repo.store.conn.execute("SELECT id, status, version FROM messages ORDER BY id").fetchall()
        return [tuple(row) for row in rows]

    def test_routes_require_session(self):
        from src.runtime.app import create_app
        from src.runtime.hub import EventHub

        anonymous = TestClient(create_app(self.repo, EventHub(), outbox=None, adapters={}))
        self.addCleanup(anonymous.close)
        self.assertEqual(anonymous.post("/api/v1/briefings", json={}).status_code, 401)
        self.assertEqual(anonymous.get("/api/v1/briefings").status_code, 401)
        self.assertEqual(anonymous.get("/api/v1/briefings/1").status_code, 401)
        self.assertEqual(anonymous.get("/api/v1/briefings/1/export").status_code, 401)
        self.assertEqual(anonymous.post("/api/v1/briefings/1/handover", json={}).status_code, 401)

    def test_agent_can_generate_and_handover(self):
        created = self.client.post("/api/v1/users", json={
            "username": "brief-agent", "password": "placeholder-password", "role": "agent", "display_name": "值班员",
        })
        self.assertEqual(created.status_code, 201)
        agent = TestClient(self.client.app)
        self.addCleanup(agent.close)
        self.assertEqual(agent.post("/api/v1/auth/login", json={"username": "brief-agent", "password": "placeholder-password"}).status_code, 200)
        generated = agent.post("/api/v1/briefings", json=self.window)
        self.assertEqual(generated.status_code, 200)
        self.assertEqual(generated.json()["generated_by"], "brief-agent")
        handover = agent.post(f"/api/v1/briefings/{generated.json()['briefing_id']}/handover", json={})
        self.assertEqual(handover.status_code, 200)
        self.assertEqual(handover.json()["handover"]["by"], "brief-agent")


if __name__ == "__main__":
    unittest.main()
