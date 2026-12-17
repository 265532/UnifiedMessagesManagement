# ENH-01 前端重档重构设计：双主题 + 三栏值班台

- 任务：ENH-01（决赛前增强且主闭环无回归，Super-Agent，质量门 G5）
- 授权：Owner 2026-12-17 在对话中明确「授权了，冻结 ENH-01 规则，重档重构」，并选择「先补完样式稿视觉确认」后放行实施
- 前序讨论：Qoder 会话（2026-12-16）两轮选择——重档含壳层全量重构 / 双主题可切换 / 三栏值班台 / 一次做完再录屏 / 先看静态样式稿
- 观感确认件：`docs/design/ui/duty-console-preview.html`（零级联静态样式稿，**不是产品实现**）
- 验证器：`.harness/scripts/check_enh_ui.py`（受保护，8 项量化阈值）
- 关联：ADR-0005、IM-05 验证器 `check_web.py`、CL-01 `check_cl01.py`、PROD-03 `check_prod_desktop_notify.py`、PROD-05 `check_prod_archive_view.py`、PROD-06 `check_prod_ai_provider.py`

## 1. 目标与不做的事

把原先「侧边栏 + 六个互斥 `v-if` 视图」的壳层重构为「顶栏 + 导航 rail + 三栏值班台」，引入 token 化双主题与密度/动效偏好，使消息流、会话处理、上下文同时可见，减少值班时反复切页。

明确不做：不改任何后端端点与 `contracts/openapi.json`；不改 `web/package.json` 依赖；不删除、不改名 6 个界面组件文件；不改变 11 态状态机与诚实语义（`replying` 只表示受理在途，不等于送达）；不引入 element-plus/axios 的实际引用；不把偏好写入服务端或契约。

## 2. 结构设计

**壳层（`web/src/App.vue`）**：

- 顶栏 `.topbar`：品牌标题、连接状态（复用 `CONNECTION_LABELS`）、游标、主题切换、密度选择、动效开关、上下文抽屉开关（窄屏）、退出登录。
- 导航 rail `.rail`：保留原有视图 key（inbox / reply / todos / status / failures / stats），带计数；窄屏（≤1023px）转为抽屉。
- 三栏 `.workspace`：
  - `pane-stream`（消息流，常驻）：始终挂载 `MessageWorkbench`，选中消息不再把整个页面切走；
  - `pane-conversation`（会话处理与辅助视图）：`ConversationReply`、`TodoCenter`、`StatsPanel`、`FailureCenter`、`StatusTimeline` 按 `state.activeView` 切换，默认空态提示；
  - `pane-context`（上下文，常驻）：`StatusTimeline`、桌面通知设置（PROD-03 三类开关 + 权限按钮）、实时通道诊断；≤1239px 转为右侧抽屉。

**三栏与响应式**：≥1440px `320 / 1fr / 292`；1240–1439px `300 / 1fr / 292`（1280×720 录屏分辨率仍三栏）；≤1239px 上下文栏固定抽屉；≤1023px 单栏 + rail 抽屉。

**状态与事件接线保持原样**：`createInitialState/reduce`、`createClient`、`createStream`、`notifyFromEvent`、`updateBadge`、`requestNotificationPermission`、`DemoControls` 的 refresh 回调、`apply({type:"select"})` 触发 `activeView="reply"` 均未改语义；`selectView` 仅在窄屏额外收起 rail。

## 3. 双主题与显示偏好

**Token 层（`web/src/styles.css`）**：`:root` 定义 30+ 个 CSS 自定义属性（`--bg/--surface/--surface2/--surface3/--text/--text2/--text3/--line/--line2/--primary/--primary-soft/--cyan/--blue/--violet/--amber/--rose/--green/--radius/--sp3/--sp4/--sp5/--row-pad/--shadow/--top-h/--rail-w/--pane-a/--pane-c` 等），暗色为默认；`:root[data-theme="light"]` 整体覆盖前景/背景/语义色；`[data-density="compact|comfortable"]` 调整间距与行高；`[data-motion="off"]` 将动画与过渡时长归零。既有组件 class（`.card`/`.list`/`.tag`/`.banner`/`.row`/`.muted`/`.notify-settings`/`.ai-panel`/`.ai-summary`/`.archive-toggle`/`.archive-range`）全部改为消费 token，不再硬编码颜色。`StatsPanel.vue` 与 `DemoControls.vue` 的 scoped 样式从 `#409eff`/`#fff7e6` 改为 `var(--primary)`/`var(--amber)` token。

**偏好纯逻辑（`web/src/ui/prefs.js`）**：`DEFAULTS = { theme: "dark", density: "standard", motion: true }`；`normalizePrefs`/`fallback` 对未知主题、非法密度、非布尔动效、损坏 JSON 一律回落默认；`loadPrefs`/`savePrefs` 接受可注入 storage 并在 localStorage 不可用（隐私模式/配额满）时静默降级；`applyPrefs` 写 `documentElement.dataset.theme/density/motion`；`nextTheme` 双主题往返。存储键 `umm-ui-prefs`，只存本地，**不发请求、不进契约**。

**离线单测 `web/src/ui/prefs.test.js`**：14 个 `test()` 用例，覆盖 theme（默认/往返/非法回落）、density（三值合法/非法回落）、motion（布尔保留/非布尔回落）、fallback（损坏 JSON/无 storage/读写往返/抛错 storage）与无回归（`applyPrefs` 写 dataset、存储键固定），全部注入假 storage / 假 root，无网络调用。

## 4. 约束保持（由既有验证器复核）

- `check_web.py` 8/8：入口 8 文件标记（`App.vue` 含 `MessageWorkbench`/`LoginView`）、6 组件非空、8 条必需路由、5 个 WS 事件、4 个补拉标记、401/失败可见性/无乐观 `replied`、平台隔离 0 命中、2 套测试含 `unittest`/`assertRaises`。
- `check_prod_desktop_notify.py` 8/8：`App.vue` 仍引用 `notifyFromEvent` 与 `createStream`。
- `check_cl01.py` 8/8：组件标记 `inject/duplicate/reset`、`stats/suggestions`、`confirm` 保留。
- `check_prod_archive_view.py`、`check_prod_ai_provider.py` 8/8：`MessageWorkbench.vue`/`client.js`/`AiProviderPanel.vue` 未改动。
- `web/package.json` 依赖冻结为现有 7 个（vue/element-plus/axios/vite/@vitejs/plugin-vue/eslint/typescript），未新增。

## 5. 级联实算与重验顺序

实现采用**最小级联接缝**：未改 `web/src/components/MessageWorkbench.vue`、`web/src/api/client.js`、`web/src/api/stream.js`、`web/src/store/state.js`、`web/src/api/*`，改动面为 `App.vue`、`styles.css`、`StatsPanel.vue`、`DemoControls.vue` 与新增 `ui/prefs.*`。

- 哈希失配：IM-05（`App.vue`）、CL-01（`DemoControls.vue`、`StatsPanel.vue`）；CL-03 因文档 2.1 同步修订而失配。
- 依赖闭包（已通过任务）：IM-06、QA-03、DP-01、QA-04、DP-02、DP-03、CL-03。
- 实算需重验 **9 项**：IM-05 → IM-06 → QA-03 → CL-01 → DP-01 → QA-04（人工）→ DP-02（人工）→ DP-03 → CL-03；PROD-05/06 证据哈希未变，**无需重验**（与 Qoder 会话中「11 项」估算的差异来自实现接缝不同，已实算核实）。
- 门禁：G3 重闭（IM-05/IM-06）、G4 重闭（QA-03/QA-04）、G5 重闭（DP-01/DP-02/DP-03/ENH-01 等）、G6（CL-03 恢复；CL-02/CL-04 仍待人工）；G4/G5 门禁需 Owner 人工批准签字。**2026-12-17 已按 Owner 批准完成重验与 G4/G5 重闭。**
- 人工批准：QA-04、DP-02 为 `human_required=true`（历史批准人均为廖俊健），**重验须 Owner 本人给出批准人，AI 不代填**；2026-12-17 Owner 已确认批准人廖俊健并完成重验。

## 6. 验证通道与如实边界

- 验证命令：`check_enh_ui.py`、`check_web.py`、`check_cl01.py --min-steps 7 --min-test-count 8`、`unittest discover`（产品 273 / Harness 33）、`node --test` 四条（prefs 14 + provider 14 + archive 12 + notify 12）。
- 构建：`npm run build`（Vite 5，30 modules，成功）——仅作本机构建证据，`web/dist` 为产物不入库。
- **真实边界（不得夸大）**：本任务为**离线单测 + 静态结构校验 + Vite 构建 + headless（Chrome/DevTools Protocol）结构/像素验证**，审批时未做真机浏览器联调；**2026-12-17 10:35–10:48 补记：已完成本机 Chrome 有头窗口 + CDP 真机只读联调（登录/三栏/点选/状态时间线/归档空态/AI 面板只读/主题切换），并修复 2 处样式缺陷后重验**；该只读时段未执行写操作（10:49 服务器日志另见 message 7/8 confirm 200 与两次 PUT /api/v1/ai/active 200，来源未留名，不计作验收）；写路径未验证；`docs/design/ui/duty-console-preview.html` 是零级联静态样式稿，**不等于产品实现闭环**；未发起任何真实平台发送，未做真实发送。
- ENH-01 的 `cascade` 证据要求 11 项任务均 `passes=true`；在 QA-04/DP-02 人工重验完成前该条件不可满足，验证器会如实 FAIL，不得手工改 `passes` 或降低阈值。**2026-12-17 已完成重验，cascade 11/11、check_enh_ui 8/8。**

## 7. 第二轮设计稿完善（2026-12-17）

依据 `docs/design/ui/duty-console-preview.html` 与 `preview-console-*.png` 做高保真打磨，仍属 ENH-01 范围：

- 顶栏：品牌标记 + 双语标题、Ctrl K 命令面板入口、连接状态药丸、主题/未读/上下文/退出图标按钮、值班员 chip。
- 命令面板（新增 `web/src/components/CommandPalette.vue` + `UiIcon.vue`）：本地搜索消息、跳转视图、切换主题；↑↓/Enter/Esc 键盘操作，不新增依赖、不发请求。
- 统一工具栏：MessageWorkbench 通过 Teleport 把活跃/归档、搜索、状态、平台、排序、归档日期、重置放到三栏之上；时间最新/最早、状态优先级、平台排序；密度/动效/刷新保留在工具栏右端。
- 消息流卡片：平台药丸、发送人、时间、正文三行截断、状态、会话、message_id、摘要；选中态高亮；空态/加载态保留。
- 会话处理与回复：发送人头像/会话头、原消息气泡、5 步状态步骤条、回复模板、字数、幂等键、确认回执与重试；诚实语义不变。
- 上下文：时间线（点选时调用 GET 消息详情补 status_history）、AI 供应商面板移入上下文栏、回执与元数据卡、通知设置、实时通道。
- 待办中心筛选 tab + 卡片网格；状态回流 11 态状态机图 + 完整流转记录；异常与恢复 KPI + 连接 + 失败清单；数据反馈 KPI + 完成率环 + 平台分布 + 状态漏斗 + 建议；登录页 hero + 卡片；演示条上移到顶栏下方。
- 约束：不改后端代码/契约/依赖/状态机语义；不新增 API 路由；不改 `web/package.json`；未做真实发送。

验证（headless Chrome + CDP，1280×720，仅演示库 `.runtime/ui-demo-20261217.sqlite3`，未触碰真实库）：登录 → 注入 6 条演示消息 → 点选消息 → 四个整页视图 → 命令面板入口打开与输入过滤 → 退出登录；`Runtime.exceptionThrown` 0，1280 无横向溢出；`npm run build` 0（29 modules）、`npm run lint` 0、`node --test` 52/52。
