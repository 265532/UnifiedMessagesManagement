# PROD-11 统一设置中心验证报告

- 任务：PROD-11（统一设置中心，Dev-FE，质量门 G8，human_required=false，依赖 PROD-09）
- 环境：JJBOOK 本机 Windows，Python 3.12.10、Node v24、无头 Chrome/CDP；隔离演示库 `.runtime/p11-demo.sqlite3`（MockTransport，不连真实平台）
- 验证规则：`.harness/feature_list.json` PROD-11（`web/src/components/SettingsCenter.vue` 含「设置中心」+ `python -m unittest tests.test_prod11_settings -v`）

## 1. 交付物

| 交付物 | 路径 |
|---|---|
| 设置中心组件（五 Tab） | web/src/components/SettingsCenter.vue |
| 纯逻辑模块 | web/src/settings/center.js |
| 前端离线单测（18 项） | web/src/settings/center.test.js |
| Python 结构/逻辑单测（11 项） | tests/test_prod11_settings.py |
| 账号路由接线（复用既有契约） | web/src/api/client.js |
| 壳层导航与会话身份 | web/src/App.vue |
| 样式（复用既有令牌） | web/src/styles.css |
| 本报告 | docs/testing/prod11-settings-report.md |

## 2. DoD 对照

| DoD | 实现 | 判定 |
|---|---|---|
| 设置中心分 Tab：平台接入状态（仅已配置/未配置）、AI 供应商、通知偏好、会话与数据保留、账号 | `SETTINGS_TABS` 五项固定顺序；平台状态取自 `health.checks.adapters`，只有「已配置/未配置」两种取值 | PASS |
| 敏感值永不回显 | 平台行只输出 id/label/configured/state；AI 只取 `key_present` 布尔；账号走 `ACCOUNT_FIELDS` 白名单（不含口令明文与摘要）；口令输入框 `type="password"` 且提交后清空，任何位置不插值渲染 | PASS |
| agent 角色只读 | `isReadOnly(role)` 仅 admin 可写；值班员不请求仅 admin 的账号列表、不渲染账号管理与切换模型控件，AI Tab 降级为只读表格；与后端 `require_admin` 一致 | PASS |
| 新增离线结构/逻辑单测 tests/test_prod11_settings.py ≥8 项 | 实测 11 项，全部通过 | PASS |
| npm run build 通过 | 退出 0（33 modules） | PASS |

## 3. 命令与退出码（全部实跑）

| 命令 | 退出码 | 结果 |
|---|---|---|
| python -m unittest tests.test_prod11_settings -v（Python 3.12.10） | 0 | 11 用例 OK |
| node --test web/src/settings/center.test.js | 0 | 18/18 通过 |
| python -m unittest discover -s tests -p "test_*.py" | 0 | 454 用例 OK（10 跳过=MySQL 环境门） |
| python -m unittest discover -s .harness/scripts -p "test_*.py" | 0 | 43 用例 OK |
| python .harness/scripts/check_web.py | 0 | 8/8 通过 |
| npm run build（cwd=web） | 0 | 构建成功 |
| npm run lint（cwd=web） | 0 | 无告警 |
| 隔离演示库 + headless Chrome/CDP 实机验证（.runtime/p11_ui_verify.mjs，临时脚本） | 0 | 12/12 通过，8 张截图 |

## 4. 实机验证 12 项（真实鼠标/键盘事件）

1. 设置中心导航可达，五个 Tab 齐全（平台接入 / AI 供应商 / 通知偏好 / 会话与数据 / 账号）。
2. 平台接入状态两行均「已配置」（演示装配 dingtalk+feishu），取值只有已配置/未配置。
3. 管理员 AI Tab 渲染供应商面板且可切换模型。
4. 通知偏好三档可勾选并写入本机 `umm.notify.prefs`。
5. 会话与数据 Tab 显示会话到期、存储后端、待发送队列与「尚未开放在线修改」只读声明。
6. 账号列表渲染 admin，页面文本不含口令明文或 64 位摘要。
7. 新建值班员账号 `p11duty` 成功并出现在列表，口令不回显。
8. 编辑该账号显示名为「夜班值班员」生效。
9. 值班员登录后设置中心显示只读提示。
10. 值班员账号 Tab 无账号管理、无创建入口、无口令输入框。
11. 值班员 AI Tab 只读（无「切换模型」、不挂载可写面板）。
12. 全程 0 意外控制台报错（仅首访匿名 `/auth/me` 401 与既有 favicon 404 两项既定语义）。

## 5. 口径声明

- **实测**：命令退出码、用例数、构建产物、实机 12 项与截图均为实跑结果。
- **边界**：实机验证在**隔离演示库 + MockTransport** 下完成，**未向任何真实企业或真实用户发送消息**，未读取真实凭据；账号写操作只作用于该演示库。
- **未做**：未做真实平台联调；数据保留 Tab 只读展示后端健康事实，**保留策略与清理周期的在线配置尚未开放**（归 PROD-16），页面已如实声明。
- **遗留**：`docs/design/reply-templates-design.md` 把模板**管理界面**划归设置中心，但本任务冻结 DoD 只列五个 Tab，故本轮未实现模板管理 Tab；模板 CRUD API 与回复框下拉已由 PROD-12 交付，管理界面缺口在此如实登记，需 Owner 决定是否扩范围或另开任务。
- 级联：改动 App.vue / client.js / styles.css 触发 IM-05、ENH-01、PROD-06、PROD-08、PROD-12 及其依赖闭包重验，详见 `.harness/progress.md` 顶部交接。