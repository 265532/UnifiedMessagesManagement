"""PROD-06 摘要服务：异常自动降级为规则式，指标入库（纯标准库）。

主闭环不阻断：摘要只读消息、不改状态与版本、不向平台发送；任何供应商异常、超时、
缺密钥或预算超限都降级为规则式摘要并登记原因。``ai_calls`` 表记录每次调用的耗时与
是否降级，成功率/响应时间/降级率由该表实算，不接受手填估值。
"""
from __future__ import annotations

import time
from datetime import datetime, timezone

from .registry import MODELS, Registry
from .transport import make_client

CREATE_TABLE_SQLITE = """CREATE TABLE IF NOT EXISTS ai_calls (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  message_id INTEGER NOT NULL,
  provider TEXT NOT NULL,
  model TEXT NOT NULL,
  latency_ms INTEGER NOT NULL,
  degraded INTEGER NOT NULL,
  error_kind TEXT NOT NULL,
  created_at TEXT NOT NULL
)"""

CREATE_TABLE_MYSQL = """CREATE TABLE IF NOT EXISTS ai_calls (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  message_id BIGINT UNSIGNED NOT NULL,
  provider VARCHAR(64) NOT NULL,
  model VARCHAR(128) NOT NULL,
  latency_ms INT NOT NULL,
  degraded TINYINT NOT NULL,
  error_kind VARCHAR(64) NOT NULL,
  created_at VARCHAR(40) NOT NULL,
  PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"""


def _utc_now_ms() -> str:
    now = datetime.now(timezone.utc)
    return now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{now.microsecond // 1000:03d}Z"


def rule_based(message: dict) -> str:
    """规则式兜底摘要：取正文前 80 字，不调用任何模型。"""
    text = (message.get("content") or {}).get("text") or ""
    return f"【规则式摘要】{text[:80]}"


class AiService:
    def __init__(self, repo, registry: Registry | None = None, client=None):
        self.repo = repo
        self.registry = registry or Registry()
        self.client = client if client is not None else make_client(self.registry)
        with repo.lock:
            repo.store.conn.execute(
                CREATE_TABLE_MYSQL if repo.store.conn.is_mysql else CREATE_TABLE_SQLITE
            )
            repo.store.conn.commit()

    def summarize(self, message_id: int) -> dict:
        message = self.repo.get_message(message_id)
        model_id = self.registry.resolve("summary")
        provider = MODELS[model_id]["provider"]
        started = time.monotonic()
        degraded, error_kind, text = False, "", ""
        if self.registry.budget_exceeded():
            degraded, error_kind, text = True, "budget_exceeded", rule_based(message)
        elif not self.registry.key_present(provider):
            degraded, error_kind, text = True, "missing_key", rule_based(message)
        else:
            try:
                text = self.client(model_id, message)
            except TimeoutError:
                degraded, error_kind, text = True, "timeout", rule_based(message)
            except KeyError:
                degraded, error_kind, text = True, "missing_key", rule_based(message)
            except Exception:  # noqa: BLE001 - 供应商异常一律降级，不阻断主闭环
                degraded, error_kind, text = True, "provider_error", rule_based(message)
        latency_ms = int((time.monotonic() - started) * 1000)
        self.registry.consume()
        with self.repo.lock:
            self.repo.store.conn.execute(
                "INSERT INTO ai_calls (message_id, provider, model, latency_ms, degraded, error_kind, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (message_id, provider, model_id, latency_ms, int(degraded), error_kind, _utc_now_ms()),
            )
            self.repo.store.conn.commit()
        return {
            "message_id": message_id,
            "summary": text,
            "degraded": degraded,
            "source": "rule" if degraded else "ai",
            "provider": provider,
            "model": model_id,
            "error_kind": error_kind,
            "latency_ms": latency_ms,
        }

    def metrics(self) -> dict:
        with self.repo.lock:
            row = self.repo.store.conn.execute(
                "SELECT COUNT(*) AS calls, COALESCE(SUM(degraded), 0) AS degraded_calls, "
                "COALESCE(AVG(latency_ms), 0) AS avg_latency FROM ai_calls"
            ).fetchone()
        calls = int(row["calls"])
        degraded_calls = int(row["degraded_calls"])
        return {
            "calls": calls,
            "degraded_calls": degraded_calls,
            "success_rate": (calls - degraded_calls) / calls if calls else 0.0,
            "avg_latency_ms": round(float(row["avg_latency"]), 1),
            "degrade_rate": degraded_calls / calls if calls else 0.0,
        }