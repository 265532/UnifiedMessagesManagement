"""消息状态机，对齐冻结设计 docs/design/state-machine.md。

禁止跨状态跳跃；异常分支（parse_failed / send_failed / dead / ignored）可追踪。
"""

from __future__ import annotations

ALLOWED_TRANSITIONS = {
    "received": ("stored", "parse_failed", "ignored"),
    "parse_failed": ("stored", "dead"),
    "stored": ("displayed",),
    "displayed": ("processed",),
    "processed": ("replying",),
    "replying": ("replied", "send_failed"),
    "send_failed": ("replying", "dead"),
    "replied": ("confirmed",),
    "confirmed": (),
    "ignored": (),
    "dead": (),
}


class TransitionError(ValueError):
    """非法状态流转。"""


def can_transition(source: str, target: str) -> bool:
    """返回该流转是否被状态机允许；未知状态一律拒绝。"""
    if source not in ALLOWED_TRANSITIONS:
        return False
    return target in ALLOWED_TRANSITIONS[source]


def transition(source: str, target: str) -> str:
    """执行合法流转并返回目标状态，非法流转抛 TransitionError。"""
    if not can_transition(source, target):
        raise TransitionError(f"非法状态流转: {source} -> {target}")
    return target
