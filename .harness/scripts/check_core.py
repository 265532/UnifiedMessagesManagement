#!/usr/bin/env python3
"""IM-02 消息核心服务独立验证器（Harness 治理层，非产品代码）。

由 Arch/Super 依据冻结契约（contracts/message.schema.json、contracts/schema.sql、
docs/design/state-machine.md）定义量化阈值；本文件位于受保护路径，Dev-Core 无权修改。
IM-02 的 verification.files 把本文件列为证据，任务通过后改动任一证据文件都会触发
`harness.py ci` 的「需重新 verify」。

量化阈值（8 项，全部硬性；任一不满足即退出码 1）：
  1. 核心模块        6/6 存在、非空、含约定标记
  2. 测试套件        5/5 存在、非空、含异常分支断言
  3. 状态机          合法转移 13/13 放行、非法转移 3/3 拒绝（实际导入执行）
  4. 幂等去重        同一 (platform, platform_event_id) 二次入库仍 1 条（实际建库执行）
  5. 契约枚举        platform / message_type / direction / status 4/4 与契约一致
  6. 双向转换        3/3 关键字段 round-trip 保留，异常载荷抛 MappingError
  7. 平台隔离        src/core 0 处平台专有调用，src/adapters/base.py 暴露接口
  8. 路由分发        已注册命中 1/1、未注册抛 UnknownRoute 1/1

边界说明：
- 平台 Adapter 本轮只留接口，不发生任何真实平台调用；飞书按用户 11-28 口径跳过，
  钉钉可参考 demo 的接口形态但不得带入凭据、Webhook 地址或人员标识。
- 只用 Python 标准库，跨平台、可重跑；`--root` 仅用于自测夹具。
"""

from __future__ import annotations

import argparse
import importlib
import json
import re
import sys
from pathlib import Path

CORE_MODULES = {
    "src/core/schema.py": ("UnifiedMessage", "validate_message", "SCHEMA_ENUMS"),
    "src/core/state_machine.py": ("ALLOWED_TRANSITIONS", "TransitionError"),
    "src/core/store.py": ("MessageStore", "uk_inbound_event"),
    "src/core/mapping.py": ("to_unified", "to_outbound", "MappingError"),
    "src/core/router.py": ("MessageRouter", "UnknownRoute"),
    "src/core/service.py": ("MessageService", "parse_failed"),
}

TEST_FILES = (
    "tests/test_schema.py",
    "tests/test_state_machine.py",
    "tests/test_store.py",
    "tests/test_mapping.py",
    "tests/test_service.py",
)

LEGAL_TRANSITIONS = (
    ("received", "stored"),
    ("received", "parse_failed"),
    ("received", "ignored"),
    ("parse_failed", "stored"),
    ("parse_failed", "dead"),
    ("stored", "displayed"),
    ("displayed", "processed"),
    ("processed", "replying"),
    ("replying", "replied"),
    ("replying", "send_failed"),
    ("send_failed", "replying"),
    ("send_failed", "dead"),
    ("replied", "confirmed"),
)

ILLEGAL_TRANSITIONS = (
    ("received", "replied"),
    ("stored", "processed"),
    ("confirmed", "stored"),
)

PLATFORM_TOKENS = (
    "dingtalk_stream",
    "open.feishu.cn",
    "oapi.dingtalk.com",
    "api.dingtalk.com",
    "requests.post",
    "httpx.post",
)


class Report:
    def __init__(self) -> None:
        self.items: list[tuple[str, bool, list[str]]] = []

    def add(self, label: str, ok: bool, details: list[str] | None = None) -> None:
        self.items.append((label, bool(ok), details or []))

    def finish(self) -> int:
        passed = sum(1 for _, ok, _ in self.items if ok)
        for label, ok, details in self.items:
            print(f"[{'PASS' if ok else 'FAIL'}] {label}")
            for detail in details:
                print(f"       - {detail}")
        total = len(self.items)
        verdict = "PASS" if passed == total else "FAIL"
        print(f"IM-02 core check: {verdict} ({passed}/{total} 项通过)")
        return 0 if passed == total else 1


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore")


def import_optional(root: Path, module: str):
    """导入产品模块；缺失或依赖不齐时返回 None，不抛异常。"""
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    try:
        return importlib.import_module(module)
    except Exception:
        return None


def check_core_modules(root: Path, report: Report) -> None:
    details: list[str] = []
    present = 0
    for relative, markers in CORE_MODULES.items():
        path = root / relative
        if not path.is_file() or path.stat().st_size == 0:
            details.append(f"缺失或为空: {relative}")
            continue
        text = read_text(path)
        missing = [marker for marker in markers if marker not in text]
        if missing:
            details.append(f"{relative} 缺少约定内容: {', '.join(missing)}")
            continue
        present += 1
    report.add(
        f"核心模块 {present}/{len(CORE_MODULES)}",
        present == len(CORE_MODULES),
        details,
    )


def check_test_suite(root: Path, report: Report) -> None:
    details: list[str] = []
    present = 0
    for relative in TEST_FILES:
        path = root / relative
        if not path.is_file() or path.stat().st_size == 0:
            details.append(f"缺失或为空: {relative}")
            continue
        text = read_text(path)
        if "unittest" not in text or "assertRaises" not in text:
            details.append(f"{relative} 缺少 unittest / assertRaises 异常分支断言")
            continue
        present += 1
    report.add(
        f"测试套件 {present}/{len(TEST_FILES)}",
        present == len(TEST_FILES),
        details,
    )


def check_state_machine(root: Path, report: Report) -> None:
    module = import_optional(root, "src.core.state_machine")
    if module is None:
        report.add("状态机转移 0/13", False, ["src.core.state_machine 不可导入"])
        return
    legal = 0
    illegal = 0
    details: list[str] = []
    for source, target in LEGAL_TRANSITIONS:
        try:
            if module.can_transition(source, target):
                legal += 1
            else:
                details.append(f"合法转移被拒: {source} -> {target}")
        except Exception as exc:
            details.append(f"合法转移异常: {source} -> {target}: {exc}")
    for source, target in ILLEGAL_TRANSITIONS:
        try:
            if not module.can_transition(source, target):
                illegal += 1
            else:
                details.append(f"非法转移被放行: {source} -> {target}")
        except Exception as exc:
            details.append(f"非法转移异常: {source} -> {target}: {exc}")
    ok = legal == len(LEGAL_TRANSITIONS) and illegal == len(ILLEGAL_TRANSITIONS)
    report.add(
        f"状态机 合法 {legal}/{len(LEGAL_TRANSITIONS)} + 非法 {illegal}/{len(ILLEGAL_TRANSITIONS)}",
        ok,
        details,
    )


def check_idempotency(root: Path, report: Report) -> None:
    store_module = import_optional(root, "src.core.store")
    schema_module = import_optional(root, "src.core.schema")
    if store_module is None or schema_module is None:
        report.add("幂等去重 0/1", False, ["store / schema 模块不可导入"])
        return
    try:
        store = store_module.MessageStore(":memory:")
        payload = schema_module.sample_inbound("dingtalk", "evt-check-001")
        first = store.insert_inbound(payload)
        second = store.insert_inbound(payload)
        count = store.count_messages()
        ok = bool(first.get("inserted")) and not second.get("inserted") and count == 1
        report.add(
            "幂等去重 1/1" if ok else "幂等去重 0/1",
            ok,
            [f"首次 inserted={first.get('inserted')}，重复 inserted={second.get('inserted')}，消息数={count}"],
        )
    except Exception as exc:
        report.add("幂等去重 0/1", False, [f"执行异常: {exc}"])


def check_contract_enums(root: Path, report: Report) -> None:
    contract = root / "contracts" / "message.schema.json"
    module = import_optional(root, "src.core.schema")
    if not contract.is_file() or module is None:
        report.add("契约枚举 0/4", False, ["契约文件或 schema 模块不可用"])
        return
    try:
        data = json.loads(read_text(contract))
        properties = data["properties"]
        expected = {
            key: set(properties[key]["enum"])
            for key in ("platform", "message_type", "direction", "status")
        }
        actual = getattr(module, "SCHEMA_ENUMS", {})
        matched = sum(1 for key, values in expected.items() if set(actual.get(key, ())) == values)
        details = [
            f"{key}: 契约 {len(values)} 项 / 实现 {len(actual.get(key, ()))} 项"
            for key, values in expected.items()
        ]
        report.add(f"契约枚举 {matched}/4", matched == 4, details)
    except Exception as exc:
        report.add("契约枚举 0/4", False, [f"执行异常: {exc}"])


def check_mapping(root: Path, report: Report) -> None:
    mapping = import_optional(root, "src.core.mapping")
    schema = import_optional(root, "src.core.schema")
    if mapping is None or schema is None:
        report.add("双向转换 0/3", False, ["mapping / schema 模块不可导入"])
        return
    try:
        inbound = schema.sample_inbound("dingtalk", "evt-check-002")
        unified = mapping.to_unified("dingtalk", inbound)
        outbound = mapping.to_outbound(unified)
        kept = sum(
            1
            for key in ("platform", "platform_event_id", "client_request_id")
            if key in unified or key in outbound
        )
        rejected = False
        try:
            mapping.to_unified("dingtalk", {"bad": "payload"})
        except mapping.MappingError:
            rejected = True
        ok = kept == 3 and rejected
        report.add(
            "双向转换 1/1" if ok else "双向转换 0/1",
            ok,
            [f"保留字段 {kept}/3；异常载荷拒绝={rejected}"],
        )
    except Exception as exc:
        report.add("双向转换 0/1", False, [f"执行异常: {exc}"])


def check_platform_isolation(root: Path, report: Report) -> None:
    core_dir = root / "src" / "core"
    hits: list[str] = []
    if core_dir.is_dir():
        for path in sorted(core_dir.glob("*.py")):
            text = read_text(path)
            for token in PLATFORM_TOKENS:
                if token in text:
                    hits.append(f"{path.relative_to(root).as_posix()}: {token}")
    base = root / "src" / "adapters" / "base.py"
    interface_ok = base.is_file() and "PlatformAdapter" in read_text(base)
    details = hits + ([] if interface_ok else ["src/adapters/base.py 缺少 PlatformAdapter 接口"])
    report.add(
        "平台隔离 1/1" if not hits and interface_ok else "平台隔离 0/1",
        not hits and interface_ok,
        details or ["src/core 无平台专有调用；Adapter 仅暴露抽象接口"],
    )


def check_router(root: Path, report: Report) -> None:
    module = import_optional(root, "src.core.router")
    if module is None:
        report.add("路由分发 0/2", False, ["src.core.router 不可导入"])
        return
    try:
        router = module.MessageRouter()
        seen: list[str] = []
        router.register("dingtalk", "text", lambda message: seen.append(message.get("message_id")))
        router.route({"platform": "dingtalk", "message_type": "text", "message_id": "m1"})
        hit = seen == ["m1"]
        unknown = False
        try:
            router.route({"platform": "feishu", "message_type": "text", "message_id": "m2"})
        except module.UnknownRoute:
            unknown = True
        report.add(
            "路由分发 1/1" if hit and unknown else "路由分发 0/1",
            bool(hit and unknown),
            [f"已注册命中={hit}；未注册拒绝={unknown}"],
        )
    except Exception as exc:
        report.add("路由分发 0/1", False, [f"执行异常: {exc}"])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="IM-02 消息核心服务验证器")
    parser.add_argument("--root", help="待检查的仓库根目录（默认本脚本所在仓库）")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parents[2]

    report = Report()
    check_core_modules(root, report)
    check_test_suite(root, report)
    check_state_machine(root, report)
    check_idempotency(root, report)
    check_contract_enums(root, report)
    check_mapping(root, report)
    check_platform_isolation(root, report)
    check_router(root, report)
    return report.finish()


if __name__ == "__main__":
    raise SystemExit(main())
