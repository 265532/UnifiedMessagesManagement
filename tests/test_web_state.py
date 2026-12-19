"""IM-05 前端状态覆盖与失败可见性单测。"""

import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
WEB = ROOT / "web" / "src"

OPTIMISTIC_SUCCESS = re.compile(r"(?:status|state)\s*[:=]\s*['\"]replied['\"]")


def js_object_keys(text, name):
    match = re.search(rf"export const {name} = \{{(.*?)\}};", text, re.S)
    if not match:
        raise ValueError(f"缺少对象: {name}")
    return set(re.findall(r"(\w+)\s*:", match.group(1)))


def require_no_optimistic(text):
    if OPTIMISTIC_SUCCESS.search(text):
        raise ValueError("回复区存在乐观假报成功")
    return True


class WebStateTests(unittest.TestCase):
    def setUp(self):
        self.state_js = (WEB / "store" / "state.js").read_text(encoding="utf-8")
        self.reply_vue = (WEB / "components" / "ConversationReply.vue").read_text(encoding="utf-8")

    def test_status_labels_match_frozen_schema(self):
        contract = json.loads(
            (ROOT / "contracts" / "message.schema.json").read_text(encoding="utf-8")
        )
        expected = set(contract["properties"]["status"]["enum"])
        self.assertEqual(js_object_keys(self.state_js, "STATUS_LABELS"), expected)

    def test_connection_labels_cover_recovery_states(self):
        keys = js_object_keys(self.state_js, "CONNECTION_LABELS")
        self.assertTrue({"online", "reconnecting", "polling", "offline"}.issubset(keys))

    def test_failure_states_are_visible(self):
        for token in ("replying", "send_failed", "unauthorized"):
            self.assertIn(token, self.state_js)
        self.assertIn("retry", self.reply_vue)
        self.assertIn("dead", self.reply_vue)

    def test_no_optimistic_success_in_reply_component(self):
        self.assertTrue(require_no_optimistic(self.reply_vue))
        with self.assertRaises(ValueError):
            require_no_optimistic("status = 'replied'")

    def test_js_object_helper_rejects_missing_object(self):
        with self.assertRaises(ValueError):
            js_object_keys("const x = 1;", "STATUS_LABELS")

    def test_all_six_views_have_components(self):
        for name in (
            "MessageWorkbench", "ConversationReply", "TodoCenter",
            "StatusTimeline", "FailureCenter", "LoginView",
        ):
            path = WEB / "components" / f"{name}.vue"
            self.assertTrue(path.is_file() and path.stat().st_size > 0)

    def test_empty_and_loading_states_declared(self):
        workbench = (WEB / "components" / "MessageWorkbench.vue").read_text(encoding="utf-8")
        # UI 降噪 P0（docs/design/ui/ui-optimization-plan.md）：空态文案去掉"（空态）"工程标注，
        # 断言改为净化后的用户文案；用例意图（空态/加载态必须声明）不变。
        self.assertIn("暂无待处理消息", workbench)
        self.assertIn("loading", workbench)


if __name__ == "__main__":
    unittest.main()
