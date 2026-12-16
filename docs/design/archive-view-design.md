# PROD-05 历史归档视图设计（活跃 / 归档互斥 + 时间范围筛选）

> 状态：2026-12-16 设计冻结并实施。依据 `docs/design/productization-optimization-plan.md` P1-5 与 `feature_list.json` 的 PROD-05 DoD；范围仅限前端，不改变 `contracts/`、`src/runtime/`、数据库结构与平台接入逻辑。

## 1. 问题与目标

主工作台 `MessageWorkbench.vue` 目前把 `props.messages` 全量渲染，只提供状态、平台、关键词三种筛选。随着 confirmed/dead 消息积累，值班人员会在同一列表里同时看到"待办"与"已办结"，两类消息与归档互斥的诉求无法表达。本次把列表拆成**活跃**与**归档**两个视图：主工作台默认只显示活跃消息，办结消息进入可查的归档列表，并支持按时间范围收窄。

必须如实声明的边界：本次验收是**离线单测 + 代码路径核实**，不是真机浏览器实测，也不等于向平台做过真实发送。筛选完全在浏览器内对已加载的 `messages` 数组进行，不新增后端接口、不改 `listMessages` 查询参数、不改冻结的 OpenAPI 契约。

## 2. 活跃与归档的定义（互斥）

- 归档状态集合 `ARCHIVE_STATUSES = ["confirmed", "dead"]`，与 11 态状态机的终态口径一致：`confirmed` 为回执已确认，`dead` 为多次重试后放弃。
- `isArchived(message)` 只依据 `status` 判定；活跃 = 非归档状态（含 `stored`、`displayed`、`processed`、`replying`、`replied`、`send_failed`、`parse_failed` 等）。
- 两条集合**互斥且不重叠**：任一消息要么进活跃列表，要么进归档列表，不会同时出现，也不会两边都漏掉。异常状态 `send_failed`/`parse_failed` 仍属活跃（需要人工干预），不因为"看着像终结"就被自动归档；失败中心仍独立展示。

## 3. 视图切换与复用现有搜索

工作台保留既有 `keyword` / `statusFilter` / `platformFilter` 三个控件（含 `aria-label="搜索消息内容"`），新增 `view` 状态，默认 `"active"`。切换按钮在"查看归档 / 返回工作台"之间切换；归档视图额外显示 `from`/`to` 两个日期输入。三类筛选条件与视图条件同时作用于同一个 `filterMessages` 纯函数，避免两套筛选逻辑漂移；顶部指标（未处理、消息总数、待回执、异常）改为基于活跃消息统计，并增加"归档"计数。

`filterMessages(messages, { keyword, status, platform, view, from, to })` 的判定顺序：先按 `view` 过滤归档/活跃，再依次套用状态、平台、关键词，最后套用时间范围。任一步不满足即 `return false`。空数组、缺字段、非法 `view` 值都按保守方式处理：非法 `view` 回退为活跃视图，不抛异常、不发请求。

## 4. 时间范围筛选（闭区间）

时间字段采用冻结契约里的 `occurred_at`（`contracts/message.schema.json` 标记为 `date-time`，`src/runtime/repo.py` 的 `flatten()` 已把它返回给前端）。`from`/`to` 为 `YYYY-MM-DD` 字符串，取 `occurred_at` 的前 10 位日期段做字典序比较，两端均为**闭区间**：

- `from` 非空且日期段小于 `from` → 排除；`to` 非空且日期段大于 `to` → 排除；两端相等（同一天）时命中，属边界场景。
- 设置任一时间边界但消息缺 `occurred_at` 或格式无法取到 10 位日期段 → 排除，避免把时间未知的消息误算进归档范围。
- 未设置任何边界时不检查时间，全部状态合规的消息都可见。

日期段比较基于 ISO 字符串前缀，不做时区换算，也不改服务端数据；跨时区展示的语义局限在报告中如实登记。

## 5. 代码结构与可测性

- `web/src/archive/filter.js`：纯逻辑模块，导出 `ARCHIVE_STATUSES`、`isArchived`、`filterMessages`；无浏览器 API、无网络调用，供 `node --test` 直接导入。
- `web/src/archive/filter.test.js`：`node --test` 离线用例，覆盖归档/活跃边界、时间闭区间与未知时间、关键词与三类筛选组合、默认活跃视图、缺字段容错。
- `web/src/components/MessageWorkbench.vue`：接线 `filterMessages`、视图切换与时间输入，保留既有筛选控件。
- `web/src/styles.css`：归档切换与日期输入的轻量样式（如需要）。

`web/src/components/MessageWorkbench.vue` 与 `web/src/archive/` 都不在 IM-05 的文件证据清单内；本次不触碰 `web/src/App.vue`、`web/src/api/stream.js`、`web/src/store/state.js` 等 IM-05 绑定文件，因此不会触发级联重验。这是实现路径选择，不是放宽验证规则。

## 6. 验收口径（如实）

量化阈值由受保护验证器 `.harness/scripts/check_prod_archive_view.py` 判定（8 项，见其 docstring），`feature_list.json` 把验证器自身列为文件证据。命令包含 `node --test web/src/archive/filter.test.js` 与全量 Python 单测，退出码登记在 `.harness/evidence/PROD-05/archive-view.json`；报告 `docs/testing/prod05-archive-view-report.md` 须区分「离线单测」「代码路径核实」与「真机浏览器实测」，不得把 Harness 自检或静态原型冒充产品闭环验证，也不得声明发生过真实发送。

## 7. 已知限制与后续

- 归档判定只看当前 `status`，不回溯状态历史；`confirmed` 之后若状态再变化，列表会按新状态重新归类。
- 时间筛选基于 `occurred_at` 的日期前缀，不做时区换算与精确到秒的范围；需要精确时段时应改为解析完整时间戳。
- 归档列表复用当前已加载的 `messages`（与现有列表同源），不额外分页拉取历史；数据量大时需后端分页支持。
- 真机浏览器里的日期控件、空态文案与切换体验，需后续在演示环境人工复核；本次不以单测结果替代该项。
