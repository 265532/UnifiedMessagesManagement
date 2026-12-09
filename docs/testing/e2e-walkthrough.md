# QA-03 端到端闭环走查记录

> 记录时间：2026-12-09 ｜ 分支 `harness/bootstrap` ｜ 走查基线提交 `abc14dc`
> 结论：离线走查在真实运行时装配（`RuntimeRepo` / `Ingress` / `OutboxSender` / `confirm_ack`）上，钉钉单聊与飞书群消息各走通 7 步闭环，4 类异常在入口侧可见。
> 平台通道为 Mock，未连接真实平台；Mock 走查通过不等于真实平台端到端现场验收。

## 1. 执行记录

| 项目 | 内容 |
|---|---|
| 命令 | 生成证据：`python tests/test_qa_e2e.py --record`；走查模块：`python -m unittest tests.test_qa_e2e -v`；验证器：`python .harness/scripts/check_qa_e2e.py --min-test-count 6 --min-steps 7 --min-faults 1` |
| 退出码 | 证据生成 0；走查模块 0；验证器 0 |
| 用例数 | 走查模块 13 项（闭环断言 9、接口层接线核对 3、证据比对 1），全部通过，无跳过；产品单测合计 215 项通过；Harness 单测 33 项通过 |
| 环境 | Windows-11-10.0.26300-SP0；Python 3.13.16（标准库 + 仓库源码，未安装 FastAPI）；平台通道为 Mock transport，未发出网络请求 |
| 证据路径 | `.harness/evidence/QA-03/e2e-walkthrough.json` |
| 证据 SHA-256 | `360c5d40ee12f77f7619a18583a6f22fcb6f4f3ed6659595dcd2aa81b8c4c0c2` |
| 步骤数 | 14 步（钉钉 7 步 + 飞书 7 步），两个平台各自完整覆盖 `received → stored → displayed → processed → replying → replied → confirmed` |
| 异常记录 | 4 条：`duplicate`、`send_failed`、`parse_failed`、`receipt_timeout`，入口侧均可见 |
| 阈值 | 最少用例数 6、最少步骤数 7、最少异常记录数 1 |

证据只由 `--record` 显式生成；常规单测与验证器重跑只比对证据、不改写证据文件。

## 2. 走查路径与边界

走查按页面操作顺序调用运行时装配，与接口层的调用关系一致：

1. `Ingress.handle(platform, raw)`：平台事件进入，归一化、去重、入库，广播 `message.created`。
2. `RuntimeRepo.process(message_id, version, note)`：页面标记处理，内部先补记“前端展示”，再推进到 `processed`。
3. `RuntimeRepo.accept_reply(message_id, text, client_request_id)`：受理页面回复，生成出站记录。
4. `OutboxSender.send(message_id)`：在后台线程构造出站载荷并调用平台 Adapter，按平台返回推进 `replied` 或 `send_failed`。
5. `confirm_ack(message_id, receipt)`：平台回执确认，推进 `confirmed`。

边界说明：

- **Mock 平台通道**：两个平台 Adapter 注入的是 Mock transport，按预设返回成功或限流响应，未发出任何网络请求。
- **接口层未运行**：验证解释器与 CI 不安装 FastAPI，走查不启动接口层。`message.reply_accepted` 与处理接口的 `message.status_changed` 只在 `app.py` 的接口闭包内广播，走查用源码解析核对这两处广播语句与仓储调用的接线，并在证据中把这两类事件标注为“接口层广播（源码核对）”，与运行时代码实际广播的事件分开记录。
- **回执入口缺口**：`src/runtime` 中没有任何入口调用 `confirm_ack`。回执确认步骤由走查直接调用仓储暴露的核心方法，不代表平台回执已经能自动进入系统。

## 3. 闭环步骤

两个平台步骤相同，下表以钉钉单聊为例；飞书群消息的差异在“发送通道”一列注明。

| # | 步骤 | 输入 | 输出 | 状态 |
|---|---|---|---|---|
| 1 | 平台事件到达 | 钉钉 Stream 回调体（`msgId=msg-qa03-dt-1`） | `ingress_result=accepted`；状态历史首行 `None → received`，actor=`ingest` | `received` |
| 2 | 去重后入库 | 幂等键 `dingtalk:msg-qa03-dt-1` | `version=1`；待办列表中该消息为 `pending` | `stored` |
| 3 | 页面展示 | 消息 ID | 状态历史行 `stored → displayed`，actor=`web`，reason=`前端展示` | `displayed` |
| 4 | 用户处理 | 消息 ID、`version=1`、处理备注 | `version=3`；待办状态离开 `pending` | `processed` |
| 5 | 页面提交回复，服务端受理 | 回复正文、`client_request_id` | `version=4`；生成出站记录 `outbox_id` | `replying` |
| 6 | 后台线程发送到平台 | 出站记录（钉钉：`robot_chat`；飞书：`reply`） | 钉钉 `errcode=0`；飞书 `code=0`、`msg=success` | `replied` |
| 7 | 平台回执确认 | 回执 `ok=true` 且 `client_request_id` 匹配 | `result=confirmed`；待办状态为 `processed` | `confirmed` |

每个步骤在证据里都记录了 `step`、`input`、`output`、`status`、`exception` 五个字段；闭环步骤的 `exception` 均为 `null`。状态历史逐行核对：两个平台各 7 行，`from_status` 与上一行 `to_status` 首尾相接。

## 4. 事件记录

走查共记录 8 条事件，游标单调不减（2、4、5、6、9、11、12、13）。

| 事件类型 | 来源 | 触发步骤 |
|---|---|---|
| `message.created` | 运行时 `Ingress.handle` 实际广播 | 平台事件到达 |
| `message.status_changed` | 接口层 `process_message`（源码核对） | 用户处理 |
| `message.reply_accepted` | 接口层 `reply_message`（源码核对） | 页面提交回复，服务端受理 |
| `message.status_changed` | 运行时 `OutboxSender.send` 实际广播 | 后台线程发送到平台 |

发送失败时运行时还会广播 `message.send_failed`（见第 5 节）。走查用记录型总线替代 WebSocket 总线，只记录广播调用，没有验证浏览器端的实际推送。

## 5. 异常分支

| 场景 | 注入方式 | 观察到的状态 | 入口侧可见性 |
|---|---|---|---|
| `duplicate` | 同一钉钉事件重放 | `ignored` | 返回 `duplicate`；消息总数前后一致；没有再广播 `message.created` |
| `send_failed` | 平台返回 `errcode=88`（限流） | `send_failed` | 失败列表中可见且 `retryable=true`；消息列表 `send_failed` 筛选可见；广播 `message.send_failed`；页面重试后恢复为 `replied` |
| `parse_failed` | 回调体缺少 `msgId` | `parse_failed` | 返回 `parse_failed`，不入库；只能从接口响应与 evidence 表的 `inbound_parse_failed` 记录看到，消息列表中不可见 |
| `receipt_timeout` | 已发送但回执未到，补偿器按超时时间扫描 | `replied` | 失败列表中出现 `receipt_timeout`，提示“回执超时未确认，平台侧送达状态未知”，不可重试 |

## 6. QA 发现

以下为走查中观察到的问题，均未修改产品代码，交 Dev / RA 处理：

1. **平台回执入口未接线（缺口）**：`src/runtime` 没有调用 `confirm_ack` 的入口，真实链路中 `replied → confirmed` 目前只能由带查询通道的补偿器或人工触发。真实闭环演示前需要补上回执入口，否则“状态回流”的最后一步无法自动完成。
2. **事件载荷与设计稿不一致**：`docs/design/websocket-events.md` 约定 `message.status_changed` 的 `data` 含 `message_id`、`from_status`、`to_status`、`version`，`message.send_failed` 的 `data` 含 `error`、`retryable`，事件还带 `schema_version`、`event_id`、`occurred_at`。实际广播为 `{type, cursor, data: {message}}`。需要 RA 确认以哪一份为准，并同步文档或实现。
3. **`displayed` 没有独立入口**：打开列表不会产生 `displayed`，该状态由处理接口内部补记。若页面需要区分“已展示未处理”，需要单独的展示回调。
4. **`parse_failed` 在页面不可见**：解析失败的消息不入库，运营人员无法在消息列表里发现被丢弃的回调，只能查 evidence 表。

测试编写过程中有一次用例自身错误：首跑 8 项 ERROR 均因走查代码取错列表字段名（`id` 应为 `message_id`），属于测试作者错误，不是产品缺陷；修正后 13 项全部通过。

## 7. 复现方式

```bash
python -m unittest tests.test_qa_e2e -v
python .harness/scripts/check_qa_e2e.py --min-test-count 6 --min-steps 7 --min-faults 1
```

需要重新归档证据时执行 `python tests/test_qa_e2e.py --record`，随后更新本记录中的证据 SHA-256。走查只需标准库与仓库源码，在干净的检出上即可重跑。

## 8. 未覆盖项

- 真实平台的收发与回执：本记录不覆盖，真实链路证据见 `.harness/evidence/IM-03`、`.harness/evidence/IM-04`（2026-12-07 真机复跑）。
- 浏览器页面的人工操作与 WebSocket 实际推送：本记录不覆盖。
- 接口层的 HTTP 实跑：本记录只做源码核对；接口层与登录鉴权的实跑记录见 `docs/testing/exception-boundary-report.md`（QA-02）。
- 视频：未录制，本记录与证据 JSON 作为可复现记录归档。
