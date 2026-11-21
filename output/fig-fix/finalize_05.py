#!/usr/bin/env python
"""Word/WPS 关闭 05_初步验证.docx 后，一键落地本轮补充并收尾。

用法（在仓库根执行）：
    python output/fig-fix/finalize_05.py

做的事：
  1. 检查目标文件是否仍被独占；被占用则给出明确提示并退出（退出码 2）。
  2. 重新对「当前磁盘版本」跑 patch_05_dingtalk.py --apply，
     保证即使 Word 关闭前又保存过，改动仍基于最新版本且不丢目录域。
  3. 逐一验证：3.4 三层内容、表 1 备注、目录 PAGEREF、图片数、zip 完整性。
  4. 重算 release-manifest.md 中 05 的大小与 SHA-256。
"""
from __future__ import annotations

import hashlib
import re
import subprocess
import sys
import zipfile
from pathlib import Path

DOCX = Path("docs/submissions/release/05_初步验证.docx")
MANIFEST = Path("docs/submissions/review/release-manifest.md")


def main() -> int:
    raw = DOCX.read_bytes()
    # 探测写权限
    try:
        with DOCX.open("r+b"):
            pass
    except PermissionError:
        print("BLOCKED: 05_初步验证.docx 仍被 Word/WPS 独占。"
              "请关闭该文档（不要只是最小化），然后重新运行本脚本。")
        return 2

    r = subprocess.run([sys.executable, "output/fig-fix/patch_05_dingtalk.py", "--apply"],
                       capture_output=True, text=True)
    print(r.stdout.strip())
    if r.returncode != 0:
        print("patch 失败:", r.stderr.strip()[-800:])
        return 1

    # 验证
    with zipfile.ZipFile(DOCX) as z:
        assert z.testzip() is None, "zip 损坏"
        s = z.read("word/document.xml").decode("utf-8")
        media = [n for n in z.namelist() if n.startswith("word/media/")]
    for key in ("A 层｜真实平台通道已实测", "B 层｜仅单元测试覆盖", "C 层｜尚未验证",
                "demo 原型已实测", "验签仅单测覆盖", "回执需接平台订阅",
                "结论边界：以上证据只证明"):
        assert key in s, f"缺少关键内容: {key}"
    pageref = re.findall(r'PAGEREF[^<]*</w:instrText>.*?<w:t>(\d+)</w:t>', s, re.S)
    assert pageref == ['1', '1', '2', '2', '3', '4', '5', '5', '6'], f"目录域被破坏: {pageref}"
    assert len(media) == 2, f"图片数异常: {len(media)}"
    print("验证通过：3.4 三层内容 / 表 1 备注 / 目录域 / 2 张图片 / zip 完整性")

    # 重算发布清单
    new_hash = hashlib.sha256(DOCX.read_bytes()).hexdigest()
    new_size = DOCX.stat().st_size
    txt = MANIFEST.read_text(encoding="utf-8")
    line = f'| `05_初步验证.docx` | {new_size} | `{new_hash}` |'
    txt2, n = re.subn(r'\| `05_初步验证\.docx` \| \d+ \| `[0-9a-f]{64}` \|', line, txt)
    if n != 1:
        print("WARN: 发布清单 05 行未匹配，请手工核对")
    else:
        MANIFEST.write_text(txt2, encoding="utf-8")
        print("已更新发布清单:", line)
    print("完成。建议随后运行 python .harness/scripts/harness.py pre-commit 并本地提交。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
