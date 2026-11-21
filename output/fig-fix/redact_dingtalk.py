#!/usr/bin/env python
"""把 demo 的钉钉验证截图脱敏后归档到提交包。

只遮盖真实姓名、群名、会话 ID、内部聊天预览与真人头像；
保留机器人消息文本、时间戳、平台标识、状态流水线等验证要素。
遮盖块使用截图自身的浅色背景，避免破坏版式观感，并标注「已脱敏」。
"""
from __future__ import annotations

import os
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

SRC = Path(r"C:/Users/L265532PC/AppData/Local/Temp/dingev")
DST = Path("docs/submissions/assets/validation")
FONT = "C:/Windows/Fonts/msyh.ttc"
COVER = (238, 242, 244)      # 与截图浅色面板一致
LABEL = (120, 136, 146)


def mask(im: Image.Image, d: ImageDraw.ImageDraw, box, note="已脱敏"):
    x1, y1, x2, y2 = box
    d.rectangle(box, fill=COVER, outline=(214, 222, 227), width=1)
    f = ImageFont.truetype(FONT, 15)
    bb = d.textbbox((0, 0), note, font=f)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    if tw + 12 < (x2 - x1) and th + 8 < (y2 - y1):
        d.text((cx - tw / 2, cy - th / 2 - bb[1]), note, font=f, fill=LABEL)


def main():
    DST.mkdir(parents=True, exist_ok=True)

    # 图 1：钉钉群机器人消息（1920x1080）
    im = Image.open(SRC / "dingtalk-group.png").convert("RGB")
    d = ImageDraw.Draw(im)
    mask(im, d, (196, 96, 476, 1032), "会话列表已脱敏")   # 左侧真实姓名与内部聊天预览
    mask(im, d, (528, 54, 792, 116), "群名已脱敏")          # 顶部群名（含橙色团队标签）
    mask(im, d, (1844, 748, 1920, 852), "")                 # 右下真人头像（含边框残笔）
    p1 = DST / "evidence-05-dingtalk-group-01.png"
    im.save(p1, "PNG")
    print("OK", p1, im.size, p1.stat().st_size)

    # 图 2：真人消息经 Stream 入站后的网页呈现（1600x1150）
    im2 = Image.open(SRC / "dingtalk-real-human-2026-11-17.png").convert("RGB")
    d2 = ImageDraw.Draw(im2)
    mask(im2, d2, (18, 88, 352, 934), "消息流已脱敏")       # 左侧姓名与聊天预览
    mask(im2, d2, (368, 100, 458, 196), "姓名已脱敏")        # 详情区头像与姓名两行
    mask(im2, d2, (388, 358, 792, 400), "会话 ID 已脱敏")    # cid 开头的会话标识
    p2 = DST / "evidence-05-dingtalk-stream-02.png"
    im2.save(p2, "PNG")
    print("OK", p2, im2.size, p2.stat().st_size)


if __name__ == "__main__":
    main()
