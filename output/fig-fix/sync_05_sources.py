#!/usr/bin/env python
"""同步 05_初步验证 的源稿与生成中间件的 3.4 节、表 1 第 4/5/6 行。

确保下次从源稿重新生成时不会把本轮补充的钉钉验证内容覆盖掉。
DOCX 由 patch_05_dingtalk.py 单独处理（当前被 Word/WPS 占用时需人工解锁）。
"""
from __future__ import annotations

from pathlib import Path

from patch_05_dingtalk import INTRO, BULLETS, OUTRO, TABLE_NOTES

MD = Path("docs/submissions/source/05-preliminary-validation.md")
HTML = Path("output/submission-05/stage2/formatted-初步验证.html")

MD_OLD = """### 3.4 钉钉平台侧验证

用户已确认钉钉存在真实收发、回调和回执，但尚未提供可归档截图、日志、消息 ID、执行步骤、执行时间和环境信息。本节保留以下证据位，待用户提供后填写：

- 图：钉钉真实消息发送与接收截图（待补充）。
- 图：Webhook 回调与验签日志截图（待补充）。
- 图：平台回执与状态记录截图（待补充）。
- 复跑步骤、命令、退出码和证据路径（待补充）。

在证据归档前，不能把“钉钉平台侧已接通”写成统一产品闭环验证通过。"""

MD_ROWS_OLD = [
    "| 4 | 钉钉真实收发 | 平台消息接收、统一入口回复 | 平台侧截图、日志、消息 ID 与复跑步骤 | 待用户补充证据 |",
    "| 5 | 钉钉真实回调 | Webhook 验签与受理 | 回调请求、验签结果、响应日志 | 待用户补充证据 |",
    "| 6 | 钉钉真实回执 | 状态回流 | 回执记录、状态变化截图 | 待用户补充证据 |",
]
MD_ROWS_NEW = [
    "| 4 | 钉钉真实收发 | 平台消息接收、统一入口回复 | 平台侧截图、接口返回与复跑步骤 | " + TABLE_NOTES[0] + " |",
    "| 5 | 钉钉真实回调 | Webhook 验签与受理 | 回调请求、验签结果、响应日志 | " + TABLE_NOTES[1] + " |",
    "| 6 | 钉钉真实回执 | 状态回流 | 回执记录、状态变化截图 | " + TABLE_NOTES[2] + " |",
]

HTML_OLD = ('<p>用户已确认钉钉存在真实收发、回调和回执，但尚未提供可归档截图、日志、消息 ID、'
            '执行步骤、执行时间和环境信息。本节保留以下证据位，待用户提供后填写：</p>'
            '<ul><li>- 图：钉钉真实消息发送与接收截图（待补充）。</li>'
            '<li>- 图：Webhook 回调与验签日志截图（待补充）。</li>'
            '<li>- 图：平台回执与状态记录截图（待补充）。</li>'
            '<li>- 复跑步骤、命令、退出码和证据路径（待补充）。</li></ul>'
            '<p>在证据归档前，不能把“钉钉平台侧已接通”写成统一产品闭环验证通过。</p>')


def main() -> None:
    # ---- 源稿 Markdown ----
    s = MD.read_text(encoding="utf-8")
    if MD_OLD not in s:
        raise RuntimeError("源稿未找到 3.4 原文（可能已同步过）")
    md_new = ("### 3.4 钉钉平台侧验证\n\n" + INTRO + "\n\n"
              + "\n".join("- " + b for b in BULLETS) + "\n\n" + OUTRO)
    s = s.replace(MD_OLD, md_new, 1)
    for old, new in zip(MD_ROWS_OLD, MD_ROWS_NEW):
        if old not in s:
            raise RuntimeError(f"源稿未找到表格行: {old[:40]}")
        s = s.replace(old, new, 1)
    MD.write_text(s, encoding="utf-8")
    print("已同步", MD)

    # ---- 生成中间件 HTML ----
    h = HTML.read_text(encoding="utf-8")
    if HTML_OLD not in h:
        raise RuntimeError("中间件未找到 3.4 原文")
    html_new = ("<p>" + INTRO + "</p><ul>" + "".join("<li>" + b + "</li>" for b in BULLETS)
                + "</ul><p>" + OUTRO + "</p>")
    h = h.replace(HTML_OLD, html_new, 1)
    html_rows_old = [
        '<tr><td>4</td><td>钉钉真实收发</td><td>平台消息接收、统一入口回复</td>'
        '<td>平台侧截图、日志、消息 ID 与复跑步骤</td><td>待用户补充证据</td></tr>',
        '<tr><td>5</td><td>钉钉真实回调</td><td>Webhook 验签与受理</td>'
        '<td>回调请求、验签结果、响应日志</td><td>待用户补充证据</td></tr>',
        '<tr><td>6</td><td>钉钉真实回执</td><td>状态回流</td>'
        '<td>回执记录、状态变化截图</td><td>待用户补充证据</td></tr>',
    ]
    html_rows_new = [
        '<tr><td>4</td><td>钉钉真实收发</td><td>平台消息接收、统一入口回复</td>'
        '<td>平台侧截图、接口返回与复跑步骤</td><td>' + TABLE_NOTES[0] + '</td></tr>',
        '<tr><td>5</td><td>钉钉真实回调</td><td>Webhook 验签与受理</td>'
        '<td>回调请求、验签结果、响应日志</td><td>' + TABLE_NOTES[1] + '</td></tr>',
        '<tr><td>6</td><td>钉钉真实回执</td><td>状态回流</td>'
        '<td>回执记录、状态变化截图</td><td>' + TABLE_NOTES[2] + '</td></tr>',
    ]
    for old, new in zip(html_rows_old, html_rows_new):
        if old not in h:
            raise RuntimeError(f"中间件未找到表格行: {old[:60]}")
        h = h.replace(old, new, 1)
    HTML.write_text(h, encoding="utf-8")
    print("已同步", HTML)


if __name__ == "__main__":
    main()
