# PROD-19 设计：帮助引导、快捷键与 PWA

- 任务：`.harness/feature_list.json` → PROD-19（G8 / phase 8 / Must，依赖 PROD-08）
- 契约依据：ADR-0007 本项为「只读聚合为主，复用既有路由；如需新增只读端点…」——**本轮无后端契约增量**
  （不开新 API、不改 `contracts/openapi.json`，31 路径 / 55 schema 不变），产物为前端静态资源与客户端逻辑。
- 实施日期：2026-12-20
- 关联：`web/src/ui/help.js`、`web/src/components/HelpOverlay.vue`、`web/src/ui/errors.js`、
  `web/src/components/GlobalErrorPage.vue`、`web/src/pwa/offline.js`、`web/public/sw.js`、
  `web/public/manifest.webmanifest`、`web/public/icons/`、`web/index.html`、`web/src/main.js`、
  `web/src/App.vue`、`web/src/components/ConversationReply.vue`、`web/src/styles.css`、
  `tests/test_prod19_help_pwa.py`

## 1. 目标

补齐「首次使用有人带、键盘操作可查、出错不白屏、可安装可离线读缓存」四件事：

1. **首次引导**：登录后首次进入控制台自动弹出 4 步引导（一个入口 / 三栏各司其职 / 状态以服务端为准 /
   键盘更快），`开始值班`/`跳过`/Esc/点遮罩后写本机标记 `umm.onboarded.v1`，此后不再自动弹出。
2. **快捷键帮助弹层**：顶栏「?」按钮或键盘 `?` 打开，列出全部快捷键；`Esc` 关闭；任意时刻可再开。
3. **全局错误页**：Vue 渲染/事件异常、`window.error`、`unhandledrejection` 统一收敛为第一条根因，
   `GlobalErrorPage.vue` 全屏兜底（不白屏、不自动重试、不上传数据），可「重新加载页面」或「返回值班台」。
4. **PWA**：`manifest.webmanifest`（standalone、图标 192/512）、Service Worker 缓存静态资源与未发送草稿；
   断网时页面外壳可从缓存加载、未发送草稿仍可读。

## 2. 引导与快捷键

- **`web/src/ui/help.js`**（纯逻辑，可 `node --test`）：
  - `ONBOARDING_STEPS`（4 步，key/title/body）；
  - `SHORTCUTS` 5 条：`Ctrl / ⌘ + K` 命令面板、`?` 快捷键帮助、`Alt + 1–7` 切换主视图（消息值班台 /
    待办中心 / 状态回流 / 异常与恢复 / 数据反馈 / 运维面板 / 设置中心）、`Alt + R` 刷新数据、`Esc` 关闭弹层；
  - `resolveShortcut(event, {typing, authenticated})`：Ctrl/⌘+K 与 Esc 始终有效；`?`（含 Shift+/）在输入框
    聚焦时不触发；Alt 组合仅登录态生效；其他组合返回 null；
  - `isTypingTarget`：INPUT/TEXTAREA/SELECT/contentEditable；
  - `shouldShowOnboarding(storage)` / `markOnboardingSeen(storage)`：存储不可用时保守返回 false，不反复打扰。
- **`web/src/components/HelpOverlay.vue`**：同一组件两种模式（`mode="onboard" | "shortcuts"`），
  `<Teleport to="body">` + `role="dialog" aria-modal`；引导有步骤圆点/上一步/下一步/跳过/开始值班；
  快捷键模式渲染 `SHORTCUTS` 的 `<kbd>` 与说明；`close` / `finish-onboard` 事件。
- **`App.vue`**：`helpOpen`/`helpMode`；`openHelp()`、`closeHelp()`（引导被关也记已看）、`finishOnboarding()`、
  `maybeShowOnboarding()`（`onMounted` 自动登录成功与 `onLogin` 成功后调用）；`onKeydown` 统一走
  `resolveShortcut`；顶栏加「?」按钮（`aria-label="快捷键帮助"`）。

## 3. 全局错误页

- **`web/src/ui/errors.js`**：`errorState = reactive({ fatal: null })`；`describeFatal()` 取
  `name/message(≤500)/source/at`；`reportFatal()` 只保留第一条根因；`clearFatalError()`；
  `installGlobalErrorHandling(app, win)` 注册 `app.config.errorHandler`、`window.error`（仅带 `error` 对象）、
  `unhandledrejection`。
- **`web/src/main.js`**：`createApp(App)` → `installGlobalErrorHandling(app)` → `mount("#app")`；
  仅 `import.meta.env.PROD` 时 `registerServiceWorker()`（避免开发态缓存干扰 Vite HMR）。
- **`web/src/components/GlobalErrorPage.vue`**：`role="alert"` 全屏页，展示错误名/来源/时间/详情，
  「重新加载页面」（`window.location.reload()`）与「返回值班台」（清 fatal 状态回原壳层）；
  声明「不会自动重试或上传数据」。`App.vue` 顶层 `v-if="errorState.fatal"` 渲染，其余保持原登录/控制台壳层。

## 4. PWA manifest 与图标

- `web/public/manifest.webmanifest`：`name`、`short_name`、`description`、`lang=zh-CN`、`id=/`、
  `start_url=/`、`scope=/`、`display=standalone`、`background_color/theme_color=#14171c`、
  2 个图标（192×192 `purpose=any`、512×512 `purpose=any maskable`）。
- `web/public/icons/icon-192.png`、`icon-512.png`：Pillow 生成的青色托盘收件图标（真实 PNG，IHDR 尺寸与
  manifest 声明一致）；`web/index.html` 增 `theme-color`、`manifest`、`icon`、`apple-touch-icon` 链接。

## 5. Service Worker、缓存与草稿

- **`web/public/sw.js`**（缓存版本 `umm-shell-v1`；草稿缓存 `umm-drafts-v1`）：
  - `install`：预缓存 `/`、`/manifest.webmanifest`、两个图标（单个失败不阻断安装）→ `skipWaiting()`；
  - `activate`：删除旧缓存（保留 shell 与 drafts）→ `clients.claim()`；
  - `fetch`：只处理同源 GET；`/api/`、`/ws/`、`/webhooks/` **直接放行、绝不缓存**（消息/会话/凭据只走网络）；
    `/__drafts/*` 从 `umm-drafts-v1` 读缓存；导航请求 network-first，失败回退缓存的 `/`，再不行给离线提示页；
    其余静态资源 cache-first，未命中则取网络并按需入缓存；
  - `message`：`umm:draft.save` / `umm:draft.clear` 写入/删除草稿缓存（与页面侧直接写 Cache Storage 互为补充）。
- **`web/src/pwa/offline.js`**：`draftKey` / `draftPath`（`/__drafts/<id>`）、`readDraft`（localStorage，
  异常降级空串）、`saveDraft`（同步 localStorage + 异步 `mirrorDraft` 写 Cache Storage；空串即清除）、
  `clearStoredDraft`、`registerServiceWorker`（`/sw.js`，失败静默不阻断）。
- **`ConversationReply.vue`**：切换消息时 `text.value = readDraft(messageId)` 恢复草稿并复位临时 phase/error；
  `watch(text, …)` 自动 `saveDraft`。提交成功或点「清空草稿」后 `text` 变空串 → 自动清除草稿与镜像。
- **`styles.css`**：`.help-*` / `.error-*` / `.help-btn` 复用既有令牌；`≤620px` 收窄。

## 6. 边界（如实登记）

- **离线只保证「应用外壳 + 本地草稿」可读**：SW 不缓存 `/api/`；断网时 `auth/me` 等接口不可用，页面回退到
  登录壳层（不伪造消息/会话，也不缓存任何接口响应）。`localStorage` 与 Cache Storage 中的草稿仍可读。
- **首次引导为纯前端本机标记**（`localStorage["umm.onboarded.v1"]`），换浏览器/清缓存会再出现一次；
  不写服务端、不跨设备同步。
- **全局错误页仅兜底界面异常**：不改变服务端状态，不自动重试请求，不向任何地方上报错误内容；错误详情
  只显示在本机页面里（截断 500 字）。
- Service Worker 只在**生产构建**注册（`import.meta.env.PROD`）；Vite 开发态不注册，避免缓存干扰 HMR。
- 未新增前端依赖（`package.json` 依赖集合不变）；未改 `contracts/`、后端、平台适配器；
  未做推送通知/Background Sync/真正离线数据读写（不伪造离线可写）。
- 离线/安装能力受浏览器支持与 HTTPS 限制（localhost 例外）；实机验证在隔离演示库 + 无头 Chrome 完成，
  不等于真实手机/真实 PWA 安装商店验收。

## 7. 验证映射（`tests/test_prod19_help_pwa.py`，21 项 + 实机 22 项）

- `HelpOnboardingTests`：HelpOverlay 双模式/快捷键字面量、`help.js` 定义、App 接线与按键动作、
  `node --test web/src/ui/help.test.js`（9 项）通过。
- `GlobalErrorPageTests`：错误页渲染文案/事件、errors.js 三类来源与首因保留、main.js 安装与 SW 注册、
  App 顶层错误页与既有三栏保留。
- `PwaManifestAndServiceWorkerTests`：manifest 可安装字段、图标 PNG 尺寸、index.html 链接、SW 生命周期/离线回退、
  SW 不缓存 API/非 GET、offline.js 草稿与注册、ConversationReply 草稿恢复保存、样式类、`node --test offline.test.js`（5 项）、
  依赖冻结、新资源平台隔离/无密钥、构建产物含 PWA 资产（dist 存在时）。
- 实机（`.runtime/p19_browser.mjs`，临时）：隔离演示库 `.runtime/p19-demo.sqlite3` + 无头 Chrome/CDP 真实键鼠
  **22/22**（见 `docs/testing/prod19-help-pwa-report.md`）。

## 8. 级联

触碰 `web/src/App.vue`、`web/src/main.js`、`web/index.html`、`web/src/styles.css`、
`web/src/components/ConversationReply.vue` → SEED `{IM-05, ENH-01, CL-01}` → 失效闭包 **13** 项
（CL-01/02/03/04、DP-01/02/03、ENH-01、IM-05/06/07、QA-03、QA-04）。ENH-01 证据 3 键（app/styles/reply）
LF 重绑 + 报告「PROD-19 重验登记」（`regression_current` 31 路由 / 649 单测）；G4 先于 IM-07、ENH-01 最后，
G2/G3/G5/G6/G7 重闭。未触碰后端与 `contracts/`，无其他任务字节变化。
