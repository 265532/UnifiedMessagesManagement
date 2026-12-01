"""Adapter 接口占位单测：只留接口，绝不发生真实平台调用。"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.adapters.base import PlatformAdapter  # noqa: E402
from src.adapters.dingtalk import DingTalkAdapter  # noqa: E402
from src.adapters.feishu import FeishuAdapter  # noqa: E402


class AdapterInterfaceTests(unittest.TestCase):
    def test_interface_exposes_required_methods(self):
        for name in ("normalize", "build_send_payload", "verify_signature", "send"):
            self.assertTrue(hasattr(PlatformAdapter, name))

    def test_feishu_placeholder_does_not_call_platform(self):
        adapter = FeishuAdapter()
        with self.assertRaises(NotImplementedError):
            adapter.normalize({"event": "x"})
        with self.assertRaises(NotImplementedError):
            adapter.send({"text": "x"})

    def test_dingtalk_placeholder_does_not_call_platform(self):
        adapter = DingTalkAdapter()
        with self.assertRaises(NotImplementedError):
            adapter.build_send_payload({"text": "x"})
        with self.assertRaises(NotImplementedError):
            adapter.verify_signature({}, b"body")
        with self.assertRaises(NotImplementedError):
            adapter.send({"text": "x"})


if __name__ == "__main__":
    unittest.main()
