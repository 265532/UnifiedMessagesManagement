#!/usr/bin/env python3
"""CL-03 决赛完整文档独立验证器（Harness 治理层，非产品代码）。

由 Super 依据 CL-03 DoD（不超过 15 页；含闭环、架构交互、接口、表结构、部署指南
与 AI 集成说明；无冗余堆叠）与 Owner 2026-12-14 格式裁决（Markdown 源 + 渲染 PDF
双交付，实测 PDF 页数）定义；本文件位于受保护路径，Dev/RA 无权修改。

量化阈值（8 项，全部硬性；任一不满足即退出码 1）：
  1. 双交付物           2/2：docs/final/决赛完整文档.md 存在、>= --min-chars 字符、
                             标注任务号 CL-03；docs/final/决赛完整文档.pdf 存在且
                             %PDF- 魔数与 %%EOF 完整
  2. 实测页数           1/1：纯标准库解析 PDF Pages 树 /Count，并与可见 /Type /Page
                             页对象数交叉核验；1 <= 页数 <= --max-pages。测量方法与
                             结果须登记于证据 JSON（第 5 项核对）。不做字符数代理。
  3. 必备章节           6/6：闭环 / 架构交互 / 接口 / 表结构 / 部署指南 / AI 集成
                             各有一个 Markdown 标题，且每节正文 >= --min-section-chars
                             字符（防空标题）
  4. 无冗余堆叠         2/2（量化代理口径，如实标注）：总字符 <= --max-chars；
                             重复段落占比 <= 10%（规范化后的非空正文段落）。
                             冗余的最终判断属人工评审，本项只是可重跑代理。
  5. 证据绑定           3/3：.harness/evidence/CL-03/final-doc.json 可解析；
                             登记的 md/pdf SHA-256 与实际文件字节一致；
                             pages/method/sections 齐全且 pages 与本验证器实测一致
  6. 如实边界           2/2：文档含存储边界（运行时 MySQL 已切换、SQLite 仅离线/演示、
                             Redis 尚未接入）与回执边界（「已回复」不等于「平台已确认」语义：
                             主动查询未实现/人工确认/遗留缺口之一）
  7. AI 集成说明        3/3：AI 章节含供应商/模型「切换」、异常「降级」、
                             以及如实状态（未实现/规划/PROD-06 之一，不得冒充已实现）
  8. 报告与红线         4/4：docs/testing/cl03-final-doc-report.md 六字段
                             （命令/退出码/用例数/环境/证据路径/阈值）齐全；
                             报告登记证据 JSON 的 SHA-256 与实际一致；
                             md/报告硬编码凭据 0 处；报告含「实测」与「代理」口径声明

边界说明：
- PDF 页数用标准库实测（Pages /Count + 可见页对象交叉核验）；若页对象位于压缩
  对象流内不可见，仅采 /Count 并在 method 如实标注「交叉核验不可用」。两信号
  均可见但不一致时判 FAIL，不猜测。
- 渲染工具链由实施阶段选择；本验证器只测量交付的 PDF，不执行渲染、不重跑构建。
- 只用 Python 标准库，跨平台、可重跑；--root 仅用于自测夹具。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

MAX_PAGES = 15
MIN_CHARS = 6000
MAX_CHARS = 30000
MIN_SECTION_CHARS = 200
MAX_DUP_RATIO = 0.10

CL03_SPEC = {
    "task": "CL-03",
    "format_ruling": "Owner 2026-12-14：Markdown 源 + 渲染 PDF 双交付，实测 PDF 页数 <= 15",
    "md": "docs/final/决赛完整文档.md",
    "pdf": "docs/final/决赛完整文档.pdf",
    "evidence": ".harness/evidence/CL-03/final-doc.json",
    "report": "docs/testing/cl03-final-doc-report.md",
    "sections": ("闭环", "架构交互", "接口", "表结构", "部署指南", "AI 集成"),
    "report_fields": ("命令", "退出码", "用例数", "环境", "证据路径", "阈值"),
}

HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
HARDCODED_CREDENTIAL = re.compile(
    r"(?i)(?:app[_-]?secret|client[_-]?secret|access[_-]?token|api[_-]?key|"
    r"encrypt[_-]?key|aes[_-]?key|verification[_-]?token|password)[\"']?\s*[:=]\s*"
    r"['\"][^'\"\s]{8,}['\"]"
)
PAGES_COUNT = re.compile(rb"/Type\s*/Pages\b(.{0,400}?)/Count\s+(\d+)", re.DOTALL)
COUNT_THEN_TYPE = re.compile(rb"/Count\s+(\d+)(.{0,400}?)/Type\s*/Pages\b", re.DOTALL)
PAGE_OBJ = re.compile(rb"/Type\s*/Page\b(?!s)")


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
        print(f"cl03 final doc check: {'PASS' if passed == total else 'FAIL'} ({passed}/{total} 项通过)")
        return 0 if passed == total else 1


def read_text(path: Path) -> str:
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8", errors="ignore")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def measure_pdf_pages(data: bytes) -> tuple[int | None, str]:
    """纯标准库实测 PDF 页数。返回 (页数, 方法说明)；不可测返回 (None, 原因)。"""
    if not data.startswith(b"%PDF-"):
        return None, "缺少 %PDF- 魔数"
    if b"%%EOF" not in data[-2048:]:
        return None, "缺少 %%EOF 结尾"
    counts = [int(m.group(2)) for m in PAGES_COUNT.finditer(data)]
    counts += [int(m.group(1)) for m in COUNT_THEN_TYPE.finditer(data)]
    counts = [c for c in counts if c > 0]
    page_objs = len(PAGE_OBJ.findall(data))
    if not counts:
        return None, "未找到 Pages 树 /Count（可能为压缩对象流且无法标准库解析）"
    root_count = max(counts)
    if page_objs > 0:
        if page_objs != root_count:
            return None, f"/Count={root_count} 与可见页对象数={page_objs} 不一致，拒绝猜测"
        return root_count, "Pages /Count 与 /Type /Page 页对象数交叉核验一致"
    return root_count, "Pages /Count（页对象位于压缩对象流，交叉核验不可用，如实标注）"


def section_body(md: str, keyword: str) -> str:
    lines = md.splitlines()
    start = None
    level = 0
    for index, line in enumerate(lines):
        match = HEADING.match(line)
        if match and keyword in match.group(2):
            start = index + 1
            level = len(match.group(1))
            break
    if start is None:
        return ""
    body: list[str] = []
    for line in lines[start:]:
        match = HEADING.match(line)
        if match and len(match.group(1)) <= level:
            break
        body.append(line)
    return "\n".join(body)


def check_deliverables(root: Path, md: str, min_chars: int, report: Report) -> None:
    pdf_path = root / CL03_SPEC["pdf"]
    pdf_ok = False
    detail = f"缺失或非法: {CL03_SPEC['pdf']}"
    if pdf_path.is_file():
        data = pdf_path.read_bytes()
        if data.startswith(b"%PDF-") and b"%%EOF" in data[-2048:]:
            pdf_ok = True
        else:
            detail = "PDF 魔数或 %%EOF 不完整"
    md_ok = bool(md) and len(md) >= min_chars and "CL-03" in md
    checks = [
        (f"Markdown 源存在且 >={min_chars} 字符并标注 CL-03（实际 {len(md)}）", md_ok),
        (f"PDF 交付物合法（{detail}）" if not pdf_ok else "PDF 交付物合法", pdf_ok),
    ]
    report.checks("双交付物", checks)


def check_pages(root: Path, max_pages: int, report: Report) -> None:
    pdf_path = root / CL03_SPEC["pdf"]
    pages, method = (None, "PDF 缺失")
    if pdf_path.is_file():
        pages, method = measure_pdf_pages(pdf_path.read_bytes())
    ok = pages is not None and 1 <= pages <= max_pages
    label = f"实测页数 {pages if pages is not None else '?'}/{max_pages}"
    details = [] if ok else [f"页数不可测或超限: {method}"]
    report.add(label, ok, details)


def check_sections(md: str, min_section: int, report: Report) -> None:
    headings = [m.group(2) for line in md.splitlines() if (m := HEADING.match(line))]
    checks = []
    for keyword in CL03_SPEC["sections"]:
        has_heading = any(keyword in heading for heading in headings)
        body = section_body(md, keyword)
        ok = has_heading and len(body.strip()) >= min_section
        detail = f"章节「{keyword}」"
        if not has_heading:
            detail += "（缺标题）"
        elif len(body.strip()) < min_section:
            detail += f"（正文 {len(body.strip())} < {min_section} 字符）"
        checks.append((detail, ok))
    report.checks("必备章节", checks)


def check_redundancy(md: str, max_chars: int, report: Report) -> None:
    paragraphs = []
    in_code = False
    for line in md.splitlines():
        if line.strip().startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        stripped = line.strip()
        if not stripped or HEADING.match(stripped) or stripped.startswith("|"):
            continue
        paragraphs.append(re.sub(r"\s+", "", stripped))
    dup_ratio = 0.0
    if paragraphs:
        seen: dict[str, int] = {}
        for para in paragraphs:
            seen[para] = seen.get(para, 0) + 1
        duplicated = sum(count - 1 for count in seen.values() if count > 1)
        dup_ratio = duplicated / len(paragraphs)
    checks = [
        (f"总字符 {len(md)} <= {max_chars}", len(md) <= max_chars),
        (f"重复段落占比 {dup_ratio:.1%} <= {MAX_DUP_RATIO:.0%}（代理口径）", dup_ratio <= MAX_DUP_RATIO),
    ]
    report.checks("无冗余堆叠", checks)


def check_evidence(root: Path, md: str, report: Report) -> None:
    path = root / CL03_SPEC["evidence"]
    checks: list[tuple[str, bool]] = []
    data = None
    try:
        data = json.loads(read_text(path))
        checks.append(("证据 JSON 可解析", True))
    except (json.JSONDecodeError, TypeError):
        checks.append(("证据 JSON 可解析（缺失或非法）", False))
    if isinstance(data, dict):
        md_path = root / CL03_SPEC["md"]
        pdf_path = root / CL03_SPEC["pdf"]
        hashes = data.get("sha256", {})
        hash_ok = (
            isinstance(hashes, dict)
            and md_path.is_file() and hashes.get("md") == sha256(md_path)
            and pdf_path.is_file() and hashes.get("pdf") == sha256(pdf_path)
        )
        checks.append(("md/pdf SHA-256 与实际字节一致", hash_ok))
        pages, _ = measure_pdf_pages(pdf_path.read_bytes()) if pdf_path.is_file() else (None, "")
        meta_ok = (
            isinstance(data.get("pages"), int)
            and bool(data.get("method"))
            and isinstance(data.get("sections"), list)
            and data.get("pages") == pages
        )
        checks.append(("pages/method/sections 齐全且 pages 与实测一致", meta_ok))
    else:
        checks.append(("md/pdf SHA-256 与实际字节一致", False))
        checks.append(("pages/method/sections 齐全且 pages 与实测一致", False))
    report.checks("证据绑定", checks)


def check_boundaries(md: str, report: Report) -> None:
    # 2026-12-19 ADR-0006：运行时切换 MySQL，SQLite 仅保留离线单测与演示；Redis 仍未接入
    storage = (
        "MySQL" in md
        and "SQLite" in md
        and any(token in md for token in ("运行时数据库为 MySQL", "已切换接入", "MySQL 运行时切换"))
        and any(token in md for token in ("SQLite 仅", "仅保留用于离线单测", "仅用于离线单测"))
        and any(token in md for token in ("尚未使用 Redis", "Redis 尚未接入"))
    )
    receipt = any(token in md for token in ("主动查询", "人工确认", "遗留缺口")) and any(
        token in md for token in ("不等于", "未实现", "半自动", "不代表")
    )
    checks = [
        ("存储边界（运行时 MySQL 已切换、SQLite 仅离线/演示、Redis 尚未接入 如实声明）", storage),
        ("回执边界（已回复不等于平台已确认）", receipt),
    ]
    report.checks("如实边界", checks)


def check_ai_section(md: str, report: Report) -> None:
    body = section_body(md, "AI 集成")
    checks = [
        ("AI 章节含供应商/模型「切换」", "切换" in body),
        ("AI 章节含异常「降级」", "降级" in body),
        ("AI 章节如实状态（未实现/规划/PROD-06）", any(t in body for t in ("未实现", "规划", "PROD-06"))),
    ]
    report.checks("AI 集成说明", checks)


def check_report(root: Path, md: str, report: Report) -> None:
    text = read_text(root / CL03_SPEC["report"])
    fields_ok = all(field in text for field in CL03_SPEC["report_fields"])
    evidence_path = root / CL03_SPEC["evidence"]
    hash_ok = evidence_path.is_file() and sha256(evidence_path) in text
    hits = [
        f"{name}:{number}"
        for name, content in (("md", md), ("report", text))
        for number, line in enumerate(content.splitlines(), 1)
        if HARDCODED_CREDENTIAL.search(line)
    ]
    caliber_ok = "实测" in text and "代理" in text
    checks = [
        ("报告六字段齐全", fields_ok),
        ("报告登记证据 JSON SHA-256 且一致", hash_ok),
        (f"硬编码凭据 0 处（命中: {hits or '无'}）", not hits),
        ("报告含「实测」与「代理」口径声明", caliber_ok),
    ]
    report.checks("报告与红线", checks)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CL-03 决赛完整文档验证器")
    parser.add_argument("--root", help="待检查的仓库根目录（默认本脚本所在仓库）")
    parser.add_argument("--max-pages", type=int, default=MAX_PAGES)
    parser.add_argument("--min-chars", type=int, default=MIN_CHARS)
    parser.add_argument("--max-chars", type=int, default=MAX_CHARS)
    parser.add_argument("--min-section-chars", type=int, default=MIN_SECTION_CHARS)
    args = parser.parse_args(argv)
    if min(args.max_pages, args.min_chars, args.max_chars, args.min_section_chars) <= 0:
        parser.error("阈值必须为正整数")
    root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parents[2]
    md = read_text(root / CL03_SPEC["md"])

    report = Report()
    check_deliverables(root, md, args.min_chars, report)
    check_pages(root, args.max_pages, report)
    check_sections(md, args.min_section_chars, report)
    check_redundancy(md, args.max_chars, report)
    check_evidence(root, md, report)
    check_boundaries(md, report)
    check_ai_section(md, report)
    check_report(root, md, report)
    return report.finish()


if __name__ == "__main__":
    raise SystemExit(main())