#!/usr/bin/env python
"""同步 05 钉钉验证补充后，关联审查报告的口径。

只更新事实陈述，不修改任何质量门状态、passes 或验收结论。
"""
from __future__ import annotations

from pathlib import Path

OPEN_ISSUES = Path("docs/submissions/review/open-issues.md")
FINAL = Path("docs/submissions/review/final-acceptance-report.md")
SECURITY = Path("docs/submissions/review/security-redaction-report.md")


def rep(path: Path, old: str, new: str) -> None:
    s = path.read_text(encoding="utf-8")
    if old not in s:
        raise RuntimeError(f"{path} 未找到待替换文本: {old[:60]}")
    path.write_text(s.replace(old, new, 1), encoding="utf-8")
    print("已同步", path)


def main() -> None:
    # ---- open-issues OI-01 ----
    rep(OPEN_ISSUES,
        "| OI-01 | 钉钉平台侧证据 | 据用户陈述，已有真实收发、回调和回执；截图、日志、消息 ID、复跑步骤、时间和环境尚未归档 | `05_初步验证` 保留证据位，现阶段不得写成已复核通过 |",
        "| OI-01 | 钉钉平台侧证据 | 已归档 demo 原型的验证记录与 2 张脱敏截图，及本会话 40 个单测的真实命令/输出/退出码；按 A 真实平台实测、B 仅单测覆盖、C 未验证三层如实标注 | 证据只证明钉钉平台侧通道在 demo 原型（Flask+SQLite、UMM_MODE=mock）中可用；平台回执、飞书接收方向仍未验证，不得写成统一 Web 产品闭环验证通过 |")

    # ---- 终验报告第 3 节 ----
    rep(FINAL,
        "| 钉钉真实证据 | 待归档 | 用户陈述已有收发、回调、回执，但无截图、日志、ID、复跑步骤、时间和环境 |",
        "| 钉钉真实证据 | 已归档、分层标注 | 已归档 demo 验证记录、2 张脱敏截图及 40 个单测的命令/输出/退出码；发送方向与 Stream 真人入站为 demo 历史实测，HTTP 回调验签仅单测覆盖，平台回执未接入。证据来自独立原型（Flask+SQLite、UMM_MODE=mock），不等于本设计产品已实现 |")

    # ---- 终验报告第 4 节人工清单第 4 条 ----
    rep(FINAL,
        "4. 归档钉钉真实收发、回调、回执截图与日志，并补齐环境、时间、消息 ID、复跑步骤和退出码；同步更新 `05_初步验证.docx`。",
        "4. 钉钉证据已按三层口径归档并同步 `05_初步验证.docx`（见 3.4 与 `assets/validation/evidence-05-dingtalk-verification.txt`）。人工仍需：接入平台回执与状态订阅、打通飞书接收方向、在 Word/WPS 中逐页复核脱敏截图与目录页码。官方提交前须重新 `F9` 更新目录并实测页数。")

    # ---- 脱敏报告：范围与「真实平台验证证据」行 ----
    rep(SECURITY,
        "> 复核时间：2026-11-20；范围：`docs/submissions/source/`、`docs/submissions/assets/`、`docs/submissions/release/` 中的可审查文本与图片；全程排除 `demo`。",
        "> 复核时间：2026-11-20；补充复核：2026-11-21（新增 2 张 demo 来源的钉钉验证截图，已脱敏后归档）。范围：`docs/submissions/source/`、`docs/submissions/assets/`、`docs/submissions/release/` 中的可审查文本与图片；`demo` 原始目录仍排除，仅引入其验证截图的脱敏副本。")
    rep(SECURITY,
        "| 真实平台验证证据 | 当前无钉钉/飞书真实后台截图，因此不存在未脱敏的平台数据进入提交包的风险 |",
        "| 真实平台验证证据 | 新增 `assets/validation/evidence-05-dingtalk-group-01.png` 与 `evidence-05-dingtalk-stream-02.png`：真实姓名、群名、会话 ID、内部聊天预览、真人头像均已遮盖，AppKey/AppSecret/Webhook token/加签密钥/userId 等凭证未写入；原图保留在 `main` 分支 demo 供复核，不进入提交包 |")


if __name__ == "__main__":
    main()
