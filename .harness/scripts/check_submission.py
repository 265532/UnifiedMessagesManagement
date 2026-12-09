#!/usr/bin/env python3
"""QA-04 初赛提交包完整性核查独立验证器（Harness 治理层，非产品代码）。

由 Arch/Super 依据 QA-04 DoD（设计文档、可行性、验证证据、可运行源码四项齐备；
远程仓库链接与提交历史由人工复核）、docs/index.md 的 G4 通过条件与 QA-Agent
角色规则定义；本文件位于受保护路径，QA-Agent 无权修改。

范围口径（2026-11-26 用户裁决，不得重新引入）：DS-07 已删除，初赛文档以 DOCX
为准，不要求 PDF 成品与页数实测；本验证器不含任何 PDF / 页数判定。

量化阈值（8 项，全部硬性；任一不满足即退出码 1）：
  1. 四项交付物         4/4：设计文档精简版.docx / 可行性分析.docx / 05_初步验证.docx
                             （ZIP 魔数校验）+ 代码仓库与运行说明.md，存在且非空
  2. 验证证据链         3/3：PREP-03 manifest、QA-03 走查证据 JSON（steps 非空）、
                             QA-03 走查报告，存在且可解析
  3. 源码可运行入口     4/4：runtime serve、双平台 Adapter、web/package.json、
                             compose + README 一键启动说明
  4. 提交清单与哈希绑定 1/1：.harness/evidence/QA-04/submission-manifest.json
                             覆盖 design/feasibility/validation/source 四类，
                             每类 >=1 个文件且登记 SHA-256 与实际文件全部一致
  5. 远程仓库人工复核   1/1：manifest.remote 含 GitHub/Gitee URL、branch、
                             commit（须能在本地 git 历史解析）、reviewed_by、
                             reviewed_at；复核人由真人签署，AI 不得代填
  6. 核查报告与绑定     1/1：docs/testing/submission-check-report.md 含命令/退出码/
                             环境/证据路径/四项/人工复核，登记 manifest SHA-256
                             与实际一致，明确验证器不访问远程、以人工复核为准
  7. 提交包凭据扫描     0 处：release/ 全部文本文件与 manifest 无凭据字面量
  8. 提交清单与说明     2/2：00_提交清单.xlsx 有效（ZIP 魔数）；运行说明含仓库
                             链接与 docker compose up，且不再声称实现未完成

边界说明：
- 本验证器**不访问远程仓库、不执行 push**；「源码已推 GitHub/Gitee 含提交历史」
  由真人复核后在 manifest.remote 签署，verify 时须 --human-approved-by（真人
  姓名），AI 不得代填复核人或虚构远程状态。
- 第 5 项的本地 git 解析只证明「登记的 commit 存在于本地历史」，不证明远端
  已包含该 commit；远端一致性以人工复核记录为准。
- 只用 Python 标准库（git 命令用于本地历史解析），跨平台、可重跑；--root 仅
  用于自测夹具。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path

MIN_ITEMS = 4

ITEM_FILES = {
    "design": "docs/submissions/release/06_其他/设计文档精简版.docx",
    "feasibility": "docs/submissions/release/06_其他/可行性分析.docx",
    "validation": "docs/submissions/release/05_初步验证.docx",
    "source": "docs/submissions/release/06_其他/代码仓库与运行说明.md",
}
DOCX_ITEMS = ("design", "feasibility", "validation")
EVIDENCE_CHAIN = (
    ".harness/evidence/PREP-03/manifest.json",
    ".harness/evidence/QA-03/e2e-walkthrough.json",
    "docs/testing/e2e-walkthrough.md",
)
MANIFEST_FILE = ".harness/evidence/QA-04/submission-manifest.json"
REPORT_FILE = "docs/testing/submission-check-report.md"
CHECKLIST_FILE = "docs/submissions/release/00_提交清单.xlsx"
REPORT_FIELDS = ("命令", "退出码", "环境", "证据路径", "四项", "人工复核")
STALE_CLAIMS = ("列入后续实现验证计划", "后续实现完成后")
REMOTE_URL = re.compile(r"^https://(?:github\.com|gitee\.com)/[^\s]+")
COMMIT_HASH = re.compile(r"^[0-9a-f]{7,40}$")
HARDCODED_CREDENTIAL = re.compile(
    r"(?i)(?:app[_-]?secret|client[_-]?secret|access[_-]?token|api[_-]?key|"
    r"encrypt[_-]?key|aes[_-]?key|verification[_-]?token)[\"']?\s*[:=]\s*"
    r"['\"]?[A-Za-z0-9_\-]{16,}['\"]?"
)
TEXT_SUFFIXES = {".md", ".txt", ".json"}
ZIP_MAGIC = b"PK\x03\x04"


class Report:
    def __init__(self) -> None:
        self.items: list[tuple[str, bool, list[str]]] = []

    def add(self, label: str, ok: bool, details: list[str] | None = None) -> None:
        self.items.append((label, bool(ok), details or []))

    def checks(self, label: str, checks: list[tuple[str, bool]]) -> None:
        passed = sum(1 for _, ok in checks if ok)
        self.add(
            f"{label} {passed}/{len(checks)}",
            passed == len(checks),
            [name for name, ok in checks if not ok],
        )

    def finish(self) -> int:
        passed = sum(1 for _, ok, _ in self.items if ok)
        for label, ok, details in self.items:
            print(f"[{'PASS' if ok else 'FAIL'}] {label}")
            for detail in details:
                print(f"       - {detail}")
        total = len(self.items)
        print(f"QA-04 submission check: {'PASS' if passed == total else 'FAIL'} ({passed}/{total} 项通过)")
        return 0 if passed == total else 1


def read_text(path: Path) -> str:
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8", errors="ignore")


def is_zip(path: Path) -> bool:
    if not path.is_file():
        return False
    with path.open("rb") as handle:
        return handle.read(4) == ZIP_MAGIC


def check_items(root: Path, report: Report) -> None:
    details: list[str] = []
    present = 0
    for category, relative in ITEM_FILES.items():
        path = root / relative
        if not path.is_file() or path.stat().st_size == 0:
            details.append(f"缺失或为空: {relative}")
            continue
        if category in DOCX_ITEMS and not is_zip(path):
            details.append(f"{relative}: 不是有效 DOCX（ZIP 魔数不符）")
            continue
        present += 1
    report.add(f"四项交付物 {present}/{len(ITEM_FILES)}", present == len(ITEM_FILES), details)


def check_evidence_chain(root: Path, report: Report) -> None:
    details: list[str] = []
    present = 0
    for relative in EVIDENCE_CHAIN:
        path = root / relative
        text = read_text(path)
        if not text:
            details.append(f"缺失或为空: {relative}")
            continue
        if path.suffix == ".json":
            try:
                data = json.loads(text)
            except json.JSONDecodeError as exc:
                details.append(f"{relative}: JSON 解析失败 {exc}")
                continue
            if "QA-03" in relative and not data.get("steps"):
                details.append(f"{relative}: steps 为空，走查证据不完整")
                continue
        present += 1
    report.add(f"验证证据链 {present}/{len(EVIDENCE_CHAIN)}", present == len(EVIDENCE_CHAIN), details)


def check_source_entry(root: Path, report: Report) -> None:
    serve = read_text(root / "src/runtime/serve.py")
    adapters = all(
        (root / f"connectors/{name}_adapter.py").is_file()
        for name in ("dingtalk", "feishu")
    )
    checks = [
        ("runtime serve 入口存在且装配 uvicorn", bool(serve) and "uvicorn" in serve),
        ("钉钉与飞书 Adapter 均在 connectors/", adapters),
        ("web/package.json 存在", (root / "web/package.json").is_file()),
        ("compose 存在且 README 含一键启动", (root / "docker-compose.yml").is_file()
         and "docker compose up" in read_text(root / "README.md")),
    ]
    report.checks("源码可运行入口", checks)


def load_manifest(root: Path) -> tuple[dict, str, str]:
    path = root / MANIFEST_FILE
    text = read_text(path)
    if not text:
        return {}, "", f"缺失或为空: {MANIFEST_FILE}"
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        return {}, digest, f"JSON 解析失败: {exc}"
    if not isinstance(data, dict):
        return {}, digest, "manifest 顶层必须是对象"
    return data, digest, ""


def check_manifest_items(root: Path, manifest: dict, load_error: str, minimum: int, report: Report) -> None:
    details: list[str] = [load_error] if load_error else []
    if manifest:
        items = manifest.get("items")
        entries = [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []
        by_category = {str(item.get("category")): item for item in entries}
        for category in ITEM_FILES:
            entry = by_category.get(category)
            if entry is None:
                details.append(f"清单缺少类别: {category}")
                continue
            files = entry.get("files")
            files = [item for item in files if isinstance(item, dict)] if isinstance(files, list) else []
            if len(files) < 1:
                details.append(f"{category}: 未登记任何文件")
            for item in files:
                relative = str(item.get("path") or "")
                path = root / relative
                if not relative or not path.is_file():
                    details.append(f"{category}: 登记文件缺失 {relative or '<空路径>'}")
                    continue
                actual = hashlib.sha256(path.read_bytes()).hexdigest()
                if item.get("sha256") != actual:
                    details.append(f"{category}: SHA-256 不一致 {relative}")
        if len(by_category) < minimum:
            details.append(f"清单类别数 {len(by_category)} < {minimum}")
    report.add("提交清单与哈希绑定 1/1" if not details else "提交清单与哈希绑定 0/1", not details, details)


def check_remote_review(root: Path, manifest: dict, report: Report) -> None:
    details: list[str] = []
    remote = manifest.get("remote") if isinstance(manifest.get("remote"), dict) else {}
    if not remote:
        details.append("manifest.remote 缺失（远程仓库链接与提交历史须由人工复核后登记）")
    url = str(remote.get("url") or "")
    branch = str(remote.get("branch") or "")
    commit = str(remote.get("commit") or "")
    if not REMOTE_URL.match(url):
        details.append("remote.url 必须是 https://github.com/ 或 https://gitee.com/ 仓库链接")
    if not branch.strip():
        details.append("remote.branch 缺失")
    if not COMMIT_HASH.match(commit):
        details.append("remote.commit 必须是 7~40 位十六进制提交哈希")
    else:
        result = subprocess.run(
            ["git", "rev-parse", "--verify", "--quiet", f"{commit}^{{commit}}"],
            cwd=root, capture_output=True, text=True,
        )
        if result.returncode != 0:
            details.append(f"remote.commit {commit} 无法在本地 git 历史解析")
    for field in ("reviewed_by", "reviewed_at"):
        value = remote.get(field)
        if not isinstance(value, str) or not value.strip():
            details.append(f"remote.{field} 缺失（须由真人复核签署，AI 不得代填）")
    report.add("远程仓库人工复核 1/1" if not details else "远程仓库人工复核 0/1", not details, details)


def check_report(root: Path, digest: str, report: Report) -> None:
    text = read_text(root / REPORT_FILE)
    details = [f"缺少字段: {field}" for field in REPORT_FIELDS if field not in text]
    if not digest:
        details.append("manifest 缺失，无法核对 SHA-256")
    elif digest not in text:
        details.append("报告登记的 manifest SHA-256 与实际文件不一致")
    if not all(token in text for token in ("远程", "人工复核")) or not (
        "不访问" in text or "不等于" in text
    ):
        details.append("必须明确：验证器不访问远程仓库，远端状态以人工复核为准")
    report.add("核查报告与绑定 1/1" if not details else "核查报告与绑定 0/1", not details, details)


def check_credentials(root: Path, report: Report) -> None:
    hits: list[str] = []
    targets: list[Path] = []
    release = root / "docs/submissions/release"
    if release.is_dir():
        targets.extend(
            path for path in sorted(release.rglob("*"))
            if path.is_file() and path.suffix.lower() in TEXT_SUFFIXES
        )
    manifest_path = root / MANIFEST_FILE
    if manifest_path.is_file():
        targets.append(manifest_path)
    for path in targets:
        if path.stat().st_size > 1_000_000:
            continue
        for number, line in enumerate(read_text(path).splitlines(), 1):
            if HARDCODED_CREDENTIAL.search(line):
                hits.append(f"{path.relative_to(root).as_posix()}:{number}")
    report.add(
        "提交包凭据扫描 0 处",
        not hits,
        [f"命中位置: {', '.join(hits)}"] if hits else ["已扫描 release/ 文本文件与 submission-manifest.json"],
    )


def check_checklist_and_readme(root: Path, report: Report) -> None:
    readme = read_text(root / ITEM_FILES["source"])
    stale = [claim for claim in STALE_CLAIMS if claim in readme]
    checks = [
        ("00_提交清单.xlsx 存在且为有效 ZIP", is_zip(root / CHECKLIST_FILE)),
        ("运行说明含仓库链接与 docker compose up，且无过时实现声明",
         ("github.com" in readme or "gitee.com" in readme)
         and "docker compose up" in readme and not stale),
    ]
    report.checks("提交清单与说明", checks)
    if stale:
        print(f"       · 运行说明中的过时声明: {', '.join(stale)}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="QA-04 初赛提交包完整性核查验证器")
    parser.add_argument("--root", help="待检查的仓库根目录（默认本脚本所在仓库）")
    parser.add_argument("--min-items", type=int, default=MIN_ITEMS)
    args = parser.parse_args(argv)
    if args.min_items != len(ITEM_FILES):
        parser.error(f"--min-items 必须为 {len(ITEM_FILES)}（G4 四项交付物，不得裁剪）")
    root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parents[2]

    report = Report()
    check_items(root, report)
    check_evidence_chain(root, report)
    check_source_entry(root, report)
    manifest, digest, load_error = load_manifest(root)
    check_manifest_items(root, manifest, load_error, args.min_items, report)
    check_remote_review(root, manifest, report)
    check_report(root, digest, report)
    check_credentials(root, report)
    check_checklist_and_readme(root, report)
    return report.finish()


if __name__ == "__main__":
    raise SystemExit(main())
