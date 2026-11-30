#!/usr/bin/env python3
"""IM-03 / IM-04 平台 Adapter 独立验证器（Harness 治理层，非产品代码）。

由 Arch/Super 依据两任务 DoD 与 Dev-Connector 角色规则定义量化阈值；本文件位于
受保护路径，Dev-Connector 无权修改。规则不降低 DoD：真实测试企业收发成功与
M1/M2 证据归档仍是硬性验收条件；**Mock / 静态原型通过不等于 M1/M2 通过**。

用法：
  python .harness/scripts/check_connector.py --platform feishu --min-evidence 1
  python .harness/scripts/check_connector.py --platform dingtalk --min-evidence 1

量化阈值（8 项，任一不满足即退出码 1）：
  1. Adapter 实现文件        1/1 存在、非空、含统一接口标记
  2. 统一接口复用            4/4（normalize / build_send_payload / verify_signature / send）
  3. 离线单测                1/1 存在，含 unittest / assertRaises 与验签、映射、幂等关键字
  4. 无硬编码凭据            1/1（Adapter 与单测均不含明文密钥或 token 赋值）
  5. M1/M2 manifest          5/5（confirmed_by / confirmed_at / platform / environment / 证据分组）
  6. 真实收发成对证据        2/2：receive 与 send 各 >= --min-evidence 个，文件真实且 SHA-256 匹配
  7. 平台返回与语义边界      3/3：平台成功返回码、时间、动作/结果；不得把 Mock 写成真实证据
  8. Mock 与真实分离         1/1：单测标注 Mock、manifest 标注 evidence_type、无 skip 与 ast 可解析

证据哈希口径：文本证据按 CRLF -> LF 规范化后计算 SHA-256，二进制证据按原始字节计算；
manifest 中每个证据项须含 `path` 与 `sha256`。`--root` 仅用于自测夹具。
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
from pathlib import Path

CONNECTOR_SPECS = {
    "feishu": {
        "task": "IM-03",
        "adapter": "connectors/feishu_adapter.py",
        "tests": "tests/test_feishu_adapter.py",
        "manifest": ".harness/evidence/IM-03/manifest.json",
        "success_code": "code=0",
        "channel": "长连接",
    },
    "dingtalk": {
        "task": "IM-04",
        "adapter": "connectors/dingtalk_adapter.py",
        "tests": "tests/test_dingtalk_adapter.py",
        "manifest": ".harness/evidence/IM-04/manifest.json",
        "success_code": "errcode=0",
        "channel": "Stream",
    },
}

INTERFACE_METHODS = ("normalize", "build_send_payload", "verify_signature", "send")
TEST_TOKENS = ("verify_signature", "signature", "normalize", "duplicate", "token")
MANIFEST_FIELDS = ("confirmed_by", "confirmed_at", "platform", "environment", "evidence_type")
SECRET_ASSIGNMENT = re.compile(
    r"(?i)(app[_-]?secret|client[_-]?secret|access[_-]?token|webhook[_-]?secret|"
    r"encrypt[_-]?key)\s*[:=]\s*['\"][^'\"\s]{8,}['\"]"
)
PLACEHOLDER_MARKERS = ("替换", "TODO", "REPLACE", "<待")
SKIP_TOKENS = ("@unittest.skip", "skipTest", "pass  #")
MOCK_AS_REAL = ("mock 已验证真实", "Mock 即真实平台", "静态原型证明连通")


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
        print(f"connector check: {'PASS' if passed == total else 'FAIL'} ({passed}/{total} 项通过)")
        return 0 if passed == total else 1


def read_text(path: Path) -> str:
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8", errors="ignore")


def evidence_sha256(path: Path) -> str:
    data = path.read_bytes()
    if b"\0" not in data and path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".gif", ".webp", ".pdf"}:
        data = data.replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


def load_manifest(root: Path, relative: str) -> dict | None:
    text = read_text(root / relative)
    if not text:
        return None
    try:
        data = json.loads(text)
        return data if isinstance(data, dict) else None
    except json.JSONDecodeError:
        return None


def check_adapter(root: Path, spec: dict, report: Report) -> None:
    path = root / spec["adapter"]
    text = read_text(path)
    ok = bool(text) and "PlatformAdapter" in text
    report.add(
        "Adapter 实现 1/1" if ok else "Adapter 实现 0/1", ok,
        [] if ok else [f"缺失或缺少统一接口标记: {spec['adapter']}"],
    )


def check_interface(text: str, report: Report) -> None:
    matched = [name for name in INTERFACE_METHODS if f"def {name}" in text]
    report.add(
        f"统一接口复用 {len(matched)}/{len(INTERFACE_METHODS)}",
        len(matched) == len(INTERFACE_METHODS),
        [f"未实现方法: {name}" for name in INTERFACE_METHODS if name not in matched],
    )


def check_tests(root: Path, spec: dict, report: Report) -> None:
    path = root / spec["tests"]
    text = read_text(path)
    missing = [token for token in ("unittest", "assertRaises") if token not in text]
    missing += [f"场景:{token}" for token in TEST_TOKENS if token not in text]
    ok = bool(text) and not missing
    report.add(
        "离线单测 1/1" if ok else "离线单测 0/1", ok,
        [f"缺少: {item}" for item in missing] if missing else [],
    )


def check_no_secrets(root: Path, spec: dict, report: Report) -> None:
    existing = [relative for relative in (spec["adapter"], spec["tests"])
                if (root / relative).is_file()]
    if len(existing) < 2:
        report.add("无硬编码凭据 0/1", False, ["Adapter 与单测文件尚未齐备，无法判定"])
        return
    hits: list[str] = []
    for relative in existing:
        path = root / relative
        for number, line in enumerate(read_text(path).splitlines(), 1):
            if SECRET_ASSIGNMENT.search(line):
                hits.append(f"{relative}:{number} 疑似明文凭据")
    report.add(
        "无硬编码凭据 1/1" if not hits else "无硬编码凭据 0/1",
        not hits, hits,
    )


def check_manifest(manifest: dict | None, spec: dict, report: Report) -> None:
    if manifest is None:
        report.add("M1/M2 manifest 0/5", False, [f"缺失或不可解析: {spec['manifest']}"])
        return
    missing = [field for field in MANIFEST_FIELDS if not manifest.get(field)]
    confirmed_by = str(manifest.get("confirmed_by", ""))
    if confirmed_by and any(marker in confirmed_by for marker in PLACEHOLDER_MARKERS):
        missing.append("confirmed_by 为占位符")
    if manifest.get("platform") and manifest.get("platform") not in CONNECTOR_SPECS:
        missing.append("platform 取值非法")
    matched = sum(1 for field in MANIFEST_FIELDS if manifest.get(field))
    report.add(
        f"M1/M2 manifest {matched}/{len(MANIFEST_FIELDS)}",
        not missing,
        [f"缺少或非法: {field}" for field in missing],
    )


def check_evidence_files(root: Path, manifest: dict | None, minimum: int, report: Report) -> None:
    if manifest is None:
        report.add("真实收发成对证据 0/2", False, ["manifest 不可用"])
        return
    checks: list[bool] = []
    details: list[str] = []
    for group in ("receive", "send"):
        entries = manifest.get(group) or []
        if not isinstance(entries, list):
            entries = []
        valid = 0
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            relative = entry.get("path", "")
            expected = entry.get("sha256", "")
            path = root / relative
            if not relative or not path.is_file() or path.stat().st_size == 0:
                details.append(f"{group}: 证据文件缺失 {relative}")
                continue
            if not expected or evidence_sha256(path) != expected:
                details.append(f"{group}: 哈希不匹配 {relative}")
                continue
            valid += 1
        ok = valid >= minimum
        checks.append(ok)
        details.append(f"{group}: 有效证据 {valid} 个（阈值 {minimum}）")
    report.add(
        f"真实收发成对证据 {sum(checks)}/2", all(checks), details,
    )


def check_platform_semantics(manifest: dict | None, spec: dict, report: Report) -> None:
    if manifest is None:
        report.add("平台返回与语义边界 0/3", False, ["manifest 不可用"])
        return
    text = json.dumps(manifest, ensure_ascii=False)
    tokens = {
        "平台成功返回码": spec["success_code"],
        "交互时间": "occurred_at",
        "动作与结果": "result",
    }
    matched = [name for name, token in tokens.items() if token in text]
    vague = [word for word in MOCK_AS_REAL if word in text]
    report.add(
        f"平台返回与语义边界 {len(matched)}/3",
        len(matched) == 3 and not vague,
        [f"缺少: {name}" for name in tokens if name not in matched]
        + [f"把 Mock 当真实证据: {word}" for word in vague],
    )


def check_mock_separation(root: Path, spec: dict, test_text: str, manifest: dict | None, report: Report) -> None:
    details: list[str] = []
    if "mock" not in test_text.lower():
        details.append("单测未标注 Mock 用例")
    if manifest is None or str(manifest.get("evidence_type", "")).lower() not in {"real", "platform"}:
        details.append("manifest 未把证据标注为 real / platform")
    for relative in (spec["tests"],):
        path = root / relative
        text = read_text(path)
        if text:
            for token in SKIP_TOKENS:
                if token in text:
                    details.append(f"{relative}: {token}")
            try:
                ast.parse(text, filename=str(path))
            except SyntaxError as exc:
                details.append(f"{relative}: 语法错误 {exc}")
        else:
            details.append(f"{relative}: 不可解析")
    report.add(
        "Mock 与真实分离 1/1" if not details else "Mock 与真实分离 0/1",
        not details, details,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="IM-03 / IM-04 平台 Adapter 验证器")
    parser.add_argument("--platform", required=True, choices=sorted(CONNECTOR_SPECS))
    parser.add_argument("--min-evidence", type=int, default=1, help="收/发各自最少真实证据数")
    parser.add_argument("--root", help="待检查的仓库根目录（默认本脚本所在仓库）")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parents[2]
    spec = CONNECTOR_SPECS[args.platform]

    report = Report()
    adapter_text = read_text(root / spec["adapter"])
    test_text = read_text(root / spec["tests"])
    manifest = load_manifest(root, spec["manifest"])

    check_adapter(root, spec, report)
    check_interface(adapter_text, report)
    check_tests(root, spec, report)
    check_no_secrets(root, spec, report)
    check_manifest(manifest, spec, report)
    check_evidence_files(root, manifest, args.min_evidence, report)
    check_platform_semantics(manifest, spec, report)
    check_mock_separation(root, spec, test_text, manifest, report)
    return report.finish()


if __name__ == "__main__":
    raise SystemExit(main())
