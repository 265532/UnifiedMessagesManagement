"""CL-03 决赛文档渲染器：Markdown → HTML → Chrome headless PDF（纯标准库）。

用途：把 docs/final/决赛完整文档.md 渲染为 PDF 并实测页数（与受保护验证器
check_final_doc.py 同一测量函数）。可复现：报告记录本脚本与完整命令。

用法：python scripts/render_final_doc.py --md docs/final/决赛完整文档.md --pdf docs/final/决赛完整文档.pdf
依赖：本机 Chrome 或 Edge（headless print-to-pdf）；不安装任何第三方包。
"""
from __future__ import annotations

import argparse
import html
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / ".harness" / "scripts"))
from check_final_doc import measure_pdf_pages  # noqa: E402

CSS = """
@page { size: A4; margin: 16mm 15mm; }
* { box-sizing: border-box; }
body { font-family: "Microsoft YaHei", "Noto Sans CJK SC", sans-serif;
       font-size: 10.5pt; line-height: 1.55; color: #1a1a1a; margin: 0; }
h1 { font-size: 17pt; margin: 0 0 8pt; }
h2 { font-size: 13pt; margin: 14pt 0 6pt; page-break-after: avoid;
     border-bottom: 1.2pt solid #2b5aa0; padding-bottom: 3pt; color: #2b5aa0; }
h3 { font-size: 11.5pt; margin: 10pt 0 4pt; page-break-after: avoid; }
p { margin: 4pt 0; text-align: justify; }
blockquote { margin: 6pt 0; padding: 4pt 10pt; background: #f2f6fc;
             border-left: 3pt solid #2b5aa0; font-size: 9.5pt; color: #333; }
table { border-collapse: collapse; width: 100%; font-size: 9pt; margin: 6pt 0;
        page-break-inside: auto; }
th, td { border: 0.6pt solid #999; padding: 3pt 5pt; text-align: left;
         vertical-align: top; }
th { background: #e8eef7; }
tr { page-break-inside: avoid; }
ul, ol { margin: 4pt 0 4pt 18pt; padding: 0; }
li { margin: 2pt 0; }
code { font-family: Consolas, monospace; font-size: 9pt; background: #f4f4f4;
       padding: 0 2pt; }
"""


def inline(text: str) -> str:
    text = html.escape(text, quote=False)
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    return text


def md_to_html(md: str) -> str:
    lines = md.splitlines()
    out: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        if line.startswith("# "):
            out.append(f"<h1>{inline(line[2:])}</h1>")
            i += 1
        elif line.startswith("## "):
            out.append(f"<h2>{inline(line[3:])}</h2>")
            i += 1
        elif line.startswith("### "):
            out.append(f"<h3>{inline(line[4:])}</h3>")
            i += 1
        elif line.startswith(">"):
            block = []
            while i < len(lines) and lines[i].startswith(">"):
                block.append(inline(lines[i].lstrip("> ").rstrip()))
                i += 1
            out.append("<blockquote>" + "<br>".join(block) + "</blockquote>")
        elif line.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(re.fullmatch(r":?-{2,}:?", c) for c in cells):
                    rows.append(cells)
                i += 1
            head, *body = rows
            t = "<table><thead><tr>" + "".join(f"<th>{inline(c)}</th>" for c in head) + "</tr></thead><tbody>"
            for r in body:
                t += "<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r) + "</tr>"
            out.append(t + "</tbody></table>")
        elif re.match(r"^\d+\. ", line):
            items = []
            while i < len(lines) and re.match(r"^\d+\. ", lines[i]):
                items.append(f"<li>{inline(re.sub(r'^\d+\. ', '', lines[i]))}</li>")
                i += 1
            out.append("<ol>" + "".join(items) + "</ol>")
        elif line.startswith("- "):
            items = []
            while i < len(lines) and lines[i].startswith("- "):
                items.append(f"<li>{inline(lines[i][2:])}</li>")
                i += 1
            out.append("<ul>" + "".join(items) + "</ul>")
        else:
            out.append(f"<p>{inline(line)}</p>")
            i += 1
    return ("<!DOCTYPE html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
            f"<style>{CSS}</style></head><body>" + "\n".join(out) + "</body></html>")


def find_browser(explicit: str | None) -> str:
    candidates = [explicit] if explicit else []
    candidates += [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    for c in candidates:
        if c and Path(c).is_file():
            return c
    raise SystemExit("未找到 Chrome/Edge，无法渲染 PDF")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--md", required=True)
    ap.add_argument("--pdf", required=True)
    ap.add_argument("--browser", default=None)
    args = ap.parse_args()

    md_path = Path(args.md)
    pdf_path = Path(args.pdf)
    md = md_path.read_text(encoding="utf-8")
    html_doc = md_to_html(md)

    with tempfile.TemporaryDirectory() as td:
        html_path = Path(td) / "final-doc.html"
        html_path.write_text(html_doc, encoding="utf-8")
        browser = find_browser(args.browser)
        cmd = [browser, "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
               f"--user-data-dir={Path(td) / 'profile'}",
               f"--print-to-pdf={pdf_path.resolve()}", html_path.resolve().as_uri()]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        if proc.returncode != 0 or not pdf_path.is_file():
            print(proc.stdout[-2000:])
            print(proc.stderr[-2000:])
            raise SystemExit(f"渲染失败 exit={proc.returncode}")

    pages, method = measure_pdf_pages(pdf_path.read_bytes())
    print(f"pdf={pdf_path} bytes={pdf_path.stat().st_size}")
    print(f"pages={pages} method={method}")
    return 0 if pages is not None else 1


if __name__ == "__main__":
    raise SystemExit(main())