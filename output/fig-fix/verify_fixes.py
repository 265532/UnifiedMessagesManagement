#!/usr/bin/env python
"""历史脚本：验证 2026-11-21 图片修复同步结果（docx 完整性、非图片内容零改动、图片显示尺寸与比例不变）。

2026-11-21 P0 修复已重建全部 Word 并替换 05 验证图；本脚本仍以旧版 HEAD 为基线，
不再适用于当前发布包。当前验证请运行 output/p0-fix/validate_design_artifacts.py 与 harness pre-commit。
"""
from __future__ import annotations

import hashlib
import io
import struct
import subprocess
import zipfile
from pathlib import Path

from PIL import Image

ASSETS = Path("docs/submissions/assets")
RELEASE = Path("docs/submissions/release")
DOCX = [
    "docs/submissions/release/01_需求分析.docx",
    "docs/submissions/release/02_原型设计.docx",
    "docs/submissions/release/05_初步验证.docx",
    "docs/submissions/release/06_其他/设计文档精简版.docx",
]
EXPECTED_DIMS = {
    "fig-01-message-receive-display-01.png": (1200, 640),
    "fig-01-message-reply-feedback-02.png": (1200, 640),
    "fig-01-exception-recovery-03.png": (1200, 640),
    "fig-06-system-architecture-01.png": (1200, 640),
    "fig-06-message-state-machine-02.png": (1200, 640),
    "fig-02-message-inbox-01.png": (1440, 960),
}
FIXED_ASSETS = {
    "fig-01-message-receive-display-01.png": "requirements/fig-01-message-receive-display-01.png",
    "fig-01-message-reply-feedback-02.png": "requirements/fig-01-message-reply-feedback-02.png",
    "fig-01-exception-recovery-03.png": "requirements/fig-01-exception-recovery-03.png",
    "fig-06-system-architecture-01.png": "design/fig-06-system-architecture-01.png",
    "fig-06-message-state-machine-02.png": "design/fig-06-message-state-machine-02.png",
    "fig-02-message-inbox-01.png": "prototype/fig-02-message-inbox-01.png",
}


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def git_head(path: str) -> bytes:
    r = subprocess.run(["git", "show", f"HEAD:{path}"], capture_output=True)
    if r.returncode != 0:
        raise RuntimeError(f"git show 失败 {path}: {r.stderr.decode(errors='replace')}")
    return r.stdout


def main() -> None:
    ok = True

    # 1) 新 PNG 尺寸与格式
    print("=== 1. 修复图尺寸 ===")
    for name, rel in FIXED_ASSETS.items():
        with Image.open(ASSETS / rel) as im:
            dims, fmt = im.size, im.format
        exp = EXPECTED_DIMS[name]
        flag = "OK" if dims == exp and fmt == "PNG" else "FAIL"
        if flag == "FAIL":
            ok = False
        print(f"  [{flag}] {name}: {dims} {fmt} (期望 {exp})")

    # 2) docx zip 完整性 + 非 media 条目逐字节未变 + 图片显示尺寸不变
    print("\n=== 2. docx 完整性与内容不变性 ===")
    for path in DOCX:
        cur = Path(path).read_bytes()
        old = git_head(path)
        with zipfile.ZipFile(io.BytesIO(cur)) as zc, zipfile.ZipFile(io.BytesIO(old)) as zo:
            bad = zc.testzip()
            names_c = [i.filename for i in zc.infolist()]
            names_o = [i.filename for i in zo.infolist()]
            same_names = names_c == names_o
            changed = []
            for n in names_o:
                a, b = zo.read(n), zc.read(n)
                if a != b:
                    changed.append(n)
            non_media_changed = [n for n in changed if not n.startswith("word/media/")]
            # document.xml 中的 wp:extent cx/cy 应完全一致
            doc_c, doc_o = zc.read("word/document.xml"), zo.read("word/document.xml")
            ext_same = doc_c == doc_o
        good = (bad is None and same_names and not non_media_changed and ext_same
                and all(n.startswith("word/media/") for n in changed))
        if not good:
            ok = False
        print(f"  [{'OK' if good else 'FAIL'}] {Path(path).name}")
        print(f"       zip完整={bad is None} 条目一致={same_names} "
              f"document.xml未变={ext_same} 变更条目={changed}")
        if non_media_changed:
            print(f"       !! 非图片条目被改动: {non_media_changed}")

    # 3) docx 内嵌图与修复后 assets 源图哈希一致
    print("\n=== 3. docx 内嵌图 / assets 源图 哈希对应 ===")
    asset_hashes = {sha((ASSETS / rel).read_bytes()): name
                    for name, rel in FIXED_ASSETS.items()}
    for path in DOCX:
        with zipfile.ZipFile(path) as z:
            found = {}
            for info in z.infolist():
                if info.filename.startswith("word/media/") and info.filename.endswith(".png"):
                    h = sha(z.read(info.filename))
                    if h in asset_hashes:
                        found[info.filename] = asset_hashes[h]
            print(f"  {Path(path).name}: 命中修复图 {len(found)} 张 -> {sorted(found.values())}")
            if not found:
                ok = False
                print("       !! 未找到任何修复图")

    # 4) 未修复图（日志/ER）应保持原哈希
    print("\n=== 4. 未修复证据图保持原样 ===")
    for rel in ["validation/evidence-05-contract-validation-01.png",
                "database/fig-03-entity-relationship-01.png"]:
        h = sha((ASSETS / rel).read_bytes())
        print(f"  {rel}: {h[:16]}")
        with zipfile.ZipFile(RELEASE / "05_初步验证.docx") as z5, \
             zipfile.ZipFile(RELEASE / "03_数据库设计.docx") as z3:
            embedded = [sha(z.read(i.filename))
                        for z in (z5, z3)
                        for i in z.infolist()
                        if i.filename.startswith("word/media/") and i.filename.endswith(".png")]
        if h in embedded:
            print("       OK 文档内仍为原图")
        else:
            ok = False
            print("       !! 文档内未见原图哈希")

    print("\n=== 结论:", "全部通过" if ok else "存在失败项", "===")
    raise SystemExit(0 if ok else 1)


if __name__ == "__main__":
    main()
