"""PROD-22 可交互可靠性沙盘（仅演示入口挂载，契约外；ADR-0010 / ADR-0003）。

五个演练场景，全部只用**合成事件 + 沙盘 MockTransport**（内存记录调用、零网络请求、不读取真实凭据）：
- duplicate      重复事件（幂等去重）
- rate_limit_429 429 限流 → 500ms 起步 2 倍指数退避重试 → 耗尽转 send_failed
- token_expired  401 Token 过期 → 立即作废缓存并刷新 → 新 Token 重发成功 → replied
- send_timeout   发送超时 → 失败可见（send_failed），不自动重发、不伪造成功
- crash_recovery 进程中断遗留 replying → 启动 recover_interrupted → send_failed（可重试）

每个场景返回预期对照（expected / actual / verdict / checks）、状态流转（state_flow）、
重试次数（attempts / retry_count / backoff_ms / token_refreshes）、降级标志（degraded / degrade_reason）、
时间线（steps）与对应单测名（test_refs），全部由真实 store 历史与 transport 调用计数实算。

本模块顶层只导入标准库与纯运行时模块；connectors / FastAPI 均在函数内惰性导入。
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

PLATFORM = "dingtalk"
SANDBOX_CREDENTIALS = {"client_id": "sandbox-demo-robot", "signing_key": ""}
MAX_ATTEMPTS = 5
EXPECTED_BACKOFF_MS = [500, 1000, 2000, 4000]

TEST_REFS = {
    "duplicate": [
        {"path": "tests/test_cl01_demo.py", "case": "DemoPipelineTests.test_duplicate_replays_same_platform_event_id"},
        {"path": "tests/test_qa_core_faults.py", "case": "ServiceFaultInjectionTests.test_duplicate_event_injection"},
    ],
    "rate_limit_429": [
        {"path": "tests/test_qa_platform_faults.py",
         "case": "RateLimitTests.test_dingtalk_429_backs_off_then_ends_in_send_failed"},
        {"path": "tests/test_qa_platform_faults.py",
         "case": "RateLimitTests.test_feishu_429_is_retried_with_backoff_and_reported_as_send_failed"},
    ],
    "token_expired": [
        {"path": "tests/test_qa_platform_faults.py",
         "case": "TokenExpiryTests.test_401_triggers_refresh_and_resend_with_new_token"},
        {"path": "tests/test_qa_platform_faults.py",
         "case": "TokenExpiryTests.test_dingtalk_token_refreshes_before_300s_remaining"},
    ],
    "send_timeout": [
        {"path": "tests/test_qa_platform_faults.py",
         "case": "NetworkTimeoutTests.test_dingtalk_timeout_is_visible_and_not_faked_as_success"},
    ],
    "crash_recovery": [
        {"path": "tests/test_mysql_backend.py",
         "case": "MySQLIntegrationTests.test_store_constraints_and_worker_paths_on_mysql"},
        {"path": "tests/test_prod22_sandbox.py", "case": "SandboxRunnerTests.test_crash_recovery_scenario"},
    ],
}

SCENARIO_META = (
    {
        "id": "duplicate",
        "title": "重复事件（幂等去重）",
        "fault": "重复事件",
        "description": "同一 platform_event_id 的合成事件连续投递两次，走真实 ingress 去重分支。",
        "expected": "仅首次入库（accepted）；重投返回 duplicate；消息数只 +1，状态历史不追加",
        "test_refs": TEST_REFS["duplicate"],
    },
    {
        "id": "rate_limit_429",
        "title": "429 限流（指数退避重试）",
        "fault": "429 限流",
        "description": "沙盘 MockTransport 每次都返回 429；Adapter 按 500ms 起步、2 倍指数退避重试。",
        "expected": "最多 5 次尝试（4 次重试），退避 500/1000/2000/4000ms；耗尽 → send_failed（可重试，不伪造成功）",
        "test_refs": TEST_REFS["rate_limit_429"],
    },
    {
        "id": "token_expired",
        "title": "Token 过期（刷新后重发）",
        "fault": "Token 过期",
        "description": "第 1 次发送带 expired_token 返回 401；Adapter 作废缓存并刷新 Token，用 new_token 重发。",
        "expected": "401 → 立即刷新 Token → 新 Token 重发成功（2 次尝试 / 1 次刷新）→ replied",
        "test_refs": TEST_REFS["token_expired"],
    },
    {
        "id": "send_timeout",
        "title": "发送超时（失败可见）",
        "fault": "网络超时",
        "description": "沙盘 MockTransport 抛 TimeoutError；结果未知时不自动重发。",
        "expected": "记录 send_failed + TimeoutError 原因（可见可重试），不自动重发、不伪造成功",
        "test_refs": TEST_REFS["send_timeout"],
    },
    {
        "id": "crash_recovery",
        "title": "进程中断恢复",
        "fault": "崩溃恢复",
        "description": "回复受理后停在 replying（模拟发送线程随进程退出），再走启动恢复 recover_interrupted。",
        "expected": "重启恢复把遗留 replying 落为 send_failed（可重试），不伪造成功、不进入 replied/confirmed",
        "test_refs": TEST_REFS["crash_recovery"],
    },
)
SCENARIO_IDS = tuple(item["id"] for item in SCENARIO_META)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def list_scenarios() -> dict:
    """场景清单（给沙盘页面渲染按钮与预期对照）。"""
    return {
        "demo": True,
        "synthetic": True,
        "note": "可靠性沙盘仅演示模式挂载：合成事件 + 沙盘 MockTransport，不向真实平台发请求",
        "scenarios": [dict(item) for item in SCENARIO_META],
    }


class SandboxRunner:
    """在演示库上执行可靠性演练；只产生合成消息，不触碰真实库与真实平台。"""

    def __init__(self, repo, hub, ingress):
        self.repo = repo
        self.hub = hub
        self.ingress = ingress

    # --- 公共工具 ---------------------------------------------------------
    def _inject(self, text: str):
        from .demo import build_demo_raw

        raw = build_demo_raw(PLATFORM, text)
        result = self.ingress.handle(PLATFORM, raw)
        return raw, result

    def _history(self, message_id: int) -> list[dict]:
        return self.repo.store.history(message_id)

    def _flow(self, message_id: int) -> list[str]:
        return [row["to_status"] for row in self._history(message_id)]

    def _status(self, message_id: int) -> str:
        return self.repo.get_message(message_id)["status"]

    def _sender(self, adapter):
        from .outbox import OutboxSender

        return OutboxSender(self.repo, {PLATFORM: adapter}, self.hub)

    # --- 场景 -------------------------------------------------------------
    def run(self, scenario_id: str) -> dict:
        runners = {
            "duplicate": self._run_duplicate,
            "rate_limit_429": self._run_rate_limit,
            "token_expired": self._run_token_expired,
            "send_timeout": self._run_send_timeout,
            "crash_recovery": self._run_crash_recovery,
        }
        if scenario_id not in runners:
            raise KeyError(f"未知沙盘场景: {scenario_id}")
        meta = next(item for item in SCENARIO_META if item["id"] == scenario_id)
        body = runners[scenario_id]()
        body.update({
            "demo": True,
            "synthetic": True,
            "scenario": scenario_id,
            "title": meta["title"],
            "fault": meta["fault"],
            "description": meta["description"],
            "run_at": _now_iso(),
            "transport": "SandboxMockTransport（仅内存记录调用，零网络请求）",
            "test_refs": meta["test_refs"],
        })
        body["verdict"] = "pass" if all(check["ok"] for check in body["checks"]) else "mismatch"
        return body

    def _finish(self, message_id: int, *, expected: str, actual: str, checks: list[dict],
                steps: list[dict], attempts: int, backoff_ms: list[int] | None = None,
                token_refreshes: int = 0, degraded: bool = False, degrade_reason: str = "",
                extra: dict | None = None) -> dict:
        result = {
            "message_id": message_id,
            "platform": PLATFORM,
            "expected": expected,
            "actual": actual,
            "checks": checks,
            "state_flow": self._flow(message_id),
            "steps": steps,
            "attempts": attempts,
            "retry_count": max(0, attempts - 1),
            "backoff_ms": list(backoff_ms or []),
            "token_refreshes": token_refreshes,
            "degraded": bool(degraded),
            "degrade_reason": degrade_reason,
            "final_status": self._status(message_id),
        }
        if extra:
            result.update(extra)
        return result

    def _run_duplicate(self) -> dict:
        before = self.repo.store.count_messages()
        raw, first = self._inject("【沙盘】重复事件幂等演练")
        mid = int(first.get("message_id") or 0)
        h1 = len(self._history(mid))
        replay = self.ingress.handle(PLATFORM, dict(raw))
        after = self.repo.store.count_messages()
        h2 = len(self._history(mid))
        delta = after - before
        final = self._status(mid)
        checks = [
            {"name": "首次投递入库", "ok": first.get("result") == "accepted",
             "expected": "accepted", "actual": str(first.get("result"))},
            {"name": "重投命中幂等去重", "ok": replay.get("result") == "duplicate",
             "expected": "duplicate", "actual": str(replay.get("result"))},
            {"name": "消息数只 +1", "ok": delta == 1, "expected": "+1", "actual": f"+{delta}"},
            {"name": "状态历史不追加", "ok": h2 == h1, "expected": f"{h1} 条不变", "actual": f"{h1} → {h2}"},
            {"name": "最终状态 stored", "ok": final == "stored", "expected": "stored", "actual": final},
        ]
        expected = "重复投递同一 platform_event_id：仅首次入库（accepted），重投返回 duplicate；消息数 +1、状态历史不追加"
        actual = (
            f"首次 {first.get('result')} 入库 #{mid}；重投 {replay.get('result')}；"
            f"消息 +{delta}、历史 {h1}→{h2}；最终 {final}"
        )
        steps = [
            {"n": 1, "label": "合成事件首次投递", "detail": f"ingress.handle → {first.get('result')}（#{mid}）",
             "ok": first.get("result") == "accepted", "state": "stored"},
            {"n": 2, "label": "重放同一事件", "detail": f"同 platform_event_id → {replay.get('result')}；消息数仍 {after}",
             "ok": replay.get("result") == "duplicate", "state": final},
        ]
        return self._finish(mid, expected=expected, actual=actual, checks=checks, steps=steps, attempts=0)

    def _run_rate_limit(self) -> dict:
        from connectors.dingtalk_adapter import DingTalkAdapter

        calls, waits = [], []

        def transport(payload):
            calls.append(payload.get("client_request_id"))
            return {"http_status": 429, "errcode": 429, "errmsg": "rate limited"}

        adapter = DingTalkAdapter(credentials=SANDBOX_CREDENTIALS, transport=transport,
                                  max_attempts=MAX_ATTEMPTS, sleeper=waits.append)
        _raw, injected = self._inject("【沙盘】429 限流退避演练")
        mid = int(injected.get("message_id") or 0)
        self.repo.accept_reply(mid, "沙盘：收到，正在处理。", f"sbx-429-{uuid.uuid4().hex[:10]}")
        outcome = self._sender(adapter).send(mid)
        history = self._history(mid)
        reason = history[-1]["reason"] if history else ""
        final = self._status(mid)
        attempts = len(calls)
        backoff_ms = [int(round(value * 1000)) for value in waits]
        checks = [
            {"name": "5 次尝试（4 次重试）", "ok": attempts == MAX_ATTEMPTS and attempts - 1 == 4,
             "expected": "5 次尝试 / 4 次重试", "actual": f"{attempts} 次尝试 / {max(0, attempts - 1)} 次重试"},
            {"name": "指数退避 500/1000/2000/4000ms", "ok": backoff_ms == EXPECTED_BACKOFF_MS,
             "expected": str(EXPECTED_BACKOFF_MS), "actual": str(backoff_ms)},
            {"name": "耗尽后转 send_failed", "ok": final == "send_failed", "expected": "send_failed", "actual": final},
            {"name": "不伪造成功", "ok": outcome.get("ok") is False and final != "replied",
             "expected": "ok=false 且非 replied", "actual": f"ok={outcome.get('ok')} / {final}"},
            {"name": "失败原因可见（含 429）", "ok": "429" in reason, "expected": "原因含 429", "actual": reason[:80]},
        ]
        expected = "429 限流：500ms 起步 2 倍指数退避重试，最多 5 次；耗尽 → send_failed（可重试，不伪造成成功）"
        actual = f"尝试 {attempts} 次（重试 {max(0, attempts - 1)}，退避 {backoff_ms} ms）→ {final}"
        steps = [
            {"n": 1, "label": "合成事件入库", "detail": f"#{mid} status={self._status(mid)}", "ok": True, "state": "stored"},
            {"n": 2, "label": "回复受理", "detail": f"accept_reply → replying（outbox 已写入）", "ok": True, "state": "replying"},
        ]
        for index, attempt in enumerate(range(1, attempts + 1)):
            waited = backoff_ms[index - 1] if index and index - 1 < len(backoff_ms) else None
            detail = f"第 {attempt} 次发送 → 429 rate limited"
            if waited is not None:
                detail += f"；退避 {waited} ms 后重试"
            steps.append({"n": 2 + attempt, "label": f"发送尝试 {attempt}", "detail": detail,
                          "ok": attempt < attempts or final == "send_failed", "state": "replying"})
        steps.append({"n": len(steps) + 1, "label": "重试耗尽 → 失败可见",
                      "detail": f"finish_send(ok=false) → {final}：{reason[:80]}", "ok": final == "send_failed",
                      "state": final})
        return self._finish(mid, expected=expected, actual=actual, checks=checks, steps=steps,
                            attempts=attempts, backoff_ms=backoff_ms, degraded=True,
                            degrade_reason="429 限流重试耗尽 → send_failed（保留可重试，不伪造成功）")

    def _run_token_expired(self) -> dict:
        from connectors.dingtalk_adapter import DingTalkAdapter, TokenCache

        issued = {"n": 0}
        used = []

        def provider():
            token = "expired_token" if issued["n"] == 0 else "new_token"
            issued["n"] += 1
            return {"token": token, "expires_in": 7200}

        cache = TokenCache(provider)

        def transport(payload):
            token = cache.get()
            used.append(token)
            if token == "expired_token":
                return {"http_status": 401, "errcode": 401, "errmsg": "token expired"}
            return {
                "errcode": 0, "errmsg": "ok", "http_status": 200,
                "processQueryKey": "pq-sandbox-token",
                "invalidStaffIdList": [], "filteredStaffIdList": [], "flowControlledStaffIdList": [],
            }

        adapter = DingTalkAdapter(credentials=SANDBOX_CREDENTIALS, transport=transport,
                                  token_cache=cache, max_attempts=MAX_ATTEMPTS)
        _raw, injected = self._inject("【沙盘】Token 过期刷新重发演练")
        mid = int(injected.get("message_id") or 0)
        self.repo.accept_reply(mid, "沙盘：Token 过期后重发。", f"sbx-token-{uuid.uuid4().hex[:10]}")
        outcome = self._sender(adapter).send(mid)
        final = self._status(mid)
        attempts = len(used)
        token_refreshes = max(0, issued["n"] - 1)
        checks = [
            {"name": "首次带旧 Token 被 401 拒绝", "ok": len(used) >= 1 and used[0] == "expired_token",
             "expected": "expired_token → 401", "actual": str(used[:1])},
            {"name": "刷新 Token 后新 Token 重发", "ok": len(used) == 2 and used[1] == "new_token",
             "expected": "new_token", "actual": str(used[1:2])},
            {"name": "2 次尝试 / 1 次 Token 刷新", "ok": attempts == 2 and token_refreshes == 1,
             "expected": "attempts=2, token_refreshes=1", "actual": f"attempts={attempts}, token_refreshes={token_refreshes}"},
            {"name": "重发成功 → replied", "ok": final == "replied" and outcome.get("ok") is True,
             "expected": "replied", "actual": final},
            {"name": "未降级为失败", "ok": final != "send_failed", "expected": "非 send_failed", "actual": final},
        ]
        expected = "401 Token 过期：立即作废缓存并刷新 Token，用新 Token 重发成功 → replied"
        actual = (
            f"第 1 次 {used[0] if used else '—'} 被 401 拒绝 → 刷新后第 2 次 "
            f"{used[1] if len(used) > 1 else '—'} 发送成功 → {final}"
        )
        steps = [
            {"n": 1, "label": "合成事件入库", "detail": f"#{mid}", "ok": True, "state": "stored"},
            {"n": 2, "label": "回复受理", "detail": "accept_reply → replying（outbox 已写入）", "ok": True, "state": "replying"},
            {"n": 3, "label": "第 1 次发送（expired_token）", "detail": "平台返回 401 token expired → 作废缓存",
             "ok": len(used) >= 1, "state": "replying"},
            {"n": 4, "label": "刷新 Token 并重发", "detail": "provider 发放 new_token → 第 2 次发送成功",
             "ok": final == "replied", "state": "replied"},
        ]
        return self._finish(mid, expected=expected, actual=actual, checks=checks, steps=steps,
                            attempts=attempts, token_refreshes=token_refreshes)

    def _run_send_timeout(self) -> dict:
        from connectors.dingtalk_adapter import DingTalkAdapter

        calls = []

        def transport(payload):
            calls.append(payload.get("client_request_id"))
            raise TimeoutError("connect timed out")

        adapter = DingTalkAdapter(credentials=SANDBOX_CREDENTIALS, transport=transport,
                                  max_attempts=MAX_ATTEMPTS)
        _raw, injected = self._inject("【沙盘】发送超时失败可见演练")
        mid = int(injected.get("message_id") or 0)
        self.repo.accept_reply(mid, "沙盘：超时演练。", f"sbx-timeout-{uuid.uuid4().hex[:10]}")
        outcome = self._sender(adapter).send(mid)
        history = self._history(mid)
        reason = history[-1]["reason"] if history else ""
        final = self._status(mid)
        attempts = len(calls)
        checks = [
            {"name": "transport 抛出 TimeoutError", "ok": attempts == 1, "expected": "1 次调用", "actual": f"{attempts} 次"},
            {"name": "超时结果未知不自动重发", "ok": attempts == 1, "expected": "不重发（1 次）", "actual": f"{attempts} 次调用"},
            {"name": "最终 send_failed", "ok": final == "send_failed", "expected": "send_failed", "actual": final},
            {"name": "失败原因含 TimeoutError", "ok": "TimeoutError" in reason,
             "expected": "含 TimeoutError", "actual": reason[:80]},
            {"name": "不伪造成功", "ok": outcome.get("ok") is False and final != "replied",
             "expected": "ok=false 且非 replied", "actual": f"ok={outcome.get('ok')} / {final}"},
        ]
        expected = "网络超时：记录失败可见（send_failed + TimeoutError），不自动重发、不伪造成功"
        actual = f"transport 抛 TimeoutError（{attempts} 次调用）→ {final}；原因：{reason[:80]}"
        steps = [
            {"n": 1, "label": "合成事件入库", "detail": f"#{mid}", "ok": True, "state": "stored"},
            {"n": 2, "label": "回复受理", "detail": "accept_reply → replying（outbox 已写入）", "ok": True, "state": "replying"},
            {"n": 3, "label": "发送超时", "detail": "transport 抛 TimeoutError（结果未知）→ 不自动重发",
             "ok": attempts == 1, "state": "replying"},
            {"n": 4, "label": "失败可见", "detail": f"finish_send(ok=false) → {final}（可重试）",
             "ok": final == "send_failed", "state": final},
        ]
        return self._finish(mid, expected=expected, actual=actual, checks=checks, steps=steps,
                            attempts=attempts, degraded=True,
                            degrade_reason="发送超时、结果未知 → send_failed（不自动重发，可重试）")

    def _run_crash_recovery(self) -> dict:
        _raw, injected = self._inject("【沙盘】进程中断恢复演练")
        mid = int(injected.get("message_id") or 0)
        self.repo.accept_reply(mid, "沙盘：发送中遭遇进程中断。", f"sbx-crash-{uuid.uuid4().hex[:10]}")
        before = self._status(mid)
        outbox_before = (self.repo.latest_outbox(mid) or {}).get("status")
        recovered = self.repo.recover_interrupted()
        history = self._history(mid)
        last = history[-1] if history else {}
        final = self._status(mid)
        checks = [
            {"name": "中断前停在 replying", "ok": before == "replying", "expected": "replying", "actual": before},
            {"name": "启动恢复 recover_interrupted 命中", "ok": recovered >= 1,
             "expected": "≥1 条", "actual": f"{recovered} 条"},
            {"name": "恢复后 send_failed（可重试）", "ok": final == "send_failed", "expected": "send_failed", "actual": final},
            {"name": "恢复记录 actor=system（replying→send_failed）",
             "ok": last.get("from_status") == "replying" and last.get("to_status") == "send_failed"
                   and last.get("actor") == "system",
             "expected": "system: replying→send_failed", "actual": f"{last.get('actor')}: {last.get('from_status')}→{last.get('to_status')}"},
            {"name": "不伪造成功（非 replied/confirmed）", "ok": final not in ("replied", "confirmed"),
             "expected": "非 replied/confirmed", "actual": final},
        ]
        expected = "进程中断遗留 replying：重启恢复 recover_interrupted → replying→send_failed（可重试）"
        actual = f"中断前 {before}（outbox={outbox_before or '—'}）→ 恢复 {recovered} 条 → #{mid} {final}"
        steps = [
            {"n": 1, "label": "合成事件入库", "detail": f"#{mid}", "ok": True, "state": "stored"},
            {"n": 2, "label": "回复受理后进程中断", "detail": "accept_reply → replying；发送线程未返回即退出（模拟）",
             "ok": before == "replying", "state": "replying"},
            {"n": 3, "label": "服务重启 → recover_interrupted", "detail": f"扫描 replying → send_failed（{recovered} 条）",
             "ok": recovered >= 1 and final == "send_failed", "state": final},
            {"n": 4, "label": "可重试状态", "detail": "send_failed 允许人工重试；不伪造成功", "ok": final == "send_failed", "state": final},
        ]
        return self._finish(mid, expected=expected, actual=actual, checks=checks, steps=steps,
                            attempts=0, degraded=True,
                            degrade_reason="进程中断遗留 replying → 启动恢复转 send_failed（可重试）",
                            extra={"recovered_total": recovered, "pre_recovery_status": before,
                                   "outbox_status_at_crash": outbox_before})


__all__ = ["SCENARIO_IDS", "SCENARIO_META", "SandboxRunner", "list_scenarios"]
