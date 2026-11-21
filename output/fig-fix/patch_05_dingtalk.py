#!/usr/bin/env python
"""在当前工作区版本的 05_初步验证.docx 上补充钉钉平台侧验证内容。

只做两处最小改动：
  1) 替换 3.4 节正文的 6 个段落（含 4 个证据占位段）；
  2) 替换表 1 第 4/5/6 行「备注」单元格文本，并修正第 4 行「验证方式」。

其余 OOXML 逐字节保持不变，尤其是用户已在 Word/WPS 中按 F9 更新过的
目录 PAGEREF 域结果、分节、页脚、样式、图片与显示尺寸。
"""
from __future__ import annotations

import argparse
import hashlib
import re
import zipfile
from pathlib import Path

DOCX = Path("docs/submissions/release/05_初步验证.docx")

# 3.4 正文新内容：按「真实平台实测 / 仅单测覆盖 / 未验证」三层如实分层
INTRO = (
    "钉钉平台侧的验证材料来自仓库 main 分支的独立可运行原型 "
    "demo/统一消息管理_初赛提交/。该原型采用 Flask、SQLite 与原生前端模板，"
    "运行模式为 UMM_MODE=mock，与本文档第 1 节的技术选型（Vue 3、FastAPI、"
    "MySQL 8、Redis 7）不是同一套实现。本节按证据强度分三层如实说明，"
    "只证明「钉钉平台侧通道在 demo 原型中可用」。"
)

BULLETS = [
    "A 层｜真实平台通道已实测（历史记录 2026-11-15 至 2026-11-17，本会话未重新联调）："
    "群机器人 Webhook 发送连通测试、端到端业务回复，以及注入发送失败后的两次退避重试与"
    "第三次成功；Stream 长连接真人入站时 /healthz 的 received_count 由 0 变 1，网页消息流"
    "出现该消息并走完实时推送。群机器人通道不返回消息 ID，判据为群内是否出现对应文本。",

    "B 层｜仅单元测试覆盖、未与真实平台回调联调：钉钉 HTTP Webhook 验签（正确签名放行、"
    "篡改签名拒绝、过期时间戳拒绝、未配 app_secret 时 fail-closed、缺 sign 头拒绝、"
    "header 大小写混写）与幂等去重。Stream 分支在建连时完成身份认证并跳过 HTTP 验签，"
    "不与本层混同；demo《钉钉接入指南》明确记录 HTTP 回调验签还没接过真实回调。",

    "C 层｜尚未验证：平台真实回执与状态订阅（demo 记录写明「回执需接平台订阅」，网页闭环"
    "流水线「回执」一格为空）、飞书接收方向（租户策略 21001 阻挡）、群内 @ 机器人、"
    "工作通知与文件消息发送。",

    "本会话可复跑证据：在 demo 目录执行 python -m unittest discover -s tests -v，"
    "输出 Ran 40 tests in 0.708s / OK，退出码 0；环境 Windows + Python 3.13.14，"
    "执行时间 2026-11-21 13:40 +0800。本次复跑未配置真实平台凭证、未连接钉钉网关，"
    "属于纯本地单元测试，不作为平台连通证据。",

    "归档证据（已脱敏）：assets/validation/evidence-05-dingtalk-verification.txt（口径、"
    "分层、命令与退出码）、evidence-05-dingtalk-group-01.png（群机器人消息与重试链路）、"
    "evidence-05-dingtalk-stream-02.png（真人入站后的网页呈现与闭环流水线）。真实姓名、"
    "群名、会话 ID、内部聊天预览与真人头像均已遮盖，凭证类信息不进入提交包；"
    "原图保留在 main 分支 demo/docs/assets/verify/ 供复核。",
]

OUTRO = (
    "结论边界：以上证据只证明钉钉平台侧通道在 demo 原型中可用，不能把「钉钉平台侧已接通」"
    "写成统一产品闭环验证通过；飞书接收方向与统一 Web 产品闭环仍未验证，详见 3.5。"
)

TABLE_NOTES = [
    "demo 原型已实测（历史记录，见 3.4 A 层）",
    "验签仅单测覆盖，HTTP 回调未联调（见 3.4 B 层）",
    "回执需接平台订阅，尚未验证（见 3.4 C 层）",
]


def esc(t: str) -> str:
    return (t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def para(xml_tpl: str, text: str, pid: str) -> str:
    """用模板段落生成新段落：保留 pPr/rPr，只换 w:t 文本与 paraId。"""
    m = re.search(r"(<w:p\b[^>]*>)(.*?)(</w:p>)$", xml_tpl, re.S)
    head, body, tail = m.group(1), m.group(2), m.group(3)
    head = re.sub(r'w14:paraId="[0-9A-Fa-f]+"', f'w14:paraId="{pid}"', head, count=1)
    # 去掉所有既有 w:t 文本 run，保留最后一个 run 的 rPr 作为样式模板
    runs = re.findall(r"<w:r\b.*?</w:r>", body, re.S)
    run_tpl = runs[-1]
    rpr = re.search(r"<w:rPr>.*?</w:rPr>", run_tpl, re.S)
    rpr = rpr.group(0) if rpr else ""
    ppr = re.search(r"<w:pPr>.*?</w:pPr>", body, re.S)
    ppr = ppr.group(0) if ppr else ""
    newrun = f'<w:r>{rpr}<w:t xml:space="preserve">{esc(text)}</w:t></w:r>'
    return head + ppr + newrun + tail


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()

    raw = DOCX.read_bytes()
    before = hashlib.sha256(raw).hexdigest()
    with zipfile.ZipFile(DOCX) as z:
        names = [i.filename for i in z.infolist()]
        originals = {i.filename: z.read(i.filename) for i in z.infolist()}
        doc = originals["word/document.xml"].decode("utf-8")

    # ---- 1. 定位 3.4 正文的 6 个段落 ----
    i = doc.find("用户已确认钉钉存在真实收发")
    if i < 0:
        raise RuntimeError("未找到 3.4 正文起始段落（可能已修改过）")
    pstart = doc.rfind("<w:p ", 0, i)
    j = doc.find("在证据归档前")
    if j < 0:
        raise RuntimeError("未找到 3.4 边界声明段落")
    pend = doc.find("</w:p>", j) + len("</w:p>")
    block = doc[pstart:pend]
    paras = re.findall(r"<w:p\b.*?</w:p>", block, re.S)
    if len(paras) != 6:
        raise RuntimeError(f"3.4 正文段落数异常: {len(paras)}（期望 6）")
    normal_tpl, bullet_tpl = paras[0], paras[1]

    texts = [INTRO] + BULLETS + [OUTRO]
    new_paras = []
    for k, t in enumerate(texts):
        tpl = normal_tpl if k in (0, len(texts) - 1) else bullet_tpl
        new_paras.append(para(tpl, t, f"5D1A{k:04X}"))
    # 模板段落不应含书签/批注/域等需保留的结构，否则重建会丢失
    for k, tpl in enumerate(paras):
        for tag in ("bookmarkStart", "bookmarkEnd", "fldChar", "commentRangeStart", "w:drawing"):
            if f"<{tag}" in tpl:
                raise RuntimeError(f"3.4 段落 {k} 含需保留结构 {tag}，已停止以避免破坏文档")
    new_block = "".join(new_paras)
    doc = doc[:pstart] + new_block + doc[pend:]

    # ---- 2. 表 1 第 4/5/6 行备注，以及第 4 行验证方式 ----
    # 单元格文本常被 Word 拆成多个 run，按单元格合并替换最稳健。
    def set_cell_text(cell_xml: str, text: str) -> str:
        ts = list(re.finditer(r"<w:t(?:\s[^>]*)?>.*?</w:t>", cell_xml, re.S))
        if not ts:
            raise RuntimeError("目标单元格无文本 run")
        pieces, cursor = [], 0
        for k, t in enumerate(ts):
            pieces.append(cell_xml[cursor:t.start()])
            pieces.append(f'<w:t xml:space="preserve">{esc(text) if k == 0 else ""}</w:t>')
            cursor = t.end()
        pieces.append(cell_xml[cursor:])
        return "".join(pieces)

    def edit_row(row_xml: str, changes: dict[int, str]) -> str:
        cells = list(re.finditer(r"<w:tc\b.*?</w:tc>", row_xml, re.S))
        for ci in sorted(changes, reverse=True):   # 从后往前，避免偏移
            c = cells[ci]
            row_xml = row_xml[:c.start()] + set_cell_text(c.group(0), changes[ci]) + row_xml[c.end():]
        return row_xml

    rows = list(re.finditer(r"<w:tr\b.*?</w:tr>", doc, re.S))
    if len(rows) < 7:
        raise RuntimeError("表格行数异常")
    # 列索引：0 序号 / 1 验证内容 / 2 对应设计 / 3 验证方式 / 4 备注
    row_changes = {
        4: {3: "平台侧截图、接口返回与复跑步骤", 4: TABLE_NOTES[0]},
        5: {4: TABLE_NOTES[1]},
        6: {4: TABLE_NOTES[2]},
    }
    edits = []
    for row_idx, changes in row_changes.items():
        r = rows[row_idx]
        edits.append((r.start(), r.end(), edit_row(r.group(0), changes)))
    for start, end, new_row in reversed(edits):
        doc = doc[:start] + new_row + doc[end:]
    n = len(TABLE_NOTES)

    # 校验整份 document.xml 仍是合法 XML
    import xml.etree.ElementTree as ET
    ET.fromstring(doc.encode("utf-8"))
    doc_b = doc.encode("utf-8")

    # ---- 3. 只替换 document.xml 这一个条目 ----
    tmp = DOCX.with_suffix(".docx.tmp")
    with zipfile.ZipFile(DOCX) as zin, zipfile.ZipFile(tmp, "w") as zout:
        for info in zin.infolist():
            data = doc_b if info.filename == "word/document.xml" else originals[info.filename]
            zi = zipfile.ZipInfo(info.filename, date_time=info.date_time)
            zi.compress_type = info.compress_type
            zi.external_attr = info.external_attr
            zi.internal_attr = info.internal_attr
            zi.create_system = info.create_system
            zi.comment, zi.extra = info.comment, info.extra
            zout.writestr(zi, data)

    with zipfile.ZipFile(tmp) as z:
        assert z.testzip() is None
        assert [i.filename for i in z.infolist()] == names
        for nm in names:
            if nm != "word/document.xml":
                assert z.read(nm) == originals[nm], nm
    print("预演校验通过：zip 完整、条目一致、除 document.xml 外全部条目逐字节未变")
    print("旧 SHA-256:", before)
    print("新段落数:", len(new_paras), " 表格备注替换:", n)

    if a.apply:
        tmp.replace(DOCX)
        print("已写入:", DOCX, "SHA-256:", hashlib.sha256(DOCX.read_bytes()).hexdigest())
    else:
        tmp.unlink()
        print("预演完成，未写入。加 --apply 执行。")


if __name__ == "__main__":
    main()
