# PROD-19 帮助引导、快捷键与 PWA 验证报告

- 任务：PROD-19（Phase 8 / G8，Dev-FE，human_required=false，依赖 PROD-08）
- 实施日期：2026-12-20
- 绑定验证：`web/src/components/HelpOverlay.vue`（含 `快捷键`）、`web/public/manifest.webmanifest`（含 `start_url`）；
  命令 `python -m unittest tests.test_prod19_help_pwa -v`
- 设计说明：`docs/design/help-onboarding-pwa-design.md`

## 1. 交付物

| 交付物 | 说明 |
|---|---|
| `web/src/ui/help.js` | 4 步首次引导 `ONBOARDING_STEPS` + 5 条快捷键 `SHORTCUTS` + `resolveShortcut` / `isTypingTarget` / `shouldShowOnboarding` / `markOnboardingSeen` |
| `web/src/components/HelpOverlay.vue` | 首次引导与快捷键帮助弹层（`mode` 双模式，Teleport + dialog + 步骤圆点/上一步/下一步/跳过/开始值班；快捷键列表） |
| `web/src/ui/errors.js` | 全局错误状态 `errorState` + `reportFatal`（首因保留）+ `installGlobalErrorHandling`（Vue errorHandler / window.error / unhandledrejection） |
| `web/src/components/GlobalErrorPage.vue` | 全屏全局错误页（错误名/来源/时间/详情、重新加载页面、返回值班台、不自动重试/不上传） |
| `web/src/pwa/offline.js` | 草稿 localStorage 持久化 + Cache Storage 镜像（`/__drafts/<id>`）+ Service Worker 注册（`/sw.js`） |
| `web/public/sw.js` | Service Worker：预缓存静态资源、导航 network-first 回退缓存 `/`、静态资源 cache-first、草稿缓存读写；**`/api/`、`/ws/`、`/webhooks/` 不拦截不缓存** |
| `web/public/manifest.webmanifest` + `web/public/icons/icon-{192,512}.png` | standalone manifest，图标真实 PNG（尺寸与声明一致） |
| `web/index.html` | manifest / theme-color / icon / apple-touch-icon 链接 |
| `web/src/main.js` | `installGlobalErrorHandling(app)`；仅 `import.meta.env.PROD` 注册 SW |
| `web/src/App.vue` | 接入 HelpOverlay/首次引导、GlobalErrorPage、快捷键解析（Ctrl/⌘+K、?、Alt+1..7、Alt+R、Esc）、顶栏「?」帮助按钮 |
| `web/src/components/ConversationReply.vue` | 切换消息恢复未发送草稿；`watch(text)` 自动保存/清除（提交成功或清空草稿后） |
| `web/src/styles.css` | `.help-*` / `.error-*` / `.help-btn` 复用既有令牌，≤620px 收窄 |
| `tests/test_prod19_help_pwa.py` | 21 项离线结构/逻辑用例（含 2 个 node --test 子进程用例） |
| `web/src/ui/help.test.js`、`web/src/pwa/offline.test.js` | 9 + 5 项前端纯逻辑 node 单测 |

## 2. DoD 对照

| DoD | 结论 | 依据 |
|---|---|---|
| 首次引导与快捷键帮助弹层、全局错误页 | PASS | 首登自动弹 4 步引导（`umm.onboarded.v1` 持久、刷新不再弹）；`?`/顶栏按钮开快捷键弹层、Esc 关闭；Alt+1..7 切视图；window.error → 全局错误页 → 「返回值班台」恢复（实机 22/22） |
| manifest.webmanifest + service worker 缓存静态资源与未发送草稿，断网可读缓存 | PASS | manifest `/manifest.webmanifest` 200 可解析（start_url `/`、standalone、2 icons）；SW ready/activate/controller；断网刷新加载缓存外壳（`umm-shell-v1` 命中 `/`）；草稿 localStorage + Cache Storage `/__drafts/1` 断网可读；`/api/` 永不缓存 |
| 新增离线结构单测 `tests/test_prod19_help_pwa.py` ≥8 项，npm run build 通过 | PASS | 21 项（阈值 ≥8）；`npm run build` 退出 0（dist 含 manifest/sw/icons）；`npm run lint` 0；全量 649 项 OK |

## 3. 用例分布（Python 21 项 + node 14 项）

| 用例组 | 项数 | 覆盖 |
|---|---|---|
| `HelpOnboardingTests` | 5 | HelpOverlay 双模式/aria/事件、help.js 定义与快捷键清单、App 接线与按键动作、node help.test.js（9 项）通过 |
| `GlobalErrorPageTests` | 4 | 错误页文案/role/事件、errors.js 三类来源/首因、main.js 安装+SW 注册（仅 PROD）、App 顶层错误页且三栏保留 |
| `PwaManifestAndServiceWorkerTests` | 12 | manifest 字段、图标 PNG 尺寸、index.html 链接、SW 生命周期/离线回退/预缓存、SW 不缓存 API 与非 GET、offline.js 草稿与注册、ConversationReply 草稿恢复保存、样式类、node offline.test.js（5 项）、依赖冻结、平台隔离/无密钥、构建产物含 PWA 资产 |
| 前端 node 单测（help/offline） | 14 | 快捷键解析（Ctrl/⌘K、?、Esc、Alt 1–7/R、未登录边界、输入框聚焦）、引导标记、草稿读写/清除/降级、Cache Storage 镜像、SW 注册 |

## 4. 实跑结果（2026-12-20）

| 命令 | 退出码 | 结果 |
|---|---|---|
| python -m unittest tests.test_prod19_help_pwa -v | 0 | 21 项通过 |
| python -m unittest discover -s tests -p "test_*.py" | 0 | 649 用例 OK（12 跳过=MySQL 环境门） |
| python -m unittest discover -s .harness/scripts -p "test_*.py" | 0 | 43 用例 OK |
| node --test（前端 12 个纯逻辑文件） | 0 | 146/146 通过 |
| npm run build / npm run lint（cwd=web） | 0 | 构建成功（dist 含 manifest.webmanifest、sw.js、icons）；lint 无告警 |
| python .harness/scripts/check_web.py | 0 | 8/8 |
| python .harness/scripts/check_cl01.py --min-steps 7 --min-test-count 8 | 0 | 8/8 |
| python .harness/scripts/check_prod_desktop_notify.py | 0 | 8/8 |
| python .harness/scripts/check_prod_ai_provider.py | 0 | 8/8 |
| python .harness/scripts/check_prod_archive_view.py | 0 | 8/8 |
| python .harness/scripts/check_enh_ui.py | 0 | 8/8（重绑后） |
| python .harness/scripts/harness.py validate / ci | 0 | 通过 |
| 隔离演示库 + 无头 Chrome/CDP 实机（`.runtime/p19_browser.mjs`，临时） | 0 | 22/22 通过，9 张截图 |

## 5. 实机验证 22 项（真实键鼠，隔离演示库 + MockTransport）

播种 3 条演示消息（`.runtime/p19-demo.sqlite3`，端口 8024）。检查全部 PASS：

1. 真实键盘输入账号口令登录进入控制台；
2. 首次登录自动弹出「首次引导」（标题「一个入口，接住所有平台的消息」）；
3. 引导可翻到第 2 步（三栏各司其职）；
4. 第 4 步提示快捷键（键盘更快）；
5. 「开始值班」关闭引导并写 `localStorage["umm.onboarded.v1"]="1"`；
6. 刷新后不再重复首次引导；
7. 真实键盘按 `?` 打开快捷键帮助弹层（5 条快捷键、含「快捷键」）；
8. Esc 关闭快捷键帮助；
9. 顶栏「?」帮助按钮打开快捷键弹层；
10. Alt+2 切换到待办中心；11. Alt+1 回到消息值班台；
12. 选中消息并键入回复 → 草稿写入 `umm.draft.1`；
13. 草稿镜像进 Cache Storage（`umm-drafts-v1` 含 `/__drafts/1`）；
14. 刷新后重选同一消息，未发送草稿自动恢复；
15. Service Worker 已注册/激活/接管页面；
16. 浏览器可读取 manifest（start_url=/、standalone、2 icons）；
17. 断网刷新仍加载缓存的应用外壳（`umm-shell-v1` 命中 `/`，非浏览器错误页）；
18. 断网下未发送草稿仍可读（localStorage + SW `/__drafts/1` 返回 200 与草稿正文）；
19. 恢复在线并刷新后回到控制台（登录态仍有效）；
20. `window.error` 触发全局错误页（显示「全局错误页」与错误详情）；
21. 全局错误页「返回值班台」恢复控制台；
22. 全程无意外控制台报错（过滤首访匿名 `/auth/me` 401 与断网网络错误后 0 条）。

## 6. 级联与哈希重绑

- 失效闭包 **13** 项（SEED `{IM-05, ENH-01, CL-01}` → CL-01/02/03/04、DP-01/02/03、ENH-01、IM-05/06/07、QA-03、QA-04）。
- 两轮重验：round1 诚实失败归档并解锁 `validate` → round2 自底向上全部通过；`@G4` 先于 IM-07、ENH-01 排最后；
  G2/G3/G5/G6/G7 重闭（G4–G7 人工批准人 廖俊健）。
- ENH-01：`app`/`styles`/`reply` 三键 LF 重绑 + 报告「PROD-19 重验登记」（`regression_current` 31 路由 / 649 单测），证据 SHA `63b8b9cb…`。
- 未触碰后端、`contracts/openapi.json` 与其它任务绑定文件；路由数仍为 31、schema 55、无新增依赖。

## 7. 口径声明与已知限制

- 全部离线结构/逻辑断言 + 无头 Chrome/CDP 实机（隔离演示库 + MockTransport）；**未做真机手机安装、真实 PWA 商店验收，
  未连接真实平台、未向真实企业/用户发送消息**。
- 断网只保证「应用外壳 + 本地草稿」可读：`/api/` 永不缓存，断网时 `auth/me` 失败会回退登录壳层（不伪造消息/会话数据）；
  草稿只存本机浏览器，不跨设备同步。
- 首次引导为 `localStorage` 本机标记（换浏览器/清缓存会再出现一次）；全局错误页只兜底界面异常，不自动重试、不上报错误内容。
- Service Worker 仅生产构建注册；PWA 安装/离线能力受浏览器支持与 HTTPS（localhost 例外）限制。
- 未做推送通知/Background Sync/离线写入；未改后端与契约。
