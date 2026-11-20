#!/usr/bin/env python
"""重绘初赛提交资料中存在遮挡/穿字/双线的流程图。

背景：docs/submissions/assets 下的原始 PNG 没有随仓库保存生成源，若干张图存在
图层重叠、连线穿越方框等问题。本脚本用 HTML+SVG 按原图的文案、配色与节点位置
精确重绘，仅调整连线走向，逐字照抄所有文字，不新增或删改任何内容。

输出默认写到系统临时目录，经人工目检后再覆盖 assets 与 docx media。
"""
from __future__ import annotations

import argparse
import struct
import subprocess
from pathlib import Path

CHROME = r"C:/Program Files/Google/Chrome/Application/chrome.exe"
CANVAS = (1200, 640)

CSS = """
*{box-sizing:border-box}
html,body{margin:0;padding:0;width:1200px;height:640px;overflow:hidden;background:#FBFCFD;
  font-family:"Microsoft YaHei","PingFang SC","Hiragino Sans GB",sans-serif}
#title{position:absolute;left:50px;top:30px;font-size:30px;font-weight:700;color:#10242E;
  letter-spacing:.5px;z-index:3}
#foot{position:absolute;left:50px;top:578px;font-size:15px;color:#687982;z-index:3}
.node{position:absolute;z-index:2;background:#fff;border:2px solid #8BA5B0;border-radius:12px;
  display:flex;flex-direction:column;align-items:center;justify-content:center;text-align:center}
.node.hl{background:#E7F6F3;border-color:#0F766E}
.node .m{font-size:20px;color:#10242E;line-height:1.35}
.node .s{font-size:15px;color:#687982;line-height:1.5;margin-top:4px}
.node .mono{font-family:"DejaVu Serif","Times New Roman",serif}
.panel{position:absolute;z-index:2;background:#F5F8F9;border:1px solid #DDE6E9;
  border-radius:3px;display:flex;flex-direction:column;align-items:center;justify-content:center}
.panel .t{font-size:20px;font-weight:700;color:#10242E}
.panel .d{font-size:15px;color:#687982;margin-top:12px}
svg{position:absolute;left:0;top:0;width:1200px;height:640px;z-index:1}
"""

SVG_HEAD = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 640">
<defs>
<marker id="ag" markerWidth="10" markerHeight="8" refX="9" refY="4" orient="auto">
  <path d="M0,0 L10,4 L0,8 z" fill="#0F766E"/></marker>
<marker id="ar" markerWidth="10" markerHeight="8" refX="9" refY="4" orient="auto">
  <path d="M0,0 L10,4 L0,8 z" fill="#B42318"/></marker>
</defs>
"""


def node(x, y, w, h, main, sub="", hl=False, mono=False):
    cls = "node hl" if hl else "node"
    mc = "m mono" if mono else "m"
    s = f'<div class="{cls}" style="left:{x}px;top:{y}px;width:{w}px;height:{h}px">'
    s += f'<div class="{mc}">{main}</div>'
    if sub:
        s += f'<div class="s">{sub}</div>'
    return s + "</div>"


def line(x1, y1, x2, y2, color="g", arrow=False):
    """默认无箭头：原图多数连线是纯直线，只有第一行主流程带三角箭头。"""
    c = "#0F766E" if color == "g" else "#B42318"
    mk = f' marker-end="url(#a{color})"' if arrow else ""
    return (f'<path d="M{x1},{y1} L{x2},{y2}" stroke="{c}" stroke-width="3" '
            f'fill="none"{mk}/>')


def poly(points, color="g", arrow=False):
    c = "#0F766E" if color == "g" else "#B42318"
    d = "M" + " L".join(f"{x},{y}" for x, y in points)
    mk = f' marker-end="url(#a{color})"' if arrow else ""
    return f'<path d="{d}" stroke="{c}" stroke-width="3" fill="none"{mk}/>'


def page(title, foot, body_nodes, svg_body):
    return (f'<!doctype html><html><head><meta charset="utf-8"><style>{CSS}</style></head><body>'
            f'<div id="title">{title}</div>{"".join(body_nodes)}'
            f'{SVG_HEAD}{svg_body}</svg><div id="foot">{foot}</div></body></html>')


# ------------------------------------------------- 图1 消息接收与展示流程
def fig_receive():
    n = [
        node(50, 110, 160, 80, "平台 Webhook", "飞书 / 钉钉"),
        node(295, 110, 120, 80, "验签"),
        node(500, 110, 150, 80, "统一转换", "JSON Schema"),
        node(735, 110, 140, 80, "幂等去重", "事件唯一键"),
        node(960, 110, 150, 80, "MySQL 入库", "状态历史", hl=True),
        # 原图此处有一个被白色框压住、无可读文字的浅绿错位框，重绘时删除该重复框
        node(285, 240, 140, 80, "验签失败", "拒绝并记录"),
        node(500, 240, 150, 80, "WebSocket", "实时推送"),
        node(250, 390, 170, 80, "断线重连", "按游标补拉"),
    ]
    s = ""
    for a, b in [(210, 295), (415, 500), (650, 735), (875, 960)]:
        s += line(a, 150, b - 4, 150, arrow=True)
    s += line(355, 190, 355, 236, "r", arrow=True)          # 验签 -红-> 验签失败
    s += poly([(1035, 190), (1035, 280), (654, 280)], arrow=True)  # MySQL -> WebSocket
    s += line(500, 280, 429, 280, arrow=True)               # WebSocket -左-> 验签失败
    s += line(355, 320, 355, 386, arrow=True)               # 验签失败 -> 断线重连
    return page("消息接收与展示流程",
                "关键约束：验签失败不入库；重复事件不产生重复消息；断线后通过游标补齐。", n, s)


# ------------------------------------------------- 图2 消息处理与回复流程
def fig_reply():
    n = [
        node(45, 115, 140, 80, "用户处理", "乐观锁"),
        node(265, 115, 150, 80, "提交回复", "幂等请求 ID"),
        node(495, 115, 155, 80, "写入 outbox", "同事务保存"),
        node(730, 115, 140, 80, "worker 发送", "平台 API", hl=True),
        node(950, 115, 140, 80, "平台结果", "成功 / 失败"),
        node(320, 250, 150, 76, "状态回流", "WebSocket 推送"),
        node(545, 250, 155, 76, "confirmed", "回执 / 补偿查询", hl=True, mono=True),
        node(780, 250, 145, 76, "replied", "发送成功", mono=True),
        node(710, 415, 180, 85, "send_failed", "退避重试 / 人工处理", mono=True),
    ]
    s = ""
    for a, b in [(185, 265), (415, 495), (650, 730), (870, 950)]:
        s += line(a, 155, b - 4, 155, arrow=True)
    s += poly([(1020, 195), (1020, 288), (929, 288)])   # 平台结果 -> replied（原图无箭头）
    s += line(470, 288, 541, 288)                       # 状态回流 - confirmed
    s += line(700, 288, 776, 288)                       # confirmed - replied
    # 原图红竖线在 x=800 穿过 replied 方框；改走 700~780 之间的空隙，不穿任何框。
    # 与 confirmed→replied 水平线交叉处加白色跨线套管，避免看起来像接线点。
    s += f'<path d="M745,195 L745,411" stroke="#FBFCFD" stroke-width="9" fill="none"/>'
    s += line(745, 195, 745, 411, "r")
    return page("消息处理与回复流程",
                "关键约束：受理只进入 replying；平台发送成功进入 replied；真实回执或补偿查询成功才进入 confirmed。",
                n, s)


# ------------------------------------------------- 图3 异常恢复流程
def fig_exception():
    n = [
        node(70, 110, 170, 80, "平台调用失败", "超时 / 限流 / 凭证"),
        node(335, 110, 150, 80, "记录失败", "原因 + 次数"),
        node(580, 110, 180, 80, "查询平台状态", "防止重复发送", hl=True),
        node(350, 235, 165, 80, "未送达", "指数退避重发"),
        node(595, 235, 160, 80, "超过 5 次", "进入 dead"),
        node(825, 235, 175, 80, "已送达", "replied / confirmed", hl=True),
        '<div class="panel" style="left:390px;top:390px;width:420px;height:105px">'
        '<div class="t">恢复策略</div>'
        '<div class="d">0.5s → 1s → 2s → 4s → 8s，最多 5 次</div></div>',
    ]
    s = ""
    s += line(240, 150, 331, 150, arrow=True)
    s += line(485, 150, 576, 150, arrow=True)
    s += line(670, 190, 670, 231)                 # 查询平台状态 -> 超过5次
    s += line(515, 275, 591, 275)                 # 修：原图双线重叠，改单线
    s += line(755, 275, 821, 275)                 # 超过5次 -> 已送达
    return page("异常恢复流程",
                "关键约束：重试前先对账，禁止网络超时后直接盲目重发。", n, s)


# ------------------------------------------------- 图4 系统架构图
def fig_architecture():
    n = [
        node(55, 130, 180, 95, "Vue Web", "消息 / 待办 / 状态"),
        node(315, 130, 140, 95, "Nginx", "反代 + HTTPS"),
        '<div class="node hl" style="left:533px;top:110px;width:192px;height:140px">'
        '<div class="m">FastAPI 核心</div>'
        '<div class="s">REST / WebSocket<br>验签 / 状态机</div></div>',
        node(805, 105, 150, 80, "MySQL 8", "消息事实源"),
        node(805, 200, 150, 80, "Redis 7", "会话 / Token"),
        node(533, 335, 192, 90, "Outbox Worker", "发送 / 重试 / 补偿"),
        node(825, 330, 225, 100, "开放平台", "飞书 / 钉钉 API"),
    ]
    s = ""
    s += line(235, 177, 311, 177)      # Vue Web - Nginx
    s += line(455, 177, 529, 177)      # Nginx - FastAPI
    # 原图一条绿线横穿 Redis 7 框下半部（压住"会话 / Token"），
    # 改为：FastAPI 分别水平进入 MySQL/Redis 左边缘；Redis 底边垂直连到开放平台
    s += line(725, 145, 801, 145)
    s += line(725, 240, 801, 240)
    s += line(629, 250, 629, 331)      # FastAPI -> Outbox Worker
    s += line(725, 380, 821, 380)      # Outbox Worker -> 开放平台
    s += line(880, 280, 880, 326)      # Redis 7 -> 开放平台（从底边下行，不穿框）
    return page("系统架构图",
                "部署形态：web、api、worker、mysql、redis、nginx 六个 Docker Compose 服务。", n, s)


# ------------------------------------------------- 图5 消息状态机
def fig_fsm():
    n = [
        node(60, 140, 130, 65, "received", mono=True),
        node(265, 140, 120, 65, "stored", mono=True),
        node(460, 140, 135, 65, "displayed", mono=True),
        node(670, 140, 140, 65, "processed", mono=True),
        node(885, 140, 125, 65, "replying", hl=True, mono=True),
        node(60, 295, 120, 65, "ignored", mono=True),
        node(260, 295, 150, 65, "parse_failed", mono=True),
        node(680, 295, 125, 65, "confirmed", hl=True, mono=True),
        node(885, 295, 125, 65, "replied", mono=True),
        node(610, 430, 145, 65, "dead", mono=True),
        node(880, 430, 150, 65, "send_failed", mono=True),
    ]
    s = ""
    for a, b in [(190, 265), (385, 460), (595, 670), (810, 885)]:
        s += line(a, 172, b - 4, 172)
    s += line(125, 205, 125, 291, "r")
    s += line(180, 327, 256, 327, "r")
    s += line(805, 327, 881, 327)
    s += line(755, 462, 876, 462)
    # 原图红竖线在 x=947 从 replying 直穿 replied 框正中、把文字切成两半；
    # 改为沿右侧空隙绕行（x=1055 在所有方框之外），再进入 send_failed 右边缘
    s += poly([(947, 205), (947, 250), (1055, 250), (1055, 462), (1034, 462)], "r")
    return page("消息状态机",
                "关键约束：每次状态变化写入历史；异常状态可重试、可补偿、可归档。", n, s)


FIGURES = {
    "fig-01-message-receive-display-01.png": fig_receive,
    "fig-01-message-reply-feedback-02.png": fig_reply,
    "fig-01-exception-recovery-03.png": fig_exception,
    "fig-06-system-architecture-01.png": fig_architecture,
    "fig-06-message-state-machine-02.png": fig_fsm,
}


def render(html: str, html_path: Path, png_path: Path):
    html_path.write_text(html, encoding="utf-8")
    url = "file:///" + str(html_path).replace("\\", "/")
    out = str(png_path).replace("\\", "/")
    cmd = [CHROME, "--headless=new", "--disable-gpu", "--no-sandbox",
           "--hide-scrollbars", "--force-device-scale-factor=1",
           "--window-size=1200,640", f"--screenshot={out}", url]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
    if not png_path.exists():
        raise RuntimeError(f"截图失败 {png_path}: {r.stderr[-500:]}")
    with png_path.open("rb") as f:
        dims = struct.unpack(">II", f.read(24)[16:24])
    if dims != CANVAS:
        raise RuntimeError(f"尺寸异常 {png_path}: {dims}")
    return dims


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=r"C:/Users/L265532PC/AppData/Local/Temp/figfix/out")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for name, fn in FIGURES.items():
        dims = render(fn(), out / name.replace(".png", ".html"), out / name)
        print(f"OK {name} {dims} {(out / name).stat().st_size} bytes")
    print("输出目录:", out)


if __name__ == "__main__":
    main()
