# M3 离线演示报告：状态回流与待办聚合（IM-06）

> 可重跑的离线演示记录。全部使用内存 SQLite、伪造事件与 Mock transport，**不连接任何平台、不读取凭证**。
> 结论先行：`check_feedback.py` 8/8、产品单测 172 项 OK、演示 17/17 场景通过；这些只证明入口侧状态回流的内部一致性、超时补偿与失败可见，**不冒充平台侧现场验收**。

## 1. 命令与退出码

| 命令 | 退出码 | 结果 |
|---|---|---|
| `python scripts/m3_feedback_demo.py` | 0 | 17/17 场景通过，写出 `.harness/evidence/IM-06/m3-feedback-demo.json` |
| `python -m unittest tests.test_feedback` | 0 | 11 项 OK |
| `python -m unittest discover -s tests -p "test_*.py"` | 0 | 172 项 OK（IM-06 前 148 + 新增 11 + QA 新增 13） |
| `python -m unittest discover -s .harness/scripts -p "test_*.py"` | 0 | 33 项 OK |
| `python .harness/scripts/check_feedback.py` | 0 | 8/8 项通过 |
| `python .harness/scripts/harness.py validate` | 0 | 结构校验通过 |
| `python .harness/scripts/harness.py scan-secrets` | 0 | 密钥扫描通过 |

## 2. 用例数

- 演示场景：**17**（核心链路 5、运行时装配 3、超时补偿 6、待办聚合与失败可见 3）。
- Dev 单测 `tests/test_feedback.py`：**11**（回执确认、重复回执、回执缺失 / 失败、他人回执、非法流转、超时无查询、超时有查询、查询无回执、发送卡住、聚合过滤、失败列表）。
- QA 独立用例 `tests/test_qa_feedback.py`：**13**（边界与故障注入，见 `core-unit-report.md`）。

## 3. 演示场景

| 场景 | 预期 | 实测 |
|---|---|---|
| 两平台回复后回执确认 | `replied -> confirmed`，事件 `message.status_changed` 带游标 | 通过 |
| 重复回执 | 返回 `duplicate`，不新增状态历史 | 通过 |
| 他人回执 / 回执缺失 / 未回复即回执 | `ReceiptError` / `TransitionError`，状态不变 | 通过 |
| 运行时装配：Mock 平台返回 `errcode=0` | 入口侧 `replied`，回执后 `confirmed`，时间线含 `feedback:` 记录 | 通过 |
| 未超时 | 不补偿 | 通过 |
| `replied` 超时且无查询通道 | 登记 `receipt_timeout`，状态保持 `replied`，失败列表可见、不可重试 | 通过 |
| `replied` 超时且有查询通道 | 补偿为 `confirmed`，失败列表移除 | 通过 |
| `replying` 超时 | 转 `send_failed`，可重试回 `replying` | 通过 |
| 跨平台待办聚合 | 按 `status` / `message_type` / `platform` 计数，契约外 `status` 被拒绝 | 通过 |
| `send_failed` 可见 | 失败列表可重试 | 通过 |

## 4. 环境

- 操作系统：Windows 10.0.26300（本机 `WIN-NMIL7TBQNOV`）
- Python：3.13.16，仅标准库 `unittest` / `sqlite3`
- 存储：`sqlite3 :memory:`；网络：无（Mock transport 记录出站载荷并返回预设响应）
- 分支：`harness/bootstrap`，基线提交 `5654291`

## 5. 证据路径

- 演示输出：`.harness/evidence/IM-06/m3-feedback-demo.json`（每次运行会重新生成，含 `generated_at`；本报告对应的 SHA-256 前 12 位为 `dc5d2b0e7859`）
- 阈值判定器：`.harness/scripts/check_feedback.py`
- 单测：`tests/test_feedback.py`、`tests/test_qa_feedback.py`
- 任务证据：`.harness/evidence/IM-06/result.json`（由 `verify IM-06` 生成）

## 6. 阈值

- `check_feedback.py`：8 项全部通过，任一不满足即退出码 1。
- QA 覆盖率：`src/core/*.py` 可执行行 385 行，命中 93.2%，阈值 `min-line-coverage 80`（`feedback.py` 新增 134 行进入分母）。
- 回执超时阈值：`FEEDBACK_TIMEOUT_SECONDS = 30`。

## 7. 边界

- 离线演示不冒充平台侧现场验收：平台回执在本演示中是伪造字典，运行时场景的平台响应来自 Mock transport；**不等于**飞书 / 钉钉真实回执已与入口状态对齐。真实一致性由 DP / QA 联调与 `gate G3` 现场验收承担。
- `replied` 在状态机中只能到 `confirmed`，因此回执超时不改写为失败状态，只登记 `receipt_timeout` 并在失败列表可见；当前运行时尚未接入平台侧主动查询通道（`query` 回调为空时按无回执处理）。
- 本轮未启动 API 服务、未做浏览器联调，`web/` 未改动。
