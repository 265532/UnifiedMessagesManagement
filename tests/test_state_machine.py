"""状态机合法流转与异常分支单测。"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.core import state_machine as sm  # noqa: E402

LEGAL = (
    ("received", "stored"), ("received", "parse_failed"), ("received", "ignored"),
    ("parse_failed", "stored"), ("parse_failed", "dead"),
    ("stored", "displayed"), ("displayed", "processed"), ("processed", "replying"),
    ("replying", "replied"), ("replying", "send_failed"),
    ("send_failed", "replying"), ("send_failed", "dead"), ("replied", "confirmed"),
)


class StateMachineTests(unittest.TestCase):
    def test_all_legal_transitions_allowed(self):
        for source, target in LEGAL:
            with self.subTest(source=source, target=target):
                self.assertTrue(sm.can_transition(source, target))
                self.assertEqual(sm.transition(source, target), target)

    def test_illegal_transitions_rejected(self):
        for source, target in (
            ("received", "replied"), ("stored", "processed"), ("confirmed", "stored"),
        ):
            with self.subTest(source=source, target=target):
                self.assertFalse(sm.can_transition(source, target))
                with self.assertRaises(sm.TransitionError):
                    sm.transition(source, target)

    def test_unknown_states_rejected(self):
        with self.assertRaises(sm.TransitionError):
            sm.transition("bogus", "stored")
        self.assertFalse(sm.can_transition("received", "bogus"))

    def test_terminal_states_have_no_next(self):
        for state in ("confirmed", "ignored", "dead"):
            self.assertEqual(sm.ALLOWED_TRANSITIONS[state], ())


if __name__ == "__main__":
    unittest.main()
