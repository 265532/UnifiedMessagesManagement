---
status: approved
approved_by: 廖俊健（Owner，2026-12-17 对话明确授权）
---

# ADR-0005：ENH-01 前端重档重构（双主题 + 三栏值班台）

| 项 | 内容 |
| --- | --- |
| 状态 | **已采纳（approved）**——Owner 2026-12-17 在对话中明确「授权了，冻结 ENH-01 规则，重档重构」 |
| 日期 | 2026-12-17 |
| 起草 | Super-Agent（依据 ENH-01 DoD、Qoder 会话六项选择、静态样式稿观感确认件） |
| 决策人 | 廖俊健（队长 / 唯一真人批准人） |
| 适用范围 | `web/src/App.vue`、`web/src/styles.css`、`web/src/ui/*`、`StatsPanel.vue`、`DemoControls.vue`；ENH-01 验证规则与证据 |
| 关联文档 | `docs/design/enh01-ui-refactor-design.md`、`docs/design/ui/duty-console-preview.html`、ADR-0004（增量路由先例）、IM-05 / CL-01 / PROD-03 验证器 |

## 背景

原有前端为「侧边栏 + 六个互斥 `v-if` 视图」，样式仅 60 行、无 token 层、无主题切换，消息流/会话/上下文需要反复切页。Owner 在 Qoder 会话（2026-12-16）两轮选择后确定六项口径：重档含壳层全量重构、双主题可切换、三栏值班台、一次做完再录屏、先看静态样式稿，并接受相应级联与 12-19 前零缓冲排期。2026-12-17 上午先用 Chrome headless 注入式验证与 CDP 真视口补完静态样式稿的剩余检查（四组视口 42/42、亮色对比度采样无低于阈值项、console 异常 0、修复附件名换行堆叠一处），并打开可见预览供 Owner 做视觉确认；随后 Owner 明确授权冻结 ENH-01 规则并实施重档重构。

## 决策（Owner 已批准）

1. **冻结 ENH-01 验证规则并单独提交**：新增受保护验证器 `.harness/scripts/check_enh_ui.py`（8 项量化阈值，16 files / 10 commands），先于实现单独成笔（`79b74fa`）；随后单独修正其自指缺陷（`a5441d7`，去掉「证据登记验证器自身退出码 0」的不可满足要求，不降低任何阈值）。
2. **实施重档重构**：`web/src/App.vue` 改为「顶栏 + 导航 rail + 三栏值班台」；`web/src/styles.css` 建立 token 层与 `data-theme`/`data-density`/`data-motion` 覆盖；新增纯逻辑 `web/src/ui/prefs.js` 与 14 项离线单测 `web/src/ui/prefs.test.js`；`StatsPanel.vue`/`DemoControls.vue` 的 scoped 硬编码色改为 token。
3. **最小级联接缝**：不改 `MessageWorkbench.vue`、`api/client.js`、`api/stream.js`、`store/state.js` 与 `web/package.json`；保留 6 个界面组件文件与全部既有验证器字符串/行为；不新增依赖；不新增契约外路由；不改 11 态状态机与「不乐观假报 replied」语义。
4. **级联按实算处理**：仅 IM-05 与 CL-01 证据哈希失配；CL-03 因文档 2.1 同步修订失配；依赖闭包需重验 9 项（IM-05→IM-06→QA-03→CL-01→DP-01→QA-04→DP-02→DP-03→CL-03），PROD-05/06 无需重验；QA-04 与 DP-02 为人工签署任务，须 Owner 本人提供批准人，AI 不代填。
5. **如实边界**：本重构为离线单测 + Vite 生产构建 + headless 结构/像素验证，**审批时未经真机浏览器联调**；静态样式稿 `duty-console-preview.html` 不是产品实现；不发起真实平台发送。

## 后果

- 正面：消息流/会话/上下文三栏常驻，双主题与密度/动效可本地切换；token 层替代硬编码色；新增 14 项前端离线单测与可重跑验证器。
- 成本：IM-05、CL-01、CL-03 证据需重验，依赖闭包内 QA-04/DP-02 需 Owner 重新签署批准人，G4/G5 门禁需 Owner 批准重闭；12-19 前零缓冲排期由 Owner 接受。
- 风险（审批时）：未真机浏览器联调，真实浏览器中的主题切换、三栏在窄屏的抽屉行为、通知权限提示仍需人工复核；若后续要改 `MessageWorkbench.vue`/`client.js`，将触发 PROD-05/06 额外重验。

## 补记（2026-12-17，不改变已批准决策）

- 当日 10:35–10:48 完成真机 Chrome 有头窗口 + CDP 只读联调（登录、三栏、消息点选、状态时间线、归档空态、AI 面板只读、主题切换），修复 2 处样式体验缺陷后 ENH-01 重验 8/8 通过、G4/G5 重闭；该只读时段未执行写操作（10:49 服务器日志另见 message 7/8 confirm 200 与两次 PUT /api/v1/ai/active 200，来源未留名，不计作验收）；写路径仍需人工复核。
