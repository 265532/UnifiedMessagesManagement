"""IM-01 验证器的回归用例：覆盖 2026-11-27 补强的三处判定缺陷。"""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import check_scaffold


class ScaffoldCheckTestCase(unittest.TestCase):
    def setUp(self):
        # Keep temporary Git fixtures independent from a hook's inherited Git variables.
        isolated_env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        self._git_env = patch.dict(os.environ, isolated_env, clear=True)
        self._git_env.start()
        self.addCleanup(self._git_env.stop)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def write(self, relative, text):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def init_git_and_add(self, relative):
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        subprocess.run(
            ["git", "add", relative], cwd=self.root, check=True,
            capture_output=True, text=True,
        )

    def test_env_file_in_subdirectory_is_tracked(self):
        self.write("deploy/.env.production", "APP=1\n")
        self.init_git_and_add("deploy/.env.production")
        hits, used_git = check_scaffold.tracked_env_files(self.root)
        self.assertTrue(used_git)
        self.assertIn("deploy/.env.production", hits)

    def test_env_example_is_not_a_hit(self):
        self.write(".env.example", "FEISHU_APP_ID=\n")
        self.init_git_and_add(".env.example")
        hits, _ = check_scaffold.tracked_env_files(self.root)
        self.assertEqual(hits, [])

    def test_fallback_scans_subdirectories_without_git(self):
        self.write("config/.env.local", "APP=1\n")
        hits, used_git = check_scaffold.tracked_env_files(self.root)
        self.assertFalse(used_git)
        self.assertIn("config/.env.local", hits)

    def test_json_style_credential_is_detected(self):
        payload = "{" + '"app_' + 'secret": "supersecret123456"' + "}"
        self.assertIsNotNone(check_scaffold.HARDCODED_CREDENTIAL.search(payload))
        self.write("src/main.py", "CONFIG = " + payload + "\n")
        report = check_scaffold.Report()
        check_scaffold.check_hardcoded_credentials(self.root, report)
        self.assertFalse(report.items[-1][1])

    def test_comment_line_is_not_flagged(self):
        commented = "# app_" + 'secret = "examplesecret123456"'
        self.write("src/main.py", commented + "\n")
        report = check_scaffold.Report()
        check_scaffold.check_hardcoded_credentials(self.root, report)
        self.assertTrue(report.items[-1][1])

    def test_assignment_form_still_detected(self):
        assigned = "app_" + 'secret = "supersecret123456"'
        self.write("src/main.py", assigned + "\n")
        report = check_scaffold.Report()
        check_scaffold.check_hardcoded_credentials(self.root, report)
        self.assertFalse(report.items[-1][1])


if __name__ == "__main__":
    unittest.main()
