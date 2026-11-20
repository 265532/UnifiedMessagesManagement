#!/usr/bin/env python
"""把修复后的 PNG 同步到 assets 源图与 docx 内嵌图片。

按「原图 SHA-256 匹配」定位 docx 中 word/media/*.png，避免按文件名猜测出错；
同一张源图被多份 docx 引用时（如接收展示图、消息工作台截图）会全部命中。
只替换图片二进制，document.xml / rels / 样式等所有其他条目逐字节保持不变，
因此 wp:extent 显示尺寸、分页、目录域结果均不受影响。
"""
from __future__ import annotations

import argparse
import hashlib
import shutil
import zipfile
from pathlib import Path

ASSETS = Path("docs/submissions/assets")
RELEASE = Path("docs/submissions/release")

# 修复图输出名 -> assets 相对路径
FIXED = {
    "fig-01-message-receive-display-01.png": "requirements/fig-01-message-receive-display-01.png",
    "fig-01-message-reply-feedback-02.png": "requirements/fig-01-message-reply-feedback-02.png",
    "fig-01-exception-recovery-03.png": "requirements/fig-01-exception-recovery-03.png",
    "fig-06-system-architecture-01.png": "design/fig-06-system-architecture-01.png",
    "fig-06-message-state-machine-02.png": "design/fig-06-message-state-machine-02.png",
    "fig-02-message-inbox-01.png": "prototype/fig-02-message-inbox-01.png",
}

DOCX = [
    RELEASE / "01_需求分析.docx",
    RELEASE / "02_原型设计.docx",
    RELEASE / "05_初步验证.docx",
    RELEASE / "06_其他/设计文档精简版.docx",
]


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True, help="修复图输出目录")
    ap.add_argument("--apply", action="store_true", help="真正写入；默认只预演")
    a = ap.parse_args()
    src = Path(a.src)

    # 旧图哈希 -> 新图字节
    mapping: dict[str, bytes] = {}
    for name, rel in FIXED.items():
        new = (src / name).read_bytes()
        old = (ASSETS / rel).read_bytes()
        if sha(old) == sha(new):
            raise RuntimeError(f"新旧图片相同，疑似未修复: {rel}")
        mapping[sha(old)] = new
        print(f"[映射] {rel}  {sha(old)[:12]} -> {sha(new)[:12]}  ({len(old)} -> {len(new)} B)")

    # 统计每份 docx 会命中哪些 media
    plan: dict[Path, dict[str, bytes]] = {}
    for docx in DOCX:
        hits = {}
        with zipfile.ZipFile(docx) as z:
            for info in z.infolist():
                if info.filename.startswith("word/media/") and info.filename.lower().endswith(".png"):
                    data = z.read(info.filename)
                    if sha(data) in mapping:
                        hits[info.filename] = mapping[sha(data)]
        plan[docx] = hits
        print(f"[预演] {docx}  命中 {len(hits)} 处: {', '.join(sorted(hits))}")

    if not a.apply:
        print("\n预演完成，未写入任何文件。加 --apply 执行。")
        return

    # 1) 覆盖 assets 源图
    for name, rel in FIXED.items():
        dst = ASSETS / rel
        shutil.copyfile(src / name, dst)
        print(f"[写入] {dst}")

    # 2) 逐份重写 docx，只替换命中的 media，保留其余 ZipInfo 元数据
    for docx, hits in plan.items():
        tmp = docx.with_suffix(".docx.tmp")
        with zipfile.ZipFile(docx) as zin, zipfile.ZipFile(tmp, "w") as zout:
            for info in zin.infolist():
                data = hits.get(info.filename)
                if data is None:
                    data = zin.read(info.filename)
                # 复制原 ZipInfo（含压缩方式、时间戳、外部属性）
                zi = zipfile.ZipInfo(info.filename, date_time=info.date_time)
                zi.compress_type = info.compress_type
                zi.external_attr = info.external_attr
                zi.internal_attr = info.internal_attr
                zi.create_system = info.create_system
                zi.comment = info.comment
                zi.extra = info.extra
                zout.writestr(zi, data)
        tmp.replace(docx)
        print(f"[写入] {docx}  ({len(hits)} 张图片)")

    # 3) 输出新的 docx 哈希，供发布清单更新
    print("\n=== 更新后的 docx SHA-256（用于 release-manifest.md） ===")
    for docx in DOCX:
        print(f"{docx.as_posix().split('release/')[-1]}\t{sha(docx.read_bytes())}\t{docx.stat().st_size}")


if __name__ == "__main__":
    main()
