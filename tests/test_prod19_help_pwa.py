"""PROD-19 帮助引导、快捷键与 PWA 回归：首次引导 / 快捷键弹层 / 全局错误页 / manifest / SW / 草稿。

全部离线：静态结构断言 + node --test 纯逻辑单测（缺失 node 时跳过对应项）；不发网络请求。
验证规则见 .harness/feature_list.json PROD-19；ADR-0007 无后端契约增量（前端静态资源为主）。
"""

import json
import shutil
import struct
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
SRC = WEB / "src"
PUBLIC = WEB / "public"
FROZEN_DEPS = {"vue", "element-plus", "axios", "vite", "@vitejs/plugin-vue", "eslint", "typescript"}


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def png_size(data: bytes) -> tuple[int, int]:
    """解析 PNG IHDR 宽高；非 PNG 返回 (0, 0)。"""
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n":
        return (0, 0)
    width, height = struct.unpack(">II", data[16:24])
    return (int(width), int(height))


class HelpOnboardingTests(unittest.TestCase):
    """首次引导 + 快捷键帮助弹层。"""

    def setUp(self):
        self.help_vue = read(SRC / "components" / "HelpOverlay.vue")
        self.help_js = read(SRC / "ui" / "help.js")
        self.app_vue = read(SRC / "App.vue")

    def test_help_overlay_component_has_shortcut_and_onboarding_modes(self):
        text = self.help_vue
        self.assertIn("快捷键", text)
        self.assertIn("首次引导", text)
        self.assertIn("ONBOARDING_STEPS", text)
        self.assertIn("SHORTCUTS", text)
        self.assertIn('role="dialog"', text)
        self.assertIn('aria-modal="true"', text)
        self.assertIn('defineEmits(["close", "finish-onboard"])', text)
        self.assertIn("onboard", text)
        self.assertIn("shortcuts", text)
        self.assertIn("Teleport", text)

    def test_help_logic_defines_shortcuts_onboarding_and_keys(self):
        text = self.help_js
        for token in ("SHORTCUTS", "ONBOARDING_STEPS", "resolveShortcut", "isTypingTarget",
                      "shouldShowOnboarding", "markOnboardingSeen", "ONBOARD_STORAGE_KEY"):
            self.assertIn(token, text)
        for token in ("Ctrl", "K", "1–8", "refresh", "Escape", "palette", "help", "close"):
            self.assertIn(token, text)

    def test_app_wires_help_overlay_onboarding_and_shortcut_handling(self):
        text = self.app_vue
        self.assertIn('import HelpOverlay from "./components/HelpOverlay.vue";', text)
        self.assertIn("<HelpOverlay", text)
        self.assertIn(':open="helpOpen"', text)
        self.assertIn(':mode="helpMode"', text)
        self.assertIn('@finish-onboard="finishOnboarding"', text)
        self.assertIn('@close="closeHelp"', text)
        self.assertIn("function openHelp()", text)
        self.assertIn("function maybeShowOnboarding()", text)
        self.assertIn("shouldShowOnboarding(window.localStorage)", text)
        self.assertIn("markOnboardingSeen(window.localStorage)", text)
        self.assertIn("resolveShortcut(event", text)
        self.assertIn("isTypingTarget(event.target)", text)
        self.assertIn('aria-label="快捷键帮助"', text)
        self.assertIn('@click="openHelp"', text)
        self.assertIn("maybeShowOnboarding();", text)

    def test_app_keydown_actions_cover_palette_help_views_refresh_close(self):
        text = self.app_vue
        for action in ('action.type === "palette"', 'action.type === "help"',
                       'action.type === "view"', 'action.type === "refresh"',
                       'action.type === "close"'):
            self.assertIn(action, text)
        self.assertIn("const view = views.value[action.index];", text)
        self.assertIn("if (helpOpen.value) closeHelp();", text)

    def test_node_help_logic_tests_pass(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("未安装 node，跳过 help.js 的 node --test")
        proc = subprocess.run(
            [node, "--test", str(SRC / "ui" / "help.test.js")],
            cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
        self.assertEqual(proc.returncode, 0, (proc.stdout + proc.stderr)[-1500:])
        self.assertRegex(proc.stdout + proc.stderr, r"fail 0")


class GlobalErrorPageTests(unittest.TestCase):
    """全局错误页：Vue errorHandler / window.error / unhandledrejection 统一兜底。"""

    def setUp(self):
        self.error_vue = read(SRC / "components" / "GlobalErrorPage.vue")
        self.errors_js = read(SRC / "ui" / "errors.js")
        self.main_js = read(SRC / "main.js")
        self.app_vue = read(SRC / "App.vue")

    def test_global_error_page_component_renders_fallback(self):
        text = self.error_vue
        self.assertIn("全局错误页", text)
        self.assertIn('role="alert"', text)
        self.assertIn("重新加载页面", text)
        self.assertIn("返回值班台", text)
        self.assertIn("defineEmits([\"retry\", \"dismiss\"])", text)
        self.assertIn("error.message", text)
        self.assertIn("不会自动重试或上传数据", text)

    def test_errors_module_captures_three_error_sources_and_keeps_first_cause(self):
        text = self.errors_js
        for token in ("reactive", "errorState", "reportFatal", "clearFatalError",
                      "installGlobalErrorHandling", "app.config.errorHandler",
                      '"window.error"', "unhandledrejection", "if (errorState.fatal) return"):
            self.assertIn(token, text)

    def test_main_js_installs_error_handling_and_registers_service_worker(self):
        text = self.main_js
        self.assertIn('import { installGlobalErrorHandling } from "./ui/errors.js";', text)
        self.assertIn('import { registerServiceWorker } from "./pwa/offline.js";', text)
        self.assertIn("installGlobalErrorHandling(app);", text)
        self.assertIn("registerServiceWorker()", text)
        self.assertIn("import.meta.env.PROD", text)
        self.assertIn("createApp(App)", text)
        self.assertIn('mount("#app")', text)

    def test_app_renders_global_error_page_and_keeps_existing_shell(self):
        text = self.app_vue
        self.assertIn('import GlobalErrorPage from "./components/GlobalErrorPage.vue";', text)
        self.assertIn('<GlobalErrorPage v-if="errorState.fatal"', text)
        self.assertIn('@retry="reloadPage"', text)
        self.assertIn('@dismiss="clearFatalError"', text)
        self.assertIn("function reloadPage()", text)
        self.assertIn("window.location.reload()", text)
        # 既有三栏 / 登录壳层仍在，错误页不是替换整页结构的破坏性改动
        for token in ("MessageWorkbench", "LoginView", "pane-stream", "pane-conversation", "pane-context"):
            self.assertIn(token, text)


class PwaManifestAndServiceWorkerTests(unittest.TestCase):
    """manifest.webmanifest + service worker 缓存静态资源与未发送草稿。"""

    def setUp(self):
        self.manifest = json.loads(read(PUBLIC / "manifest.webmanifest"))
        self.sw = read(PUBLIC / "sw.js")
        self.index_html = read(WEB / "index.html")
        self.offline_js = read(SRC / "pwa" / "offline.js")
        self.reply_vue = read(SRC / "components" / "ConversationReply.vue")
        self.styles = read(SRC / "styles.css")

    def test_manifest_declares_installable_app_fields(self):
        manifest = self.manifest
        self.assertEqual(manifest["start_url"], "/")
        self.assertEqual(manifest["scope"], "/")
        self.assertEqual(manifest["display"], "standalone")
        self.assertTrue(manifest["name"])
        self.assertTrue(manifest["short_name"])
        self.assertIn("theme_color", manifest)
        self.assertIn("background_color", manifest)
        self.assertEqual(manifest["lang"], "zh-CN")
        self.assertGreaterEqual(len(manifest["icons"]), 2)

    def test_manifest_icons_exist_as_png_with_declared_dimensions(self):
        sizes = set()
        for icon in self.manifest["icons"]:
            self.assertEqual(icon["type"], "image/png")
            path = PUBLIC / icon["src"].lstrip("/")
            self.assertTrue(path.is_file(), f"图标不存在: {icon['src']}")
            data = path.read_bytes()
            width, height = png_size(data)
            self.assertEqual(f"{width}x{height}", icon["sizes"])
            sizes.add(icon["sizes"])
            self.assertLess(len(data), 200_000)
        self.assertTrue({"192x192", "512x512"} <= sizes)
        self.assertIn("maskable", " ".join(icon.get("purpose", "") for icon in self.manifest["icons"]))

    def test_index_html_links_manifest_icons_and_theme(self):
        text = self.index_html
        self.assertIn('rel="manifest"', text)
        self.assertIn("/manifest.webmanifest", text)
        self.assertIn('name="theme-color"', text)
        self.assertIn("/icons/icon-192.png", text)
        self.assertIn('id="app"', text)
        self.assertIn("/src/main.js", text)

    def test_service_worker_lifecycle_and_offline_fallback(self):
        text = self.sw
        for token in ('addEventListener("install"', 'addEventListener("activate"', 'addEventListener("fetch"',
                      'addEventListener("message"', "caches.open", "skipWaiting", "clients.claim",
                      "offlineFallback", "PRECACHE_URLS", "request.mode === \"navigate\"",
                      "umm-shell-", "umm-drafts-v1", "/__drafts/"):
            self.assertIn(token, text)
        for asset in ('"/"', "/manifest.webmanifest", "/icons/icon-192.png", "/icons/icon-512.png"):
            self.assertIn(asset, text)

    def test_service_worker_never_caches_api_or_non_get(self):
        text = self.sw
        self.assertIn('request.method !== "GET"', text)
        self.assertIn("function isPrivatePath", text)
        for prefix in ('"/api/"', '"/ws/"', '"/webhooks/"'):
            self.assertIn(prefix, text)
        self.assertIn("if (isPrivatePath(url.pathname)) return;", text)
        self.assertIn('url.origin !== self.location.origin', text)
        # 草稿从缓存读、不走网络上传
        self.assertIn("readDraftFromCache", text)

    def test_offline_module_persists_drafts_and_registers_sw(self):
        text = self.offline_js
        for token in ("readDraft", "saveDraft", "clearStoredDraft", "mirrorDraft",
                      "registerServiceWorker", 'SERVICE_WORKER_URL = "/sw.js"',
                      'DRAFT_CACHE = "umm-drafts-v1"', 'STATIC_CACHE = "umm-shell-v1"',
                      "/__drafts/", "localStorage", "caches.open"):
            self.assertIn(token, text)

    def test_reply_component_restores_and_saves_drafts(self):
        text = self.reply_vue
        self.assertIn('from "../pwa/offline.js"', text)
        self.assertIn("readDraft(messageId)", text)
        self.assertIn("saveDraft(props.message.message_id, value)", text)
        self.assertIn("watch(text, (value)", text)
        self.assertIn("text.value = readDraft(messageId);", text)

    def test_styles_define_help_overlay_and_error_page_classes(self):
        text = self.styles
        for token in (".help-scrim", ".help-panel", ".help-keys", ".help-row", ".help-foot",
                      ".error-page", ".error-card", ".error-mark", ".error-actions", ".help-btn"):
            self.assertIn(token, text)
        self.assertIn("@media (max-width: 620px)", text)

    def test_node_offline_logic_tests_pass(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("未安装 node，跳过 offline.js 的 node --test")
        proc = subprocess.run(
            [node, "--test", str(SRC / "pwa" / "offline.test.js")],
            cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
        self.assertEqual(proc.returncode, 0, (proc.stdout + proc.stderr)[-1500:])
        self.assertRegex(proc.stdout + proc.stderr, r"fail 0")

    def test_no_new_frontend_dependencies(self):
        package = json.loads(read(WEB / "package.json"))
        deps = set(package["dependencies"]) | set(package["devDependencies"])
        self.assertEqual(deps, FROZEN_DEPS)

    def test_new_pwa_assets_keep_platform_isolation_and_no_secrets(self):
        files = [
            SRC / "ui" / "help.js", SRC / "ui" / "help.test.js",
            SRC / "pwa" / "offline.js", SRC / "pwa" / "offline.test.js",
            SRC / "ui" / "errors.js", SRC / "components" / "HelpOverlay.vue",
            SRC / "components" / "GlobalErrorPage.vue", PUBLIC / "sw.js",
            PUBLIC / "manifest.webmanifest",
        ]
        forbidden = ("open.feishu.cn", "oapi.dingtalk.com", "api.dingtalk.com",
                     "dingtalk_stream", "app_secret", "appSecret", "access_token=", "api_key")
        for path in files:
            text = read(path)
            for token in forbidden:
                self.assertNotIn(token, text, f"{path.name} 出现禁用标记: {token}")

    def test_build_copies_pwa_assets_when_dist_exists(self):
        dist = WEB / "dist"
        if not dist.is_dir():
            self.skipTest("web/dist 不存在（未执行 npm run build）")
        for rel in ("manifest.webmanifest", "sw.js", "icons/icon-192.png", "icons/icon-512.png"):
            self.assertTrue((dist / rel).is_file(), f"构建产物缺少 {rel}")
        built_index = read(dist / "index.html")
        self.assertIn("manifest.webmanifest", built_index)


if __name__ == "__main__":
    unittest.main()
