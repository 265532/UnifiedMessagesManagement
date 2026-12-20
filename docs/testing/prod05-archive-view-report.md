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
## PROD-08 重验登记（2026-12-19）

PROD-08 服务端搜索与分页（ADR-0007）改动了本任务绑定的 `web/src/components/MessageWorkbench.vue`：关键词或归档日期一旦生效即改走服务端 `searchMessages`，本地 `filterMessages` 仍负责状态/平台/视图/排序叠加；搜索态下不再对服务端结果重复套本地关键词与日期（否则会漏掉「命中发送人/会话名」的结果）。`ARCHIVE_STATUSES` 仍精确为 confirmed/dead，活跃与归档互斥、`occurred_at` 闭区间语义与默认 `view="active"` 均未改动，`web/src/archive/filter.js` 与 `filter.test.js` 字节未变。

本轮实测：`node --test web/src/archive/filter.test.js` **12/12**；产品单测 **350** 项 OK（7 跳过全部为 MySQL 环境门，已另用真实 MySQL 8.0 跑过 0 跳过全过）；Harness 单测 **43** 项 OK；五文件 `node --test` **56/56**；`npm run build` 退出 0。实机（隔离演示库 120 条 + 无头 Chrome/CDP 真实事件）确认归档视图叠加日期闭区间后只命中当日：2026-11-06 单日服务端命中 4 条，归档视图渲染 2 条且全部为 2026-11-06。

证据 JSON SHA-256（LF 规范化）：`eb3bb72ac9ea21db3571427820a55955ab4ed5455409da0ef1fab7d25e1feef6`

| 命令 | 退出码 | 结果 |
|---|---|---|
| python .harness/scripts/harness.py validate | 0 | Harness 结构校验通过（级联重验完成后补录） |
| python .harness/scripts/harness.py scan-secrets | 0 | 密钥扫描通过 |
| node --test web/src/archive/filter.test.js | 0 | 12/12 通过 |
| python -m unittest discover -s tests -p "test_*.py"（Python 3.12.10） | 0 | 350 用例 OK（7 跳过=MySQL 环境门） |
| python -m unittest discover -s .harness/scripts -p "test_*.py" | 0 | 43 用例 OK |
| npm run build --prefix web | 0 | 构建成功 |
| node --test（5 文件） | 0 | 56/56 通过 |
| npm run build（cwd=web） | 0 | 构建成功 |

口径声明不变：离线单测 != 真机浏览器实测；本轮未做真实发送，未引用真实凭据文件。

## PROD-14 重验登记（2026-12-19）

PROD-14 批量操作与多选（ADR-0007 已批准的 `POST /api/v1/messages/batch`）改动了本任务绑定的 `web/src/components/MessageWorkbench.vue`：每行新增多选框、吸顶批量坞 `.batch-dock`（批量已处理 / 重试 / 忽略，逐条结果回显）、新增「已忽略」快捷筛选与「取消忽略」逆动作。忽略是**服务端标记**，不写消息 `status` / `version`，因此归档/活跃互斥判定仍只看 `status`，`ARCHIVE_STATUSES` 与 `filterMessages` 语义未变。

`web/src/archive/filter.js`、`web/src/archive/filter.test.js`、`docs/design/archive-view-design.md` 字节未变；组件字节变化后按 LF 规范化重绑哈希，功能断言与阈值均未改动。已忽略消息在活跃视图被隐藏是 `partitionIgnored` 叠加层，不改 `filterMessages` 本身；归档视图同样叠加该层，口径一致。

证据 JSON SHA-256（LF 规范化）：`5b178477cc6a281691cd8537cecc08fc815d3ef41605d82708fe1e2f36e7974b`

| 命令 | 退出码 | 结果 |
|---|---|---|
| python .harness/scripts/harness.py validate | 0 | Harness 结构校验通过 |
| python .harness/scripts/harness.py scan-secrets | 0 | 密钥扫描通过 |
| node --test web/src/archive/filter.test.js | 0 | 12/12 通过 |
| python -m unittest discover -s tests -p "test_*.py"（Python 3.12.10） | 0 | 489 用例 OK（10 跳过=MySQL 环境门） |
| python -m unittest discover -s .harness/scripts -p "test_*.py" | 0 | 43 用例 OK |
| npm run build --prefix web | 0 | 构建成功 |
| node --test（前端 9 个纯逻辑测试文件） | 0 | 110/110 通过 |
| npm run build（cwd=web） | 0 | 构建成功 |

口径声明不变：离线单测 != 真机浏览器实测；本轮未做真实发送，未引用真实凭据文件。批量功能自身的隔离演示环境实机 16/16 见 `docs/testing/prod14-batch-report.md`。
## PROD-21 重验登记（2026-12-20）

PROD-21 交班简报（ADR-0009）给本任务绑定的 `web/src/components/MessageWorkbench.vue` 增加了**回链 focus 过滤**：
新增 `focusIds` / `focusLabel` props、`focusSet`/`focusExtra`（按 message_id 补拉当前列表缺失的消息）、
「来自交班简报的回链」横幅与「清除回链筛选」按钮；`resetFilters` 也会清除回链筛选。`filterMessages` / `ARCHIVE_STATUSES`
归档-活跃互斥、`occurred_at` 闭区间与筛选语义、`web/src/archive/filter.js` 与 12 项离线单测均未改动。
组件字节变化后按 LF 规范化重算 SHA-256 重绑定本证据（`design`/`module`/`test` 哈希未变）。

本轮实测：`check_prod_archive_view.py` 8/8；产品单测 725 项 OK；`node --test` 前端 12 文件 146/146；`npm run build` / `npm run lint` 0；
隔离演示库 + 无头 Chrome/CDP 实机 22/22（含点击「新增」数字回链消息列表 3 条 → 清除回链筛选）。

证据 JSON SHA-256（LF 规范化）：`549c2c3636ad244c301353a079caf528a97953ec0288348511eea9c2deb359ea`
