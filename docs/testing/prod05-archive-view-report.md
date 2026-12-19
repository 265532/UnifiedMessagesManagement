# PROD-05 历史归档视图验证报告

- 命令：node --test web/src/archive/filter.test.js；另有 validate / scan-secrets / 产品单测 / Harness 单测 / npm run build，逐条退出码见证据 JSON `commands`。
- 退出码：6 条命令全部 0；`check_prod_archive_view` 结果见文末。
- 用例数：12 个 `node --test` 用例全部通过（阈值 >= 8）；产品单测 273 项、Harness 单测 33 项同轮绿。
- 环境：本机 Windows / Python 3.12.10 / Node v25.8.2；纯逻辑模块离线运行，未启动服务、未连平台。
- 证据路径：`.harness/evidence/PROD-05/archive-view.json`（本文件登记其 SHA-256）；设计文档 `docs/design/archive-view-design.md`、模块 `web/src/archive/filter.js`、组件 `web/src/components/MessageWorkbench.vue`、单测 `web/src/archive/filter.test.js` 的 SHA-256 均登记于证据 JSON。
- 阈值：`.harness/scripts/check_prod_archive_view.py` 8 项量化阈值（交付物 / 归档状态口径 / 复用现有搜索 / 时间范围筛选 / 主工作台默认活跃 / 离线单测 / 证据绑定 / 报告与红线）。

## 口径声明

本次验收是**离线单测 + 代码路径核实**，不是真机浏览器实测，也不等于向平台做过真实发送；**未做真实发送**，未读取任何平台凭据。归档判定只看当前 `status`，时间筛选取 `occurred_at` 日期前缀闭区间且不做时区换算，归档列表复用当前已加载的 `messages`、不新增后端接口。真机浏览器里的日期控件、空态文案与切换体验仍需在演示环境人工复核，不得以本报告的 8/8 通过替代该项。

PROD-05 首轮实现只改 `web/src/components/MessageWorkbench.vue`、`web/src/archive/`、`web/src/styles.css` 与文档/证据，未触碰 IM-05 的文件证据清单。**2026-12-16 晚 PROD-06 按 ADR-0004 在同一组件挂载 AI 面板**，组件字节变化使本任务证据哈希漂移，已按治理归档失败记录并重新验证：归档判定、三类筛选与时间闭区间逻辑**零改动**，重算的四个场景命中数（活跃 3 / 归档 2 / 归档+平台 1 / 归档+关键词 1）与首轮完全一致，证据 JSON 已重新绑定当前字节。本次重验仍是离线单测，不是真机浏览器实测。

证据 JSON SHA-256：5c8563e342cfe0b8de46acf0302fc93c38a69b58b41242a51ddde506d6b3774a

验证器实跑：`python .harness/scripts/check_prod_archive_view.py` 退出码 0，8/8 项通过。

2026-12-17 设计稿打磨复验：MessageWorkbench 外观与工具栏位置调整（工具栏 Teleport 至三栏之上），归档/活跃互斥、filterMessages 语义与 12 项离线单测未变；组件与证据 SHA-256 已重绑，检查器 8/8。


## UI 降噪 P0 重验登记（2026-12-19）

依据已批准设计文档 docs/design/ui/ui-optimization-plan.md 实施 P0（令牌重映射 + 文案净化 + 时间格式化），交付物字节变化，按 LF 规范化重算 SHA-256 并重绑定本证据。功能断言与阈值未改动。

| 命令 | 退出码 | 结果 |
|---|---|---|
| node --test（time/prefs/filter/desktop/provider 5 文件） | 0 | 56/56 通过 |
| npm run build | 0 | 构建成功 |
| python -m unittest discover -s tests -p "test_*.py" | 0 | 304 用例，0 失败（test_web_state 空态断言随批准文案更新为「暂无待处理消息」） |


## UI 降噪 P1 重验登记（2026-12-19）

按已批准设计文档第四节 P1 清单实施：消息卡两行化 + 悬停摘要 + 快捷筛选 chip、中栏状态机唯一主按钮、右栏三 Tab（v-show 保持 teleport 目标）、通知/显示设置 popover、演示条 28px 压缩、KPI 副注进 tooltip。交付物字节变化，按 LF 规范化重算 SHA-256 并重绑定本证据；功能断言与阈值未改动。

| 命令 | 退出码 | 结果 |
|---|---|---|
| node --test（time/prefs/filter/desktop/provider 5 文件） | 0 | 56/56 通过 |
| npm run build | 0 | 构建成功 |
| python -m unittest discover -s tests -p "test_*.py"（Python 3.12.10） | 0 | 304 用例 0 失败（2 跳过为 MySQL 环境门） |
| 隔离演示环境实机截图（demo_serve + headless Chromium） | 0 | 暗/亮双主题、弹出层、Tab 默认时间线，0 控制台报错 |
