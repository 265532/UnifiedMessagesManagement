# ENH-01 前端重档重构核查报告

- 任务：ENH-01（决赛前增强且主闭环无回归，Super-Agent，质量门 G5，human_required=false）
- 授权：Owner 2026-12-17 对话明确「授权了，冻结 ENH-01 规则，重档重构」；规则冻结笔 `79b74fa`、自指修正笔 `a5441d7`
- 环境：JJBOOK 本机 Windows，Python 3.12.10（与 `python:3.12-slim` 部署目标对齐）、Node v22、Chrome headless（样式稿验证）；仓库 harness/bootstrap
- 证据路径：`.harness/evidence/ENH-01/enh-ui.json`

## 1. 交付物

| 交付物 | 路径 |
|---|---|
| 设计文档 | docs/design/enh01-ui-refactor-design.md |
| ADR-0005 | docs/design/adr/0005-ui-refactor.md |
| 验证器（受保护） | .harness/scripts/check_enh_ui.py |
| 样式 token 层 | web/src/styles.css |
| 偏好纯逻辑 / 单测 | web/src/ui/prefs.js、web/src/ui/prefs.test.js |
| 壳层三栏 | web/src/App.vue |
| 证据 JSON | .harness/evidence/ENH-01/enh-ui.json |
| 本报告 | docs/testing/enh01-ui-refactor-report.md |

证据 JSON 自身 SHA-256：`2a2c11c343d006101f647dc5601adfa666801f77807cb1bb1a1fc5770e69a7a8`

## 2. 命令与退出码（全部实跑）

| 命令 | 退出码 |
|---|---|
| `python .harness/scripts/check_web.py` | 0 |
| `python .harness/scripts/check_cl01.py --min-steps 7 --min-test-count 8` | 0 |
| `python -m unittest discover -s tests -p "test_*.py"` | 0 |
| `python -m unittest discover -s .harness/scripts -p "test_*.py"` | 0 |
| `node --test web/src/ui/prefs.test.js` | 0 |
| `node --test web/src/ai/provider.test.js` | 0 |
| `node --test web/src/archive/filter.test.js` | 0 |
| `node --test web/src/notify/desktop.test.js` | 0 |

用例数：产品单测 **273** 项、Harness 单测 **33** 项、前端 `node --test` 四条（显示偏好 14 / AI 14 / 归档 12 / 通知 12）全过；Vite 生产构建 `npm run build` 退出 0（30 modules）。

## 3. 八项阈值与实测

| # | 阈值 | 实测 | 判定 |
|---|---|---|---|
| 1 | 交付物：设计文档 ≥2000 字符含 ENH-01；ADR-0005 已批准；证据 JSON 含 task/sha256/scenarios/cascade | 设计文档见文件；ADR `status: approved`；证据齐备 | PASS |
| 2 | 双主题与偏好：≥12 token + 亮色覆盖；prefs 含五标记；App 写 dataset.theme；单测覆盖主题/密度/动效/降级 | 实测 token 30+；styles.css 含 `data-theme`；prefs 14 用例 | PASS |
| 3 | 三栏值班台：三个 pane 标记；MessageWorkbench 保留 filterMessages/archive/AiProviderPanel；6 组件非空；8 入口标记 | App.vue 含 `pane-stream`/`pane-conversation`/`pane-context`；check_web 8/8 | PASS |
| 4 | 契约与路由不回归：client.js 路由均在契约内；8 必需路由在；平台隔离 0；未新增依赖 | openapi 17 条路径；依赖 7 个冻结未增 | PASS |
| 5 | 状态机诚实语义：无乐观 replied；11 态与 replying/send_failed/unauthorized；5 WS 事件 + 4 补拉标记；AiProviderPanel 标记 | 未改 ConversationReply/state.js/stream.js；check_web 8/8 | PASS |
| 6 | 离线单测与回归命令：4 python + 4 node 退出码 0；prefs ≥8 用例；四类主题覆盖且无网络 | 8 条全部退出 0；prefs.test.js 14 个 test() | PASS |
| 7 | 主闭环回归与级联：cascade 11 项均 passes=true；17 路由/273 单测/主闭环退出码 0；如实口径声明 | 路由 17、单测 273、主闭环退出 0；cascade 11/11 已通过；ENH-01 重验通过，G4/G5 重闭 | PASS |
| 8 | 证据绑定与红线：12 份 SHA-256 一致 + 报告登记证据哈希；六字段；凭据 0 与前端无 api_key；不引用真实凭据文件、如实无真实发送 | 报告登记证据哈希；硬编码凭据 0；未引用凭据文件 | PASS |

## 4. 口径声明（实测与代理）

- **实测**：命令退出码、单测数量、路由数、文件 SHA-256 均为实跑/实算结果；前端构建 `npm run build` 实跑退出 0。
- **代理**：三栏/双主题/偏好由 `check_enh_ui.py` 静态标记 + `node --test` 离线单测判定；样式稿曾用 Chrome headless + CDP 做结构/像素验证（四组视口 42/42，亮色对比度采样无低于阈值项），但**离线单测 + headless 结构验证 != 真机浏览器联调**；静态样式稿 `duty-console-preview.html` **!= 产品实现闭环**。
- **未做**：未向任何真实企业或真实用户发起真实发送；未做真实平台联调；本重构不新增契约路由、不改后端。
- **级联如实记录**：实算失效 9 项（IM-05、CL-01 哈希失配 + 依赖闭包 IM-06、QA-03、DP-01、QA-04、DP-02、DP-03、CL-03）；PROD-05/06 因未改 `MessageWorkbench.vue`/`api/client.js` 哈希未变，无需重验。QA-04、DP-02 为 `human_required=true`，重验须 Owner 本人提供批准人，AI 不代填；2026-12-17 Owner 回复「用廖俊健，接着把这串跑完」后，按序以廖俊健签署重验 QA-04、DP-02 及 DP-03、CL-03，G4/G5 重闭，`check_enh_ui.py` 复跑 8/8 通过（cascade 11/11；未手改 `passes`、未降阈值）。

## 5. 边界与遗留

- 2026-12-17 10:35–10:48 已用本机 Chrome 有头窗口 + CDP 完成真机只读联调（登录、三栏、消息点选、状态时间线、归档空态、AI 面板只读、主题切换），并修复 2 处样式体验缺陷后重建重验；该时段未执行发送/处理/确认/重试/切换模型等写操作。10:49 服务器日志另见 message 7/8 confirm 200 与两次 PUT /api/v1/ai/active 200（来源未留名，不属只读联调）；窄屏抽屉、通知权限提示与真机写路径仍需人工复核。
- 人工批准：2026-12-17 Owner 已明确批准「用廖俊健，接着把这串跑完」——QA-04、DP-02 以廖俊健签署重验，DP-03、CL-03 随其后重验；G4/G5 门禁经 Owner 批准重闭。
- 回滚：若需回退，`App.vue`、`styles.css`、`StatsPanel.vue`、`DemoControls.vue` 四文件恢复至 `bb33ed9` 版本并删除 `web/src/ui/` 即可，但会再次触发 IM-05/CL-01 哈希失配。

## 6. 第二轮设计稿打磨（2026-12-17）

- 触发：Owner 指示「按之前的设计图完善 UI」；在 ENH-01 已通过（35/38）基础上做高保真视觉/交互打磨，仍属 ENH-01。
- 改动：顶栏品牌/命令面板入口/连接药丸/图标按钮；新增 CommandPalette.vue 与 UiIcon.vue；MessageWorkbench 工具栏 Teleport 到三栏之上并支持排序/重置；消息卡片、会话步骤条与模板、时间线/11 态状态机图、待办/异常/统计整页、登录 hero、演示条。新增文件不新增依赖、不新增 API 路由。
- 验证：`npm run build` 0（29 modules）、`npm run lint` 0、`node --test` 52/52；headless Chrome/CDP 1280×720 演示库演练：登录、注入 6 条演示消息、点选消息、待办/状态回流/异常与恢复/数据反馈、命令面板输入过滤、退出登录；`Runtime.exceptionThrown` 0、无横向溢出；`check_web` 8/8、`check_enh_ui` 8/8、`check_prod_archive_view` 8/8、`check_prod_ai_provider` 8/8、`check_prod_desktop_notify` 8/8、`check_cl01` 8/8。
- 级联：改动 App.vue、styles.css、MessageWorkbench.vue、ConversationReply.vue、StatusTimeline.vue、TodoCenter.vue、FailureCenter.vue、StatsPanel.vue、DemoControls.vue、LoginView.vue；证据哈希更新后触发 IM-05/ENH-01/CL-01/PROD-05/PROD-06 及其依赖闭包重验（详见 progress.md 顶部）。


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


## UI 降噪 P2 重验登记（2026-12-19）

按已批准设计文档 4.6 与第六节 P2 清单实施：登录 facts 仅留「2 接入平台 + 当前消息」、hero 副标题一句化；首访未登录不再误报「会话已失效 / 连接断开」（401 横幅仅在登录态内失效时出现）；≤1023 双栏改上下等分可滚动、≤620 演示条横向滚动；平台字标字号 11px 提至 12px（全局最小字号达标）。对比度实测：暗 text3/surface 6.25、亮 5.38（≥4.5）。1280/1024/390 三档 + 亮色 + 移动登录页实机截图 0 控制台报错。交付物字节变化，按 LF 规范化重算 SHA-256 并重绑定本证据；功能断言与阈值未改动。

| 命令 | 退出码 | 结果 |
|---|---|---|
| node --test（5 文件） | 0 | 56/56 通过 |
| npm run build | 0 | 构建成功 |
| python -m unittest discover -s tests -p "test_*.py"（Python 3.12.10） | 0 | 304 用例 0 失败（2 跳过=MySQL 环境门） |
## PROD-08 重验登记（2026-12-19）

PROD-08 服务端搜索与分页（ADR-0007）改动了本任务绑定的 `web/src/api/client.js`（新增 `searchMessages`）、`web/src/components/MessageWorkbench.vue`（关键词/日期生效时改走服务端搜索 + 「加载更多」分页条）与 `contracts/openapi.json`（登记 q/date_from/date_to/offset 与响应 total）。交付物字节变化，按 LF 规范化重算 SHA-256 并重绑定本证据；ENH-01 的功能断言、阈值与三栏/令牌/状态机口径均未改动。

本轮实测：产品单测 **350** 项 OK（7 跳过全部为 `UM_TEST_MYSQL_URL` 环境门，其中 5 项为 PROD-08 新增 MySQL 方言对照；此前已用真实 MySQL 8.0 容器跑过同一批用例，0 跳过、350 全过）；Harness 单测 **43** 项 OK；前端 `node --test` 五文件 **56/56**；`npm run build` 退出 0。隔离演示库（120 条合成消息）+ 无头 Chrome/CDP 真实鼠标键盘事件实机验证 **8/8**：初始列表按 limit 截断、关键词命中 120 条且服务端返回 total、加载更多按 offset 追加至 100 条、发送人/会话名关键词命中（正文不含该词）、归档视图日期闭区间只命中当日、搜索命中未加载历史消息并可选中补拉详情、全程 0 意外控制台报错（仅首访匿名 `/auth/me` 401 与既有 favicon 404 两项既定语义）。

证据 JSON SHA-256（LF 规范化）：`9c4fbf62c6756aac5cae49659d9c67bf35b196eb58cd42854227344961094a86`

| 命令 | 退出码 | 结果 |
|---|---|---|
| python .harness/scripts/check_web.py | 0 | 8/8 通过 |
| python .harness/scripts/check_cl01.py --min-steps 7 --min-test-count 8 | 0 | 8/8 通过 |
| python -m unittest discover -s tests -p "test_*.py"（Python 3.12.10） | 0 | 350 用例 OK（7 跳过=MySQL 环境门） |
| python -m unittest discover -s .harness/scripts -p "test_*.py" | 0 | 43 用例 OK |
| node --test（time/prefs/filter/desktop/provider 5 文件） | 0 | 56/56 通过 |
| npm run build | 0 | 构建成功 |
| 隔离演示库 + headless Chrome/CDP 实机验证（.runtime/p08_ui_verify.mjs，临时脚本） | 0 | 8/8 通过，6 张截图 |

口径声明不变：离线单测 + headless 结构验证 != 真机浏览器联调；样式稿 != 产品实现闭环。本轮未向真实企业或真实用户发送任何消息，未使用真实凭据。
## PROD-12 重验登记（2026-12-19）

PROD-12 回复模板库（ADR-0007）改动了本任务绑定的 `web/src/components/ConversationReply.vue`（硬编码 `TEMPLATES`/`TEMPLATE_LABELS` 删除，改为 `onMounted` 拉 `listTemplates()` + `<select>` 下拉 + `renderTemplate` 占位符填充）、`web/src/api/client.js`（新增模板 CRUD 方法与三条契约路由）与 `web/src/styles.css`（新增 `.tpl-select`，复用既有令牌）。交付物字节变化后按 LF 规范化重算 SHA-256 并重绑定本证据；ENH-01 的三栏/令牌/状态机诚实语义/无乐观成功等口径与阈值均未改动。

本轮实测：产品单测 **443** 项 OK（10 跳过=MySQL 环境门）；Harness 单测 **43** 项 OK；前端 6 文件 `node --test` **64/64**（原 56 + 新增 reply/templates 8）；`npm run build` 退出 0；`check_web.py` 8/8、`check_cl01.py` 8/8 通过。前端模板渲染由 `web/src/reply/templates.test.js` 8 项 node 单测覆盖（未做真机浏览器联调，模板下拉的实机验证口径仍沿用既有 headless 边界声明）。

证据 JSON SHA-256（LF 规范化）：`d67124977372958ee787301857ffd44cd0b860bc5864798f29a861352b81d66b`

| 命令 | 退出码 | 结果 |
|---|---|---|
| python .harness/scripts/check_web.py | 0 | 8/8 通过 |
| python .harness/scripts/check_cl01.py --min-steps 7 --min-test-count 8 | 0 | 8/8 通过 |
| python -m unittest discover -s tests -p "test_*.py"（Python 3.12.10） | 0 | 443 用例 OK（10 跳过=MySQL 环境门） |
| python -m unittest discover -s .harness/scripts -p "test_*.py" | 0 | 43 用例 OK |
| node --test（6 文件） | 0 | 64/64 通过 |
| npm run build | 0 | 构建成功 |

口径声明不变：离线单测 + headless 结构验证 != 真机浏览器联调；样式稿 != 产品实现闭环。本轮未向真实企业或真实用户发送任何消息，未使用真实凭据。

## PROD-11 重验登记（2026-12-19）

PROD-11 统一设置中心改动了本任务绑定的 `web/src/App.vue`（新增「配置 · 设置中心」导航与渲染分支、会话身份 `session` 由 `client.me()` 注入壳层、顶栏用户芯片改用真实显示名）、`web/src/api/client.js`（复用 PROD-09 既有 `/api/v1/users`、`/api/v1/users/{user_id}` 三条契约路由，新增 listUsers/createUser/updateUser）与 `web/src/styles.css`（新增 `.set-tabs`/`.set-table`/`.set-form`/`.set-grid`，全部复用既有令牌）。新增 `web/src/components/SettingsCenter.vue` 与 `web/src/settings/center.js`（含 18 项 node 单测），未新增依赖、未新增契约路由、未改后端。

ENH-01 的三栏值班台、双主题令牌、状态机诚实语义与八项阈值均未改动；`web/src/store/state.js`、`MessageWorkbench.vue`、`ConversationReply.vue`、`AiProviderPanel.vue` 字节未变。

本轮实测：产品单测 **454** 项 OK（10 跳过=MySQL 环境门）；Harness 单测 **43** 项 OK；ENH-01 绑定的 4 条 node 单测与 5 文件合并跑 **56/56**；`npm run build` 退出 0（33 modules）；`check_web.py` 8/8。设置中心自身另有 PROD-11 报告登记 11 项 Python 结构/逻辑用例与 12/12 隔离演示环境实机验证。

证据 JSON SHA-256（LF 规范化）：`c0b8bacb99e752a2cd057bbdb3f8c72eabd2f31b6e38205833f24dc9ccfc5cf2`

| 命令 | 退出码 | 结果 |
|---|---|---|
| python .harness/scripts/check_web.py | 0 | 8/8 通过 |
| python .harness/scripts/check_cl01.py --min-steps 7 --min-test-count 8 | 0 | 8/8 通过 |
| python -m unittest discover -s tests -p "test_*.py"（Python 3.12.10） | 0 | 454 用例 OK（10 跳过=MySQL 环境门） |
| python -m unittest discover -s .harness/scripts -p "test_*.py" | 0 | 43 用例 OK |
| node --test（prefs / provider / filter / desktop 各 1 条） | 0 | 全部通过 |
| node --test（time/prefs/filter/desktop/provider 5 文件） | 0 | 56/56 通过 |
| npm run build（cwd=web） | 0 | 构建成功 |

口径声明不变：离线单测 + headless 结构验证 != 真机浏览器联调；样式稿 != 产品实现闭环。本轮未向真实企业或真实用户发送任何消息，未使用真实凭据。

## PROD-17 重验登记（2026-12-19）

PROD-17 深度健康检查与运维面板改动了本任务绑定的 `web/src/App.vue`（新增「运维 · 运维面板」导航项与渲染分支，左侧分组切片随之后移）与 `web/src/styles.css`（新增 `.ops-grid`/`.ops-verdict`/`.ops-failures`，全部复用既有令牌与 `.set-table`/`.kpi` 结构）。新增 `web/src/components/OpsPanel.vue` 与 `web/src/ops/health.js`（含 15 项 node 单测），面板只读：数据仅取既有 `/api/v1/health` 与 `/api/v1/stats`，未新增依赖、未新增契约路由、未改后端、未新增写路径。

ENH-01 的三栏值班台、双主题令牌、状态机诚实语义与八项阈值均未改动；`web/src/store/state.js`、`api/client.js`、`api/stream.js`、`MessageWorkbench.vue`、`ConversationReply.vue`、`AiProviderPanel.vue` 字节未变。

本轮实测：产品单测 **464** 项 OK（10 跳过=MySQL 环境门）；Harness 单测 **43** 项 OK；ENH-01 绑定的 4 条 node 单测与 5 文件合并跑 **56/56**；`npm run build` 退出 0（35 modules）；`check_web.py` 8/8。运维面板自身另有 PROD-17 报告登记 10 项 Python 结构/逻辑用例、15 项 node 单测与 13/13 隔离演示环境实机验证。

证据 JSON SHA-256（LF 规范化）：`3b96a3b22cfe41d0d9fa11f5c756e3e5acc1fc877d3b7487ae23212f4b13d9f8`

| 命令 | 退出码 | 结果 |
|---|---|---|
| python .harness/scripts/check_web.py | 0 | 8/8 通过 |
| python .harness/scripts/check_cl01.py --min-steps 7 --min-test-count 8 | 0 | 8/8 通过 |
| python -m unittest discover -s tests -p "test_*.py"（Python 3.12.10） | 0 | 464 用例 OK（10 跳过=MySQL 环境门） |
| python -m unittest discover -s .harness/scripts -p "test_*.py" | 0 | 43 用例 OK |
| node --test（prefs / provider / filter / desktop 各 1 条） | 0 | 全部通过 |
| node --test（time/prefs/filter/desktop/provider 5 文件） | 0 | 56/56 通过 |
| npm run build（cwd=web） | 0 | 构建成功 |

口径声明不变：离线单测 + headless 结构验证 != 真机浏览器联调；样式稿 != 产品实现闭环。本轮未向真实企业或真实用户发送任何消息，未使用真实凭据。

## PROD-14 重验登记（2026-12-19）

PROD-14 批量操作与多选（ADR-0007 已批准的 `POST /api/v1/messages/batch`）改动了本任务绑定的 `web/src/components/MessageWorkbench.vue`（每行多选框、吸顶批量坞 `.batch-dock`、逐条结果回显、「已忽略」快捷筛选与取消忽略）、`web/src/api/client.js`（新增 `batchMessages`，读侧忽略集合同样走该端点的只读 `status` 动作，未新增契约路由）与 `web/src/styles.css`（新增 `.batch-dock`/`.batch-bar`/`.batch-all`/`.msg-check`/`.batch-results`/`.tag.mark-ignored`，全部复用既有令牌）。新增 `web/src/batch/select.js` 纯逻辑模块与 13 项 node 单测；`contracts/openapi.json` 登记 batch 路径与三个 schema。

ENH-01 的三栏值班台、双主题令牌、状态机诚实语义与八项阈值均未改动；`web/src/store/state.js`、`api/stream.js`、`ui/prefs.js`、`ui/prefs.test.js`、`ConversationReply.vue`、`AiProviderPanel.vue`、`App.vue` 字节未变。用户主动忽略是服务端标记，不写入消息 `status`/`version`，冻结状态机语义未被改写。

本轮实测：产品单测 **489** 项 OK（10 跳过=MySQL 环境门）；Harness 单测 **43** 项 OK；前端 9 个纯逻辑测试文件合并跑 **110/110**；`npm run build` 退出 0（36 modules）；`check_web.py` 8/8。批量功能自身另有 PROD-14 报告登记 25 项 Python 单测、13 项 node 单测与 16/16 隔离演示环境实机验证（13 张截图）。

`regression` 字段保留 ENH-01 验收当时冻结的 17 路由 / 273 单测基线口径不变；本轮真实数字另记于证据的 `regression_current`（24 路由 / 489 单测 / 主闭环退出 0），两者不混淆。

证据 JSON SHA-256（LF 规范化）：`f5614d28d42da3d5e87a227f05a353e77e9c16d5e7495df9bf316d85b42ad376`

| 命令 | 退出码 | 结果 |
|---|---|---|
| python .harness/scripts/check_web.py | 0 | 8/8 通过 |
| python .harness/scripts/check_cl01.py --min-steps 7 --min-test-count 8 | 0 | 8/8 通过 |
| python -m unittest discover -s tests -p "test_*.py"（Python 3.12.10） | 0 | 489 用例 OK（10 跳过=MySQL 环境门） |
| python -m unittest discover -s .harness/scripts -p "test_*.py" | 0 | 43 用例 OK |
| node --test（prefs / provider / filter / desktop 各 1 条） | 0 | 全部通过（14 / 14 / 12 / 12） |
| node --test（前端 9 个纯逻辑测试文件） | 0 | 110/110 通过 |
| npm run build（cwd=web） | 0 | 构建成功（36 modules） |

口径声明不变：离线单测 + headless 结构验证 != 真机浏览器联调；样式稿 != 产品实现闭环。本轮未向真实企业或真实用户发送任何消息，未使用真实凭据。

## PROD-18 重验登记（2026-12-19）

PROD-18 站内通知中心与未读计数改动了本任务绑定的两份交付物：`web/src/App.vue`（铃铛弹出层改为挂载 `NotificationCenter`，`handleNotifyEvent` 在同一 WS 入口同时喂桌面通知与站内通知中心，新增 `syncNotifyCenter` / `syncOverdue` / `openNotification`，`clearBadge` 改为「全部已读」语义，退出登录清空通知与已读）与 `web/src/styles.css`（新增 `.pop-notify` / `.nc-*` 一组样式，全部复用既有令牌，含 ≤620px 收窄规则）。新增 `web/src/notify/center.js` 纯逻辑模块、`web/src/notify/center.test.js`（15 项 node 单测）、`web/src/components/NotificationCenter.vue` 与 `tests/test_prod18_notifications.py`（21 项）。

未改动：`contracts/openapi.json`（路由仍 24 条，本轮零新增）、`web/src/api/client.js`、`api/stream.js`、`store/state.js`、`ui/prefs.js`、`ui/prefs.test.js`、`MessageWorkbench.vue`、`ConversationReply.vue`、`AiProviderPanel.vue`。超期提醒复用既有只读 `GET /api/v1/stats` 的 `receipt_follow_up` 建议，不新增路由、不改消息 schema、不动冻结状态机。ENH-01 的三栏值班台、双主题令牌、状态机诚实语义与八项阈值均未改动。

本轮实测：产品单测 **510** 项 OK（10 跳过=MySQL 环境门）；Harness 单测 **43** 项 OK；前端 10 个纯逻辑测试文件合并跑 **125/125**；`npm run build` 退出 0（38 modules）；`npm run lint` 无告警；`check_web.py` 8/8。通知中心自身另有 PROD-18 报告登记 21 项 Python 单测、15 项 node 单测与 18/18 隔离演示环境实机验证（10 张截图）。

`regression` 字段保留 ENH-01 验收当时冻结的 17 路由 / 273 单测基线口径不变；本轮真实数字另记于证据的 `regression_current`（24 路由 / 510 单测 / 主闭环退出 0），两者不混淆。

证据 JSON SHA-256（LF 规范化）：`76bb714066bfa4f01d3646075c19a600ac147e9173a21d4f50a6f74989d42eba`

| 命令 | 退出码 | 结果 |
|---|---|---|
| python .harness/scripts/check_web.py | 0 | 8/8 通过 |
| python .harness/scripts/check_cl01.py --min-steps 7 --min-test-count 8 | 0 | 8/8 通过 |
| python -m unittest discover -s tests -p "test_*.py"（Python 3.12.10） | 0 | 510 用例 OK（10 跳过=MySQL 环境门） |
| python -m unittest discover -s .harness/scripts -p "test_*.py" | 0 | 43 用例 OK |
| node --test（prefs / provider / filter / desktop 各 1 条） | 0 | 全部通过（14 / 14 / 12 / 12） |
| node --test（前端 10 个纯逻辑测试文件） | 0 | 125/125 通过 |
| npm run build（cwd=web） | 0 | 构建成功（38 modules） |
| npm run lint（cwd=web） | 0 | 无告警 |

口径声明不变：离线单测 + headless 结构验证 != 真机浏览器联调；样式稿 != 产品实现闭环。本轮未向真实企业或真实用户发送任何消息，未使用真实凭据。

## PROD-13 重验登记（2026-12-20）

PROD-13 待办增强（截止 / 提醒 / 备注 / 指派，ADR-0007 已批准的待办字段增量）改动了本任务绑定的三份交付物：`web/src/api/client.js`（新增 `todo: "/api/v1/todos/{messageId}"` 路由常量与 `updateTodo(messageId, patch)`；非 401 失败改为优先透出服务端 `message`，让待办校验原因能显示到表单上）、`web/src/App.vue`（`refresh` 并行多取一次 `client.listTodos("?overdue=true")` 作为超期页真值；`syncOverdue` 改为消费 `notifyCenter.syncStats()` 返回的**本次新增**条目，对 `source="todo"` 的超期建议适配出本地 `todo.due` 事件喂桌面通知；`TodoCenter` 传入 `client` 并接 `refresh`）、`web/src/styles.css`（新增 `.todo-overdue` / `.todo-meta` / `.todo-note` / `.todo-form` / `.todo-hint` / `.todo-error` / `.todo-actions`，全部复用既有令牌，含 ≤620px 收窄）。

契约按 ADR-0007 增量：`GET /api/v1/todos` 新增 `overdue` 布尔筛选，新增 `PATCH /api/v1/todos/{messageId}`，`TodoItem` 增 `due_at` / `assignee` / `note` / `overdue`，新增 `TodoPatchRequest` / `TodoExtension` schema，`SuggestionItem.kind` 增 `todo_due`，`AuditLogEntry.action` 增 `todo.update`；路由 24 → **25** 条。新增后端侧表模块 `src/runtime/todo_ext.py`（不碰 `messages` 表、不改状态机）、`TodoCenter.vue` 的截止时间/负责人/内部备注编辑表单与 `tests/test_prod13_todos.py`（36 项）。

未改动：`web/src/api/stream.js`（WS 仍契约 5 事件，`todo.due` 只是前端适配事件名，不进 WS 白名单）、`store/state.js`、`ui/prefs.js`、`ui/prefs.test.js`、`MessageWorkbench.vue`、`ConversationReply.vue`、`AiProviderPanel.vue`、`docs/design/adr/0005-ui-refactor.md`。ENH-01 的三栏值班台、双主题令牌、状态机诚实语义（无乐观 replied）、包依赖冻结与八项阈值均未改动。内部备注只存侧表、只回待办视图，离线用例已断言其不出现在 outbox 载荷与消息详情中。

本轮实测：产品单测 **546** 项 OK（11 跳过=MySQL/环境门）；Harness 单测 **43** 项 OK；前端 10 个纯逻辑测试文件合并跑 **128/128**；`npm run build` 退出 0（38 modules）；`npm run lint` 无告警；`check_web.py` 8/8；`check_cl01.py --min-steps 7 --min-test-count 8` 8/8（主闭环退出 0）。

`regression` 字段保留 ENH-01 验收当时冻结的 17 路由 / 273 单测基线口径不变；本轮真实数字另记于证据的 `regression_current`（25 路由 / 546 单测 / 主闭环退出 0），两者不混淆。

证据 JSON SHA-256（LF 规范化）：`e51bb01e7f81a769ea1eb1c2d1fb6fc92506e98af1f304dc7f9d7d14c4e71e79`

| 命令 | 退出码 | 结果 |
|---|---|---|
| python .harness/scripts/check_web.py | 0 | 8/8 通过 |
| python .harness/scripts/check_cl01.py --min-steps 7 --min-test-count 8 | 0 | 8/8 通过 |
| python -m unittest discover -s tests -p "test_*.py"（Python 3.12.10） | 0 | 546 用例 OK（11 跳过=MySQL/环境门） |
| python -m unittest discover -s .harness/scripts -p "test_*.py" | 0 | 43 用例 OK |
| node --test（prefs / provider / filter / desktop 各 1 条） | 0 | 全部通过（14 / 14 / 12 / 13） |
| node --test（前端 10 个纯逻辑测试文件） | 0 | 128/128 通过 |
| npm run build（cwd=web） | 0 | 构建成功（38 modules） |
| npm run lint（cwd=web） | 0 | 无告警 |

口径声明不变：离线单测 + headless 结构验证 != 真机浏览器联调；样式稿 != 产品实现闭环。本轮未向真实企业或真实用户发送任何消息，未使用真实凭据。
## PROD-15 重验登记（2026-12-20）

PROD-15 入站附件下载（ADR-0007）改动了本任务绑定的 `web/src/components/ConversationReply.vue`（新增附件清单、未下载标记与下载入口）、`web/src/api/client.js`（新增 `listAttachments` / `downloadAttachment` / `attachmentDownloadUrl` 与两条契约路由）与 `web/src/styles.css`（新增 `.conv-attachments` / `.att-*`，复用既有令牌）。交付物字节变化后按 LF 规范化重算 SHA-256 并重绑定本证据；ENH-01 的三栏/令牌/状态机诚实语义/无乐观成功等口径与阈值均未改动。`regression_current` 更新为 27 路由 / 581 单测 / 主闭环退出 0；`regression` 保留冻结的 17 路由 / 273 单测基线。

本轮实测：产品单测 **581** 项 OK（12 跳过=MySQL 环境门）；Harness 单测 **43** 项 OK；前端 10 个纯逻辑测试文件 **128/128**；`npm run build` 与 `npm run lint` 退出 0；`check_web.py` 8/8、`check_cl01.py` 8/8 通过。

证据 JSON SHA-256（LF 规范化）：`27434a86e0994a30a0d84cbc5f43140f966c9e48d3c747b01cdca1500f5078a1`

| 命令 | 退出码 | 结果 |
|---|---|---|
| python .harness/scripts/check_web.py | 0 | 8/8 通过 |
| python .harness/scripts/check_cl01.py --min-steps 7 --min-test-count 8 | 0 | 8/8 通过 |
| python -m unittest discover -s tests -p "test_*.py"（Python 3.12.10） | 0 | 581 用例 OK（12 跳过=MySQL 环境门） |
| python -m unittest discover -s .harness/scripts -p "test_*.py" | 0 | 43 用例 OK |
| node --test（前端 10 个纯逻辑文件） | 0 | 128/128 通过 |
| npm run build / npm run lint | 0 | 构建/lint 成功 |

口径声明不变：离线单测 + headless 结构验证 != 真机浏览器联调；样式稿 != 产品实现闭环。本轮未向真实企业或真实用户发送任何消息，未使用真实凭据。
## PROD-16 重验登记（2026-12-20）

PROD-16 导出、备份与数据保留（ADR-0007）改动了本任务绑定的 `web/src/api/client.js`（新增 4 条契约路由与 `listExports` / `exportUrl` / `retention` / `updateRetention` / `cleanupRetention` 方法，`expand()` 支持 `{kind}`）。交付物字节变化后按 LF 规范化重算 SHA-256 并重绑定本证据；ENH-01 的三栏/令牌/状态机诚实语义/无乐观成功等口径与阈值均未改动。`regression_current` 更新为 31 路由 / 628 单测 / 主闭环退出 0；`regression` 保留冻结的 17 路由 / 273 单测基线。

本轮实测：产品单测 **628** 项 OK（12 跳过=MySQL 环境门）；Harness 单测 **43** 项 OK；前端 10 个纯逻辑测试文件 **132/132**；`npm run build` 与 `npm run lint` 退出 0；`check_web.py` 8/8、`check_cl01.py` 8/8 通过。

证据 JSON SHA-256（LF 规范化）：`e240d1fe9d2d87c62748c9e9e6b30bb31c904c7f23768df05d5908ab79727d51`

| 命令 | 退出码 | 结果 |
|---|---|---|
| python .harness/scripts/check_web.py | 0 | 8/8 通过 |
| python .harness/scripts/check_cl01.py --min-steps 7 --min-test-count 8 | 0 | 8/8 通过 |
| python -m unittest discover -s tests -p "test_*.py"（Python 3.12.10） | 0 | 628 用例 OK（12 跳过=MySQL 环境门） |
| python -m unittest discover -s .harness/scripts -p "test_*.py" | 0 | 43 用例 OK |
| node --test（前端 10 个纯逻辑文件） | 0 | 132/132 通过 |
| npm run build / npm run lint | 0 | 构建/lint 成功 |

口径声明不变：离线单测 + headless 结构验证 != 真机浏览器联调；样式稿 != 产品实现闭环。本轮未向真实企业或真实用户发送任何消息，未使用真实凭据。
## PROD-19 重验登记（2026-12-20）

PROD-19 帮助引导、快捷键与 PWA 改动了本任务绑定的 `web/src/App.vue`（HelpOverlay 首次引导/快捷键弹层、GlobalErrorPage 全局错误页、快捷键解析）、`web/src/components/ConversationReply.vue`（未发送草稿自动保存/恢复）与 `web/src/styles.css`（`.help-*` / `.error-*` 样式，复用既有令牌）。交付物字节变化后按 LF 规范化重算 SHA-256 并重绑定本证据；ENH-01 的三栏/令牌/状态机诚实语义/无乐观成功等口径与阈值均未改动。`regression_current` 更新为 31 路由 / 649 单测 / 主闭环退出 0；`regression` 保留冻结的 17 路由 / 273 单测基线。

本轮实测：产品单测 **649** 项 OK（12 跳过=MySQL 环境门）；Harness 单测 **43** 项 OK；前端 12 个纯逻辑测试文件 **146/146**；`npm run build` 与 `npm run lint` 退出 0；`check_web.py` 8/8、`check_cl01.py` 8/8 通过；隔离演示库 + 无头 Chrome/CDP 实机 **22/22**（首次引导、快捷键帮助、Alt 切视图、草稿刷新恢复、SW 注册、断网缓存外壳与草稿可读、全局错误页）。

证据 JSON SHA-256（LF 规范化）：`63b8b9cba224f23d1e7ce42b37035cc10125899fa4fb92c1199428f565295fdc`

| 命令 | 退出码 | 结果 |
|---|---|---|
| python .harness/scripts/check_web.py | 0 | 8/8 通过 |
| python .harness/scripts/check_cl01.py --min-steps 7 --min-test-count 8 | 0 | 8/8 通过 |
| python -m unittest discover -s tests -p "test_*.py"（Python 3.12.10） | 0 | 649 用例 OK（12 跳过=MySQL 环境门） |
| python -m unittest discover -s .harness/scripts -p "test_*.py" | 0 | 43 用例 OK |
| node --test（前端 12 个纯逻辑文件） | 0 | 146/146 通过 |
| npm run build / npm run lint | 0 | 构建/lint 成功 |

口径声明不变：离线单测 + headless 结构验证 != 真机浏览器联调；样式稿 != 产品实现闭环。本轮未向真实企业或真实用户发送任何消息，未使用真实凭据。
## PROD-20 重验登记（2026-12-20）

PROD-20 AI 值班参谋（ADR-0008）改动了本任务绑定的 `web/src/App.vue`（ConversationReply `@select` 接线）、
`web/src/components/ConversationReply.vue`（挂载 AdviceCard / applyAdviceDraft 仅填回复框）、
`web/src/api/client.js`（aiAdvice / adviceAdopt / adviceMetrics 路由与方法）与 `web/src/styles.css`（`.advice-*`，复用既有令牌）。
交付物字节变化后按 LF 规范化重算 SHA-256 并重绑定本证据；ENH-01 的三栏/令牌/状态机诚实语义/无乐观成功等口径与阈值均未改动。
`regression_current` 更新为 34 路由 / 683 单测 / 主闭环退出 0；`regression` 保留冻结的 17 路由 / 273 单测基线。

本轮实测：产品单测 **683** 项 OK（12 跳过=MySQL 环境门；PROD-20 新增 34 项）；Harness **43**；前端 12 文件 **146/146**；
`npm run build` / `npm run lint` 退出 0；`check_web`/`check_cl01`/`check_prod_ai_provider`/`check_prod_archive_view`/
`check_prod_desktop_notify`/`check_enh_ui` 均 8/8；隔离演示库 + 无头 Chrome/CDP 实机 **17/17**（建议卡生成→采纳草稿→
转为待办→缺密钥降级；采纳前后消息 stored/1 未变、采纳率 1/1 实算）。

证据 JSON SHA-256（LF 规范化）：`3dcd6e28ba608659bd1983e546e026463f4bcc90acb3bb0160fb354c354ae9f6`

| 命令 | 退出码 | 结果 |
|---|---|---|
| python .harness/scripts/check_web.py | 0 | 8/8 通过 |
| python .harness/scripts/check_cl01.py --min-steps 7 --min-test-count 8 | 0 | 8/8 通过 |
| python .harness/scripts/check_prod_ai_provider.py | 0 | 8/8 通过 |
| python -m unittest discover -s tests -p "test_*.py"（Python 3.12） | 0 | 683 用例 OK（12 跳过=MySQL 环境门） |
| python -m unittest discover -s .harness/scripts -p "test_*.py" | 0 | 43 用例 OK |
| node --test（前端 12 个纯逻辑文件） | 0 | 146/146 通过 |
| npm run build / npm run lint | 0 | 构建/lint 成功 |

口径声明不变：离线单测 + headless 结构验证 != 真机浏览器联调；Mock 供应商 != 真实模型效果；未向真实企业或真实用户发送任何消息，未使用真实凭据。
## PROD-21 重验登记（2026-12-20）

PROD-21 交班简报 / 值班日报（ADR-0009）改动了本任务绑定的 `web/src/App.vue`（第 8 个主视图「交班简报」、BriefingPanel、`@drill` 回链过滤、Alt+1..8）、
`web/src/components/MessageWorkbench.vue`（回链 focusIds/focusLabel 临时过滤 + 缺失消息补拉 + 「清除回链筛选」横幅，不改 `filterMessages` 语义）、
`web/src/api/client.js`（briefings 系列 4 路由 + 5 方法、`{briefingId}` 展开、text 模式导出）与 `web/src/styles.css`（`.briefing-*`，复用既有令牌）。
交付物字节变化后按 LF 规范化重算 SHA-256 并重绑定本证据；ENH-01 的三栏/令牌/状态机诚实语义/无乐观成功等口径与阈值均未改动。
`regression_current` 更新为 **38 路由 / 725 单测** / 主闭环退出 0；`regression` 保留冻结的 17 路由 / 273 单测基线。

本轮实测：产品单测 **725** 项 OK（12 跳过=MySQL 环境门；PROD-21 新增 42 项）；Harness 43；前端 12 文件 **146/146**；`npm run build` /
`npm run lint` 退出 0；`check_web`/`check_cl01`/`check_prod_archive_view`/`check_prod_ai_provider`/`check_prod_desktop_notify`/`check_enh_ui`
均 8/8；隔离演示库 + 无头 Chrome/CDP 实机 **22/22**（交班简报生成→回链过滤→复制 Markdown→导出 .md/.csv→人工确认交班→缺密钥降级纯数据版；
生成/确认前后消息状态与 version 不变）。

证据 JSON SHA-256（LF 规范化）：`fcfda574026fb08400a0d146d7392c97ca6a1237d3514061365c27125d3c3e61`

| 命令 | 退出码 | 结果 |
|---|---|---|
| python .harness/scripts/check_web.py | 0 | 8/8 通过 |
| python .harness/scripts/check_cl01.py --min-steps 7 --min-test-count 8 | 0 | 8/8 通过 |
| python -m unittest discover -s tests -p "test_*.py"（Python 3.12） | 0 | 725 用例 OK（12 跳过=MySQL 环境门） |
| python -m unittest discover -s .harness/scripts -p "test_*.py" | 0 | 43 用例 OK |
| node --test（前端 12 个纯逻辑文件） | 0 | 146/146 通过 |
| npm run build / npm run lint | 0 | 构建/lint 成功 |

口径声明不变：离线单测 + headless 结构验证 != 真机浏览器联调；Mock 供应商 != 真实模型效果；未向真实企业或真实用户发送任何消息，未使用真实凭据。
## PROD-22 重验登记（2026-12-20）

PROD-22 可交互可靠性沙盘（仅演示端点，ADR-0010；**无冻结契约增量**）改动了本任务绑定的 `web/src/App.vue`
（`demoMode` 探测 `/api/v1/demo/mode`、`views` 改为 computed、演示模式追加第 9 个视图「可靠性演练」`SANDBOX_VIEW`、
rail 运维组加分沙盘按钮、`<SandboxPanel @select>` 挂载；Alt+1..8 映射与 `BASE_VIEWS` 顺序不变）与
`web/src/styles.css`（`.sandbox-*`，复用既有令牌）。交付物字节变化后按 LF 规范化重算 SHA-256 并重绑定本证据；
ENH-01 的三栏/令牌/状态机诚实语义/无乐观成功等口径与阈值均未改动。
`regression_current` 更新为 **38 路由 / 754 单测** / 主闭环退出 0；`regression` 保留冻结的 17 路由 / 273 单测基线。

本轮实测：产品单测 **754** 项 OK（12 跳过=MySQL 环境门；PROD-22 新增 29 项）；Harness 43；前端 12 文件 **146/146**；
`npm run build` / `npm run lint` 退出 0；`check_web`/`check_cl01`/`check_prod_archive_view`/`check_prod_ai_provider`/
`check_prod_desktop_notify`/`check_enh_ui` 均 8/8；隔离演示库 + 无头 Chrome/CDP 实机 **25/25**（演示模式 rail 出现
「可靠性演练」→ 5 场景按钮 → 429 重试 5/4 + 退避 500/1000/2000/4000 + 已降级 + send_failed → Token 2 次尝试/刷新 1 →
replied → 超时 1/0 send_failed → 崩溃恢复 → 重复事件幂等 → 合成消息回链 → 0 意外控制台报错）。

证据 JSON SHA-256（LF 规范化）：`2778cda536f5b2a917d20bd48c513715943472ea7802962b49cab2d9ac7a74ff`

| 命令 | 退出码 | 结果 |
|---|---|---|
| python .harness/scripts/check_web.py | 0 | 8/8 通过 |
| python .harness/scripts/check_cl01.py --min-steps 7 --min-test-count 8 | 0 | 8/8 通过 |
| python -m unittest discover -s tests -p "test_*.py"（Python 3.12） | 0 | 754 用例 OK（12 跳过=MySQL 环境门） |
| python -m unittest discover -s .harness/scripts -p "test_*.py" | 0 | 43 用例 OK |
| node --test（前端 12 个纯逻辑文件） | 0 | 146/146 通过 |
| npm run build / npm run lint | 0 | 构建/lint 成功 |

口径声明不变：离线单测 + headless 结构验证 != 真机浏览器联调；Mock/沙盘 MockTransport != 真实平台故障实测；未向真实企业或真实用户发送任何消息，未使用真实凭据。
## PROD-23 重验登记（2026-12-20）

PROD-23 规则自动化中心（ADR-0011）改动了本任务绑定的 `web/src/App.vue`（`views` computed 追加 `RULE_VIEW`「规则自动化」；
rail 增「自动化」组：规则自动化 + 演示模式沙盘；`<RuleCenter @select>` 挂载；Alt+1..8 与 `BASE_VIEWS` 顺序不变）、
`web/src/api/client.js`（rules 系列 5 路由 / 6 方法 + `listAudit`、`{ruleId}` 展开）与 `web/src/styles.css`（`.rule-*`，复用既有令牌）。
交付物字节变化后按 LF 规范化重算 SHA-256 并重绑定本证据；ENH-01 的三栏/令牌/状态机诚实语义/无乐观成功等口径与阈值均未改动。
`regression_current` 更新为 **43 路由 / 791 单测** / 主闭环退出 0；`regression` 保留冻结的 17 路由 / 273 单测基线。

本轮实测：产品单测 **791** 项 OK（12 跳过=MySQL 环境门；PROD-23 新增 37 项）；Harness 43；前端 12 文件 **146/146**；
`npm run build` / `npm run lint` 退出 0；`check_web`/`check_cl01`/`check_prod_archive_view`/`check_prod_ai_provider`/
`check_prod_desktop_notify`/`check_enh_ui` 均 8/8；隔离演示库 + 无头 Chrome/CDP 实机 **20/20**（规则自动化：新建→预览只读→执行→
命中 1/标记/审计→幂等→启停→标记回链→消息状态/version 不变→0 意外控制台报错）。

证据 JSON SHA-256（LF 规范化）：`654ab09e23052ff43669f826fb3ff8c7383ff1f7f84c295eeb6b1f882b6a5cd0`

| 命令 | 退出码 | 结果 |
|---|---|---|
| python .harness/scripts/check_web.py | 0 | 8/8 通过 |
| python .harness/scripts/check_cl01.py --min-steps 7 --min-test-count 8 | 0 | 8/8 通过 |
| python -m unittest discover -s tests -p "test_*.py"（Python 3.12） | 0 | 791 用例 OK（12 跳过=MySQL 环境门） |
| python -m unittest discover -s .harness/scripts -p "test_*.py" | 0 | 43 用例 OK |
| node --test（前端 12 个纯逻辑文件） | 0 | 146/146 通过 |
| npm run build / npm run lint | 0 | 构建/lint 成功 |

口径声明不变：离线单测 + headless 结构验证 != 真机浏览器联调；未向真实企业或真实用户发送任何消息，未使用真实凭据。
## PROD-24 重验登记（2026-12-20）

PROD-24 问消息（ADR-0012）改动了本任务绑定的 `web/src/App.vue`（`views` computed 增 `ASK_VIEW`「问消息」；rail「自动化」组
= 规则自动化 + 问消息 (+ 演示模式沙盘)；`<AskPanel @select>` 挂载；Alt+1..8 与 `BASE_VIEWS` 顺序不变）、
`web/src/api/client.js`（`ask` 路由/方法）与 `web/src/styles.css`（`.ask-*`，复用既有令牌）。
交付物字节变化后按 LF 规范化重算 SHA-256 并重绑定本证据；ENH-01 的三栏/令牌/状态机诚实语义/无乐观成功等口径与阈值均未改动。
`regression_current` 更新为 **44 路由 / 823 单测** / 主闭环退出 0；`regression` 保留冻结的 17 路由 / 273 单测基线。

本轮实测：产品单测 **823** 项 OK（12 跳过=MySQL 环境门；PROD-24 新增 32 项）；Harness 43；前端 12 文件 **146/146**；
`npm run build` / `npm run lint` 退出 0；`check_web`/`check_cl01`/`check_prod_archive_view`/`check_prod_ai_provider`/
`check_prod_desktop_notify`/`check_enh_ui` 均 8/8；隔离演示库 + 无头 Chrome/CDP 实机 **14/14**（问消息：结构化筛选
平台=飞书+日期+关键词 → AI 回答+命中 1 → 结论 #message_id 回链原文 → 纯关键词问题 → 缺密钥退化为关键词搜索+规则式回答 →
恢复模型后结构化筛选 → 无结果引导 → 只读复核 → 0 意外控制台报错）。

证据 JSON SHA-256（LF 规范化）：`05a9c02a6cb5f0f7dde0d6653d7bf665277f3a23ea403700827bbee540f6b615`

| 命令 | 退出码 | 结果 |
|---|---|---|
| python .harness/scripts/check_web.py | 0 | 8/8 通过 |
| python .harness/scripts/check_cl01.py --min-steps 7 --min-test-count 8 | 0 | 8/8 通过 |
| python -m unittest discover -s tests -p "test_*.py"（Python 3.12） | 0 | 823 用例 OK（12 跳过=MySQL 环境门） |
| python -m unittest discover -s .harness/scripts -p "test_*.py" | 0 | 43 用例 OK |
| node --test（前端 12 个纯逻辑文件） | 0 | 146/146 通过 |
| npm run build / npm run lint | 0 | 构建/lint 成功 |

口径声明不变：离线单测 + headless 结构验证 != 真机浏览器联调；Mock 供应商 != 真实模型效果；未向真实企业或真实用户发送任何消息，未使用真实凭据。
## PROD-25 重验登记（2026-12-20）

PROD-25 跨平台同事件合并（ADR-0013）改动了本任务绑定的 `web/src/App.vue`（`views` computed 增 `EVENT_VIEW`「统一事件」；
rail「自动化」组 = 规则自动化 / 问消息 / 统一事件 (+ 演示模式沙盘)；`<EventCenter @select>` 挂载；Alt+1..8 与 `BASE_VIEWS` 顺序不变）、
`web/src/api/client.js`（events 系列 6 路由 / 6 方法、`{eventId}` 展开）与 `web/src/styles.css`（`.event-*`，复用既有令牌）。
交付物字节变化后按 LF 规范化重算 SHA-256 并重绑定本证据；ENH-01 的三栏/令牌/状态机诚实语义/无乐观成功等口径与阈值均未改动。
`regression_current` 更新为 **50 路由 / 857 单测** / 主闭环退出 0；`regression` 保留冻结的 17 路由 / 273 单测基线。

本轮实测：产品单测 **857** 项 OK（12 跳过=MySQL 环境门；PROD-25 新增 34 项）；Harness 43；前端 12 文件 **146/146**；
`npm run build` / `npm run lint` 退出 0；`check_web`/`check_cl01`/`check_prod_archive_view`/`check_prod_ai_provider`/
`check_prod_desktop_notify`/`check_enh_ui` 均 8/8；隔离演示库 + 无头 Chrome/CDP 实机 **20/20**（统一事件：扫描近似重复 →
自动聚合 2 个跨平台事件（48h 前与无关消息不并入）→ 手动合并 2 条 → 联动处理 stored→processed（replied 跳过）→ 拆分解散 →
撤销 split/merge/scan → 成员 #message_id 回链原文 → 0 意外控制台报错）。

证据 JSON SHA-256（LF 规范化）：`ca8398a81dcbc4660edc66cf58142cf338b43982750e965872e5ff5e46a4afe3`

| 命令 | 退出码 | 结果 |
|---|---|---|
| python .harness/scripts/check_web.py | 0 | 8/8 通过 |
| python .harness/scripts/check_cl01.py --min-steps 7 --min-test-count 8 | 0 | 8/8 通过 |
| python -m unittest discover -s tests -p "test_*.py"（Python 3.12） | 0 | 857 用例 OK（12 跳过=MySQL 环境门） |
| python -m unittest discover -s .harness/scripts -p "test_*.py" | 0 | 43 用例 OK |
| node --test（前端 12 个纯逻辑文件） | 0 | 146/146 通过 |
| npm run build / npm run lint | 0 | 构建/lint 成功 |

口径声明不变：离线单测 + headless 结构验证 != 真机浏览器联调；未向真实企业或真实用户发送任何消息，未使用真实凭据。
