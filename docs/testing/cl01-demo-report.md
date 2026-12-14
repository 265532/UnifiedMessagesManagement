# CL-01 闭环打磨与数据反馈面板 · 演示路径报告

> 记录时间：2026-12-14 ｜ 分支 `harness/bootstrap` ｜ 任务 CL-01（G6 / Dev-Core）
> 结论：演示路径在真实运行时装配上走通 7 步闭环（received → stored → displayed → processed → replying → replied → confirmed），重复事件命中真实去重分支，统计与分类建议可追踪，演示库与真实库隔离断言通过。
> **边界：演示路径通过不等于真实平台现场验收，不冒充平台侧真实交互。** 平台通道为 MockTransport，合成事件全程带「演示」标识；脚本未运行 FastAPI，接口层接线由单测静态核对覆盖。

## 1. 执行记录

| 项目 | 内容 |
|---|---|
| 命令 | 证据生成：`python scripts/cl01_demo_path.py --record`；自检：`python scripts/cl01_demo_path.py --check`；单测：`python -m unittest tests.test_cl01_demo -v`；验证器：`python .harness/scripts/check_cl01.py --min-steps 7 --min-test-count 8` |
| 退出码 | 证据生成 0；--check 0；单测 0；验证器 0（见第 5 节复核记录） |
| 用例数 | CL-01 单测 11 项（管线 6、统计 1、接线静态核对 4），全部通过，无跳过；产品单测合计 226 项 OK；Harness 单测 33 项 OK |
| 环境 | Windows-11；Python 3.13.16（标准库 + 仓库源码，验证解释器未安装 FastAPI）；平台通道为 MockTransport，未发出网络请求 |
| 证据路径 | `.harness/evidence/CL-01/demo-path.json` |
| 证据 SHA-256 | `0a72d1b8978e47d78a00c60d9a7d2d46aa8826197a851cd8b2a25ad6877bece4` |
| 阈值 | 最少步骤数 7（覆盖七主态）、最少单测数 8、duplicate 故障分支在案、事件游标单调不减、真实库未触碰断言、suggestions 逐条带 message_id |

证据只由 `--record` 显式生成；`--check`、常规单测与验证器重跑不重写证据文件（避免哈希漂移）。

## 2. 先写会失败的测试（如实记录）

实现前首跑 `python -m unittest tests.test_cl01_demo -v`：`ModuleNotFoundError: No module named 'src.runtime.demo'`，EXIT=1（FAILED errors=1）。随后实现 `src/runtime/demo.py` / `demo_serve.py` / `stats.py` 与 app.py 接线，11 项全部通过。未降阈值、未删用例。

## 3. 演示路径与隔离

路径：`DemoRuntime.inject → Ingress.handle（真实 normalize/去重/入库/广播）→ RuntimeRepo.process / accept_reply → OutboxSender.send（MockTransport）→ confirm_ack`。

- 7 步覆盖七主态；状态历史首尾相接；事件游标单调不减，含 `message.status_changed`。
- duplicate 分支：重投同一 `platform_event_id`，返回 duplicate，消息总数不变，未再广播 `message.created`（demo 端点以 409 呈现，属自定义响应，不冒充既有 ingress 行为）。
- 隔离断言：真实库以哨兵文件 SHA-256 前后比对完全一致；reset 只清演示库（清空后计数 0）；演示入口不启动平台长连接、不读取真实凭据。
- 统计快照：by_platform / by_status 聚合、闭环完成率 0.5（1/2）、待处理 1；suggestions 逐条带 message_id 与理由（第二条飞书消息保持待处理，供分类建议追踪）。

## 4. 交付物与接线

| 交付物 | 说明 |
|---|---|
| `src/runtime/demo.py` | DemoRuntime（inject/duplicate/reset）+ demo 端点注册（契约外，ADR-0003） |
| `src/runtime/demo_serve.py` | 独立演示入口（8001，独立演示库 demo.sqlite3，MockTransport，不启动平台长连接）；serve.py 字节级零改动 |
| `src/runtime/stats.py` | 纯标准库统计聚合 + 规则式分类建议 |
| `src/runtime/app.py` | confirm / stats 两条契约内路由接线；demo 仅当传入 demo 参数时挂载 |
| `contracts/openapi.json` | 仅新增 ADR-0003 批准的两条路由，既有 11 条路由语义不变 |
| `web/src/components/DemoControls.vue` / `StatsPanel.vue` | 演示控制条（仅演示模式显示）与数据反馈面板（纯 CSS 图表，零新增 npm 依赖） |
| `web/src/components/ConversationReply.vue` | 「确认回执」按钮接 confirm 端点 |
| `docs/design/websocket-events.md` | RA 载荷对齐：设计稿向代码对齐，标注「以运行时实现为准」+ 变更记录（QA-03 缺口②闭合） |
| `tests/test_qa_e2e.py` / `docs/testing/e2e-walkthrough.md` | QA-03 断言随事实更新 + 补记；证据 JSON 未重写（QA-04 清单哈希绑定） |

## 5. 验证器复核记录

`python .harness/scripts/check_cl01.py --min-steps 7 --min-test-count 8`：PASS (8/8)，退出码 0（交付物 7/7、演示隔离 4/4、真实管线复用 3/3、回执接线 4/4、统计与分类 3/3、演示路径证据 5/5、离线测试与脚本 3/3、契约/ADR/报告 4/4）。

## 5.1 接口层本机冒烟（QA-02 先例，非 Harness 验证命令）

- 命令：`python scripts/cl01_api_smoke.py`；解释器：本机 Python 3.13.16 + FastAPI 0.165.2 + httpx（验证解释器与 CI 不运行本脚本）。
- 首跑失败（如实）：`demo/mode` 返回 422——`Request` 在 `register_demo_routes` 内惰性导入，FastAPI 无法从模块 globals 解析端点注解，把 `request` 当成查询参数。属产品缺陷，修复为注册时把 `Request` 注入模块 globals（顶层仍不导入 FastAPI）。
- 修复后 **13/13 通过**：登录 → demo/mode → inject → process → reply（后台发送到 replied）→ confirm（省略 client_request_id 走 outbox 默认）→ 重复 confirm 幂等 → 非法态 409 → stats 维度与建议 → demo/duplicate 409 → reset 只清演示库 → 未认证 401。
- 边界：冒烟经 TestClient 走真实 ASGI 装配，平台通道仍为 MockTransport；浏览器页面操作与 WebSocket 实际推送未验证，属 CL-02 范围。

## 6. 边界与遗留

- 演示路径通过不等于真实平台现场验收；MockTransport 与合成事件不冒充平台侧真实交互。
- 接口层未在验证解释器中运行；confirm/stats/demo 端点接线经源码静态核对、单测与本机带依赖冒烟（13/13，见 5.1）覆盖，浏览器实跑属 CL-02 演示与现场验收范围。
- 平台侧主动查询通道仍未接（QA-03 遗留），回执超时补偿仍由既有 worker 承担。
- 第二梯队（聊天视图、流水线动画）未实现，不在本轮 DoD 必需范围。