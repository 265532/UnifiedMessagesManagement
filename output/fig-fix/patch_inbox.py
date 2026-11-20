#!/usr/bin/env python
"""局部修补原型截图 fig-02-message-inbox-01.png 的"搜索"标签竖排问题。

原图搜索框左侧标签容器过窄，"搜索"被拆成"搜""索"上下两行。
本脚本只重绘该标签区域（x 1004~1042, y 48~98）的像素：
用搜索框底色覆盖竖排文字，再在同一位置绘制横排"搜索"。
其余 1440x960 像素保持逐字节不变，确保与另外 7 张原型截图风格完全一致。
"""
from __future__ import annotations

import argparse
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

BG = (251, 252, 253)          # 搜索框内部底色，采样自原图
FG = (96, 114, 124)           # 标签字色，采样自原图
FONT = "C:/Windows/Fonts/msyh.ttc"
PATCH_BOX = (1004, 48, 1042, 96)   # 竖排"搜""索"所在区域（含少量余量）


def patch(src: Path, dst: Path) -> None:
    im = Image.open(src).convert("RGB")
    if im.size != (1440, 960):
        raise RuntimeError(f"尺寸异常 {src}: {im.size}")

    draw = ImageDraw.Draw(im)
    # 1) 用搜索框底色抹掉竖排文字；底色与框内一致，不会出现色块
    draw.rectangle(PATCH_BOX, fill=BG)
    # 2) 绘制横排"搜索"：16px 时字宽 32px，占 x=1009~1041，
    #    与占位文字（起于 x=1049）留 8px 间隙，不会相撞
    font = ImageFont.truetype(FONT, 16)
    text = "搜索"
    bb = draw.textbbox((0, 0), text, font=font)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    # 搜索框垂直中心约 y=72；标签左缘保持原位 x=1009
    x, y = 1009, 72 - th / 2 - bb[1]
    draw.text((x, y), text, font=font, fill=FG)

    dst.parent.mkdir(parents=True, exist_ok=True)
    im.save(dst, "PNG")
    print(f"OK {dst} {im.size} {dst.stat().st_size} bytes, 文字宽 {tw}px")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--dst", required=True)
    a = ap.parse_args()
    patch(Path(a.src), Path(a.dst))


if __name__ == "__main__":
    main()
