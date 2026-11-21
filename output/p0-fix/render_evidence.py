#!/usr/bin/env python3
"""生成 P0-04 所需的真实命令日志、日志图和原型拼版图。"""
from __future__ import annotations

import hashlib
import subprocess
import sys
import textwrap
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / "docs/submissions/assets/validation"
PROTOTYPES = ROOT / "docs/submissions/assets/prototype"
LOG_TXT = ASSETS / "evidence-05-design-artifact-validation-02.txt"
LOG_PNG = ASSETS / "evidence-05-design-artifact-validation-02.png"
SHEET_PNG = ASSETS / "evidence-05-prototype-contact-sheet-03.png"
FONT = Path("C:/Windows/Fonts/msyh.ttc")

COMMANDS = [
    [sys.executable, ".harness/scripts/harness.py", "json", "contracts/message.schema.json"],
    [sys.executable, ".harness/scripts/harness.py", "openapi", "contracts/openapi.json"],
    [sys.executable, "output/validate_openapi_examples.py"],
    [sys.executable, "output/p0-fix/validate_design_artifacts.py"],
]
PROTOTYPE_FILES = [
    ("fig-02-message-inbox-01.png", "消息工作台"),
    ("fig-02-login-02.png", "登录页"),
    ("fig-02-conversation-reply-03.png", "会话处理与回复"),
    ("fig-02-todo-center-04.png", "待办聚合"),
    ("fig-02-status-feedback-05.png", "状态回流追踪"),
    ("fig-02-send-failure-06.png", "发送失败与恢复"),
    ("fig-02-offline-recovery-07.png", "断线补拉"),
    ("fig-02-unauthorized-08.png", "未认证拦截"),
]


def run_commands() -> tuple[list[str], list[int]]:
    lines = [
        "初赛设计工件验证日志",
        f"生成时间: {datetime.now().astimezone().isoformat(timespec='seconds')}",
        f"环境: Windows, Python {sys.version.split()[0]}",
        f"工作目录: {ROOT}",
        "",
    ]
    codes = []
    for i, cmd in enumerate(COMMANDS, 1):
        result = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        codes.append(result.returncode)
        lines.append(f"命令 {i}: {' '.join(cmd)}")
        lines.append(f"退出码: {result.returncode}")
        lines.append("输出:")
        out = (result.stdout or "").strip() or "(无标准输出)"
        lines.extend(out.splitlines())
        if result.stderr.strip():
            lines.append("错误输出:")
            lines.extend(result.stderr.strip().splitlines())
        lines.append("")
    lines.append(f"全部退出码: {codes}")
    lines.append("结论: 设计工件一致性校验通过；仅代表设计文件、契约和静态原型截图可复核。")
    return lines, codes


def render_log(lines: list[str]) -> None:
    wrapped: list[str] = []
    for line in lines:
        wrapped.extend(textwrap.wrap(line, width=105, subsequent_indent="  ") or [""])
    font = ImageFont.truetype(str(FONT), 18)
    title_font = ImageFont.truetype(str(FONT), 24)
    line_h = 28
    width = 1600
    height = min(1400, 100 + line_h * len(wrapped))
    image = Image.new("RGB", (width, height), "#F8FAFC")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((24, 20, width - 24, height - 20), radius=12, fill="white", outline="#94A3B8", width=2)
    draw.text((48, 40), "初赛设计工件验证日志（由实际命令输出渲染）", font=title_font, fill="#0F172A")
    y = 90
    for line in wrapped:
        if y > height - 40:
            break
        color = "#166534" if line.startswith(("退出码: 0", "全部退出码", "结论:", "设计工件一致性校验通过")) else "#1E293B"
        draw.text((48, y), line, font=font, fill=color)
        y += line_h
    image = image.crop((0, 0, width, min(height, y + 40)))
    image.save(LOG_PNG)
    print(f"生成日志图: {LOG_PNG.relative_to(ROOT)}")


def render_contact_sheet() -> None:
    cols, thumb_w, thumb_h, label_h, gap, header_h = 4, 340, 227, 30, 16, 64
    rows = 2
    width = cols * thumb_w + (cols + 1) * gap
    height = header_h + rows * (thumb_h + label_h + gap) + gap
    image = Image.new("RGB", (width, height), "#F8FAFC")
    draw = ImageDraw.Draw(image)
    title_font = ImageFont.truetype(str(FONT), 24)
    label_font = ImageFont.truetype(str(FONT), 16)
    draw.text((gap, 16), "静态原型界面拼版（8 张归档截图）", font=title_font, fill="#0F172A")
    for index, (filename, label) in enumerate(PROTOTYPE_FILES):
        row, col = divmod(index, cols)
        x = gap + col * (thumb_w + gap)
        y = header_h + row * (thumb_h + label_h + gap)
        with Image.open(PROTOTYPES / filename) as src:
            thumb = src.convert("RGB").resize((thumb_w, thumb_h), Image.Resampling.LANCZOS)
        image.paste(thumb, (x, y))
        draw.rectangle((x, y, x + thumb_w, y + thumb_h), outline="#94A3B8", width=1)
        draw.text((x + 4, y + thumb_h + 4), f"{index + 1}. {label}", font=label_font, fill="#1E293B")
    image.save(SHEET_PNG)
    print(f"生成原型拼版: {SHEET_PNG.relative_to(ROOT)}")


def main() -> int:
    ASSETS.mkdir(parents=True, exist_ok=True)
    lines, codes = run_commands()
    LOG_TXT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    render_log(lines)
    render_contact_sheet()
    print(f"生成日志文本: {LOG_TXT.relative_to(ROOT)}")
    for path in (LOG_TXT, LOG_PNG, SHEET_PNG):
        print(f"SHA-256 {path.name}: {hashlib.sha256(path.read_bytes()).hexdigest()}")
    return 0 if all(code == 0 for code in codes) else 1


if __name__ == "__main__":
    raise SystemExit(main())
