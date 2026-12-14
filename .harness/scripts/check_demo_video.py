#!/usr/bin/env python3
"""CL-02 单一闭环演示视频独立验证器（Harness 治理层，非产品代码）。

由 Super 依据 CL-02 DoD（只演示一个完整业务闭环；含状态回流；时长与内容经人工
复核）、QA-Agent 角色规则与 CL-01 演示运行时能力定义；本文件位于受保护路径，
QA 无权修改。CL-02 human_required=true 且 verification.manual=true：verify 须
--human-approved-by "廖俊健"，本验证器只做客观结构与时长核对，不代替人工复核。

量化阈值（8 项，全部硬性；任一不满足即退出码 1）：
  1. 视频文件与规格     1/1：docs/testing/cl02-demo.mp4 存在、非空、
                             <= --max-mb（Git 大文件警戒线内）、ftyp 盒可解析
  2. 时长实测           1/1：解析 MP4 moov/mvhd 得真实时长（秒），
                             落在 [--min-seconds, --max-seconds]（默认 300~480，
                             即 5~8 分钟）；不依赖 ffprobe，纯标准库
  3. 分镜证据结构       1/1：.harness/evidence/CL-02/demo-video.json 可解析，
                             meta 含视频路径/SHA-256/录制时间/环境/Git HEAD/模式，
                             segments 非空且每条含 stage/start/end
  4. 单一闭环           5/5：五阶段（接收/展示/处理/回复/状态回流）各被至少一个
                             分镜段覆盖；single_loop=true 且 thread_message_id
                             非空（只演示一条消息线程，不拼接多闭环）
  5. 状态回流           2/2：存在 feedback 分镜段；证据声明平台侧与入口侧状态
                             一致（consistent=true）且如实标注演示模式
  6. 哈希绑定           2/2：视频实际 SHA-256 与证据登记一致；报告登记同一哈希
  7. 报告字段           1/1：docs/testing/cl02-demo-video-report.md 含
                             时长/分镜/环境/证据路径/人工复核/模式 六字段
  8. 凭据红线           0 处：证据 JSON 与报告文本无硬编码凭据字面量

边界说明：
- 时长为 MP4 容器实测值，非估算；内容是否「一个完整业务闭环」由分镜证据结构化
  声明 + 人工复核共同承担，本验证器不观看视频、不冒充内容审查。
- 演示模式（CL-01 demo 运行时，MockTransport）与真机模式均允许，但证据与报告
  必须如实标注 mode，不得把演示模式冒充平台真机收发。
- 视频文件不进 verification.files（二进制），其哈希经证据 JSON 传递锚定：
  更换视频必须更新证据 JSON，触发本任务重新验证。
- 只用 Python 标准库，跨平台、可重跑；--root 仅用于自测夹具。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

MIN_SECONDS = 300
MAX_SECONDS = 480
MAX_MB = 50

VIDEO_FILE = "docs/testing/cl02-demo.mp4"
EVIDENCE_FILE = ".harness/evidence/CL-02/demo-video.json"
REPORT_FILE = "docs/testing/cl02-demo-video-report.md"
LOOP_STAGES = ("receive", "display", "process", "reply", "feedback")
META_FIELDS = ("video", "sha256", "recorded_at", "environment", "git_head", "mode")
REPORT_FIELDS = ("时长", "分镜", "环境", "证据路径", "人工复核", "模式")
HARDCODED_CREDENTIAL = re.compile(
    r"(?i)(?:app[_-]?secret|client[_-]?secret|access[_-]?token|api[_-]?key|"
    r"encrypt[_-]?key|aes[_-]?key|verification[_-]?token|password)[\"']?\s*[:=]\s*"
    r"['\"][^'\"\s]{8,}['\"]"
)


class Report:
    def __init__(self) -> None:
        self.items: list[tuple[str, bool, list[str]]] = []

    def add(self, label: str, ok: bool, details: list[str] | None = None) -> None:
        self.items.append((label, bool(ok), details or []))

    def checks(self, label: str, checks: list[tuple[str, bool]]) -> None:
        passed = sum(1 for _, ok in checks if ok)
        self.add(
            f"{label} {passed}/{len(checks)}",
            passed == len(checks),
            [name for name, ok in checks if not ok],
        )

    def finish(self) -> int:
        passed = sum(1 for _, ok, _ in self.items if ok)
        for label, ok, details in self.items:
            print(f"[{'PASS' if ok else 'FAIL'}] {label}")
            for detail in details:
                print(f"       - {detail}")
        total = len(self.items)
        print(f"CL-02 demo video check: {'PASS' if passed == total else 'FAIL'} ({passed}/{total} 项通过)")
        return 0 if passed == total else 1


def read_text(path: Path) -> str:
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8", errors="ignore")


def iter_boxes(data: bytes, start: int, end: int):
    """迭代 [start, end) 范围内的 MP4 盒，产出 (type, payload_start, payload_end)。"""
    offset = start
    while offset + 8 <= end:
        size = int.from_bytes(data[offset:offset + 4], "big")
        box_type = data[offset + 4:offset + 8]
        header = 8
        if size == 1:
            if offset + 16 > end:
                return
            size = int.from_bytes(data[offset + 8:offset + 16], "big")
            header = 16
        elif size == 0:
            size = end - offset
        if size < header or offset + size > end:
            return
        yield box_type, offset + header, offset + size
        offset += size


def mp4_duration_seconds(path: Path) -> tuple[float, str]:
    """解析 ftyp 与 moov/mvhd 返回实测时长；失败返回 (0.0, 原因)。"""
    data = path.read_bytes()
    boxes = list(iter_boxes(data, 0, len(data)))
    if not boxes or boxes[0][0] != b"ftyp":
        return 0.0, "首个盒不是 ftyp，不是可解析的 MP4"
    for box_type, payload_start, payload_end in boxes:
        if box_type != b"moov":
            continue
        for inner_type, inner_start, inner_end in iter_boxes(data, payload_start, payload_end):
            if inner_type != b"mvhd":
                continue
            version = data[inner_start]
            if version == 1:
                timescale = int.from_bytes(data[inner_start + 20:inner_start + 24], "big")
                duration = int.from_bytes(data[inner_start + 24:inner_start + 32], "big")
            else:
                timescale = int.from_bytes(data[inner_start + 12:inner_start + 16], "big")
                duration = int.from_bytes(data[inner_start + 16:inner_start + 20], "big")
            if timescale <= 0:
                return 0.0, "mvhd timescale 非法"
            return duration / timescale, ""
    return 0.0, "未找到 moov/mvhd（时长不可实测）"


def check_video_file(root: Path, max_mb: int, report: Report) -> tuple[Path, float]:
    path = root / VIDEO_FILE
    details: list[str] = []
    duration = 0.0
    if not path.is_file() or path.stat().st_size == 0:
        details.append(f"缺失或为空: {VIDEO_FILE}")
    else:
        size_mb = path.stat().st_size / (1024 * 1024)
        if size_mb > max_mb:
            details.append(f"体积 {size_mb:.1f} MB > {max_mb} MB（Git 大文件警戒线）")
        duration, reason = mp4_duration_seconds(path)
        if reason:
            details.append(reason)
    report.add("视频文件与规格 1/1" if not details else "视频文件与规格 0/1", not details, details)
    return path, duration


def check_duration(duration: float, minimum: int, maximum: int, report: Report) -> None:
    ok = minimum <= duration <= maximum
    report.add(
        f"时长实测 {duration:.1f}s（要求 {minimum}~{maximum}s）",
        ok,
        [] if ok else [f"实测时长 {duration:.1f}s 不在 [{minimum}, {maximum}] 区间"],
    )


def load_evidence(root: Path, report: Report) -> dict:
    path = root / EVIDENCE_FILE
    text = read_text(path)
    details: list[str] = []
    evidence: dict = {}
    if not text:
        details.append(f"缺失或为空: {EVIDENCE_FILE}")
    else:
        try:
            parsed = json.loads(text)
            evidence = parsed if isinstance(parsed, dict) else {}
            if not evidence:
                details.append("证据顶层必须是对象")
        except json.JSONDecodeError as exc:
            details.append(f"JSON 解析失败: {exc}")
    if evidence:
        meta = evidence.get("meta") or {}
        for field in META_FIELDS:
            value = meta.get(field)
            if not isinstance(value, str) or not value.strip():
                details.append(f"meta 缺少: {field}")
        segments = evidence.get("segments")
        if not isinstance(segments, list) or not segments:
            details.append("segments 必须是非空列表")
        else:
            for index, segment in enumerate(segments):
                if not isinstance(segment, dict) or not all(
                    key in segment for key in ("stage", "start", "end")
                ):
                    details.append(f"segments[{index}] 缺少 stage/start/end")
                elif not (
                    isinstance(segment["start"], (int, float))
                    and isinstance(segment["end"], (int, float))
                    and segment["start"] < segment["end"]
                ):
                    details.append(f"segments[{index}] 时间区间非法（须 start < end）")
    report.add("分镜证据结构 1/1" if not details else "分镜证据结构 0/1", not details, details)
    return evidence


def check_single_loop(evidence: dict, report: Report) -> None:
    segments = evidence.get("segments") or []
    stages = {segment.get("stage") for segment in segments if isinstance(segment, dict)}
    checks = [(f"阶段 {stage} 有分镜覆盖", stage in stages) for stage in LOOP_STAGES]
    checks.append(
        (
            "single_loop=true 且 thread_message_id 非空",
            evidence.get("single_loop") is True
            and bool(str(evidence.get("thread_message_id") or "").strip()),
        )
    )
    report.checks("单一闭环", checks)


def check_feedback(evidence: dict, report: Report) -> None:
    segments = evidence.get("segments") or []
    has_feedback = any(
        isinstance(segment, dict) and segment.get("stage") == "feedback" for segment in segments
    )
    feedback = evidence.get("feedback") or {}
    mode = str((evidence.get("meta") or {}).get("mode") or "")
    checks = [
        ("存在 feedback 分镜段", has_feedback),
        (
            "状态一致声明（consistent=true 且模式如实标注）",
            feedback.get("consistent") is True
            and bool(str(feedback.get("platform_status") or "").strip())
            and bool(str(feedback.get("entry_status") or "").strip())
            and mode in ("demo", "live"),
        ),
    ]
    report.checks("状态回流", checks)


def check_hash_binding(root: Path, video: Path, evidence: dict, report: Report) -> None:
    digest = ""
    if video.is_file() and video.stat().st_size > 0:
        digest = hashlib.sha256(video.read_bytes()).hexdigest()
    registered = str((evidence.get("meta") or {}).get("sha256") or "")
    report_text = read_text(root / REPORT_FILE)
    checks = [
        (
            "视频 SHA-256 与证据登记一致",
            bool(digest) and digest == registered,
        ),
        (
            "报告登记同一 SHA-256",
            bool(digest) and digest in report_text,
        ),
    ]
    report.checks("哈希绑定", checks)


def check_report(root: Path, report: Report) -> None:
    text = read_text(root / REPORT_FILE)
    details = [f"缺少字段: {field}" for field in REPORT_FIELDS if field not in text]
    report.add("报告字段 1/1" if not details else "报告字段 0/1", not details, details)


def check_credentials(root: Path, report: Report) -> None:
    hits: list[str] = []
    for relative in (EVIDENCE_FILE, REPORT_FILE):
        for number, line in enumerate(read_text(root / relative).splitlines(), 1):
            if HARDCODED_CREDENTIAL.search(line):
                hits.append(f"{relative}:{number}")
    report.add(
        "凭据红线 0 处",
        not hits,
        [f"命中位置: {', '.join(hits)}"] if hits else ["已扫描证据 JSON 与报告文本"],
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CL-02 单一闭环演示视频验证器")
    parser.add_argument("--root", help="待检查的仓库根目录（默认本脚本所在仓库）")
    parser.add_argument("--min-seconds", type=int, default=MIN_SECONDS)
    parser.add_argument("--max-seconds", type=int, default=MAX_SECONDS)
    parser.add_argument("--max-mb", type=int, default=MAX_MB)
    args = parser.parse_args(argv)
    if args.min_seconds <= 0 or args.max_seconds < args.min_seconds or args.max_mb <= 0:
        parser.error("须满足 0 < min-seconds <= max-seconds 且 max-mb > 0")
    root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parents[2]

    report = Report()
    video, duration = check_video_file(root, args.max_mb, report)
    check_duration(duration, args.min_seconds, args.max_seconds, report)
    evidence = load_evidence(root, report)
    check_single_loop(evidence, report)
    check_feedback(evidence, report)
    check_hash_binding(root, video, evidence, report)
    check_report(root, report)
    check_credentials(root, report)
    return report.finish()


if __name__ == "__main__":
    raise SystemExit(main())