#!/usr/bin/env python3
"""为重建后的 DOCX 补上可点击 AI 链接、统一命名样式与页脚字体。"""
from __future__ import annotations

import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RELEASE = ROOT / "docs/submissions/release"
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
HYPERLINK_TYPE = R + "/hyperlink"
ET.register_namespace("w", W)
ET.register_namespace("r", R)

LABEL = "【WorkBuddy】梳理初赛提交资料并整理可提交版本"
URL = "https://workbuddy.link/p/FkgPphK5AE3nRqE9oyO8bV?shareId=8536fd9b-bc67-4646-bc4e-d517fdaa09e0&ext2=copy_link"


def q(ns: str, tag: str) -> str:
    return f"{{{ns}}}{tag}"


def text_of(el: ET.Element) -> str:
    return "".join(t.text or "" for t in el.findall(".//" + q(W, "t")))


def set_style_font(style: ET.Element, size: str, bold: bool | None = None) -> None:
    rpr = style.find(q(W, "rPr"))
    if rpr is None:
        rpr = ET.SubElement(style, q(W, "rPr"))
    fonts = rpr.find(q(W, "rFonts"))
    if fonts is None:
        fonts = ET.SubElement(rpr, q(W, "rFonts"))
    for attr in ("ascii", "hAnsi", "eastAsia", "cs"):
        fonts.set(q(W, attr), "SimSun")
    for tag in ("sz", "szCs"):
        node = rpr.find(q(W, tag))
        if node is None:
            node = ET.SubElement(rpr, q(W, tag))
        node.set(q(W, "val"), size)
    if bold is not None:
        b = rpr.find(q(W, "b"))
        if bold and b is None:
            children = list(rpr)
            insert_at = children.index(fonts) + 1 if fonts in children else 0
            rpr.insert(insert_at, ET.Element(q(W, "b")))
        elif not bold and b is not None:
            rpr.remove(b)


def patch_styles(xml: bytes) -> bytes:
    root = ET.fromstring(xml)
    defaults = root.find(q(W, "docDefaults") + "/" + q(W, "rPrDefault") + "/" + q(W, "rPr"))
    if defaults is not None:
        fonts = defaults.find(q(W, "rFonts"))
        if fonts is None:
            fonts = ET.Element(q(W, "rFonts"))
            defaults.insert(0, fonts)
        for attr in ("ascii", "hAnsi", "eastAsia", "cs"):
            fonts.set(q(W, attr), "SimSun")
        for theme_attr in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme"):
            if fonts.get(q(W, theme_attr)) is not None:
                del fonts.attrib[q(W, theme_attr)]
        for tag in ("sz", "szCs"):
            node = defaults.find(q(W, tag))
            if node is None:
                node = ET.SubElement(defaults, q(W, tag))
            node.set(q(W, "val"), "21")
    mapping = {
        "Normal": ("21", None),
        "heading 1": ("24", True),
        "heading 2": ("21", True),
        "toc 1": ("24", None),
        "toc 2": ("24", None),
    }
    for style in root.findall(q(W, "style")):
        name = style.find(q(W, "name"))
        if name is None:
            continue
        key = name.get(q(W, "val"), "")
        if key in mapping:
            size, bold = mapping[key]
            set_style_font(style, size, bold)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def patch_footer(xml: bytes) -> bytes:
    root = ET.fromstring(xml)
    changed = False
    for fonts in root.findall(".//" + q(W, "rFonts")):
        for attr in ("ascii", "hAnsi", "eastAsia", "cs"):
            if fonts.get(q(W, attr)) == "var(--ff-body)":
                fonts.set(q(W, attr), "SimSun")
                changed = True
    for sz in root.findall(".//" + q(W, "sz")):
        if sz.get(q(W, "val")) == "18":
            sz.set(q(W, "val"), "21")
            changed = True
    return ET.tostring(root, encoding="utf-8", xml_declaration=True) if changed else xml


def patch_settings(xml: bytes) -> bytes:
    root = ET.fromstring(xml)
    node = root.find(q(W, "updateFields"))
    if node is None:
        node = ET.SubElement(root, q(W, "updateFields"))
    node.set(q(W, "val"), "true")
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def make_run(text: str, *, hyperlink: bool = False, rel_id: str | None = None) -> ET.Element:
    run = ET.Element(q(W, "r"))
    rpr = ET.SubElement(run, q(W, "rPr"))
    fonts = ET.SubElement(rpr, q(W, "rFonts"))
    for attr in ("ascii", "hAnsi", "eastAsia", "cs"):
        fonts.set(q(W, attr), "SimSun")
    ET.SubElement(rpr, q(W, "sz")).set(q(W, "val"), "21")
    ET.SubElement(rpr, q(W, "szCs")).set(q(W, "val"), "21")
    if hyperlink:
        ET.SubElement(rpr, q(W, "color")).set(q(W, "val"), "0563C1")
        ET.SubElement(rpr, q(W, "u")).set(q(W, "val"), "single")
    t = ET.SubElement(run, q(W, "t"))
    t.text = text
    if text.startswith((" ", "链接", "AI")) or text.endswith(" "):
        t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    if hyperlink and rel_id:
        link = ET.Element(q(W, "hyperlink"))
        link.set(q(R, "id"), rel_id)
        link.append(run)
        return link
    return run


def patch_document(xml: bytes, rel_id: str) -> tuple[bytes, bool]:
    root = ET.fromstring(xml)
    changed = False
    for para in root.findall(".//" + q(W, "p")):
        text = text_of(para)
        if text.startswith("AI 专项对话链接：") and LABEL in text:
            for child in list(para):
                if child.tag != q(W, "pPr"):
                    para.remove(child)
            para.append(make_run("AI 专项对话链接："))
            para.append(make_run(LABEL, hyperlink=True, rel_id=rel_id))
            changed = True
        elif text.startswith("链接地址：") and URL in text:
            for child in list(para):
                if child.tag != q(W, "pPr"):
                    para.remove(child)
            para.append(make_run("链接地址："))
            para.append(make_run(URL, hyperlink=True, rel_id=rel_id))
            changed = True
    return ET.tostring(root, encoding="utf-8", xml_declaration=True) if changed else xml, changed


def patch_rels(xml: bytes, rel_id: str) -> bytes:
    root = ET.fromstring(xml)
    existing = {item.get("Id") for item in root}
    if rel_id not in existing:
        ET.SubElement(root, q(PKG_REL, "Relationship"), {
            "Id": rel_id,
            "Type": HYPERLINK_TYPE,
            "Target": URL,
            "TargetMode": "External",
        })
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def process(path: Path) -> None:
    with zipfile.ZipFile(path) as zin:
        entries = {info.filename: (info, zin.read(info.filename)) for info in zin.infolist()}
    rel_id = "rIdP0AiLink"
    entries["word/styles.xml"] = (entries["word/styles.xml"][0], patch_styles(entries["word/styles.xml"][1]))
    if "word/settings.xml" in entries:
        entries["word/settings.xml"] = (entries["word/settings.xml"][0], patch_settings(entries["word/settings.xml"][1]))
    for name in list(entries):
        if name.startswith("word/footer") and name.endswith(".xml"):
            entries[name] = (entries[name][0], patch_footer(entries[name][1]))
    doc_xml, linked = patch_document(entries["word/document.xml"][1], rel_id)
    entries["word/document.xml"] = (entries["word/document.xml"][0], doc_xml)
    if linked:
        rel_name = "word/_rels/document.xml.rels"
        entries[rel_name] = (entries[rel_name][0], patch_rels(entries[rel_name][1], rel_id))

    tmp = path.with_suffix(".p0tmp")
    with zipfile.ZipFile(tmp, "w") as zout:
        for name, (info, data) in entries.items():
            new_info = zipfile.ZipInfo(name, date_time=info.date_time)
            new_info.compress_type = info.compress_type
            new_info.external_attr = info.external_attr
            new_info.internal_attr = info.internal_attr
            new_info.create_system = info.create_system
            zout.writestr(new_info, data)
    tmp.replace(path)
    print(f"patched {path.relative_to(ROOT)} hyperlink={linked}")


def main() -> int:
    for path in sorted(RELEASE.rglob("*.docx")):
        if path.name.startswith("~$"):
            continue
        process(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
