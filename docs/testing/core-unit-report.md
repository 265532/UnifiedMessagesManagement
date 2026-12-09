# QA-01 核心单元测试报告

> 由 QA-Agent 依据 DoD 独立编写，不复用 Dev 的实现用例，不修改产品代码。
> 本报告记录可重跑命令、真实退出码、环境与证据路径，全部结论用数值表述。

## 1. 环境

- 操作系统：Windows（win32），Git Bash
- Python：3.13.14，仅用标准库 `unittest` / `trace` / `ast`，无第三方测试依赖
- 工作目录：`C:/doc/project/UnifiedMessagesManagement`
- 分支：`harness/bootstrap`，基线提交 `8a51aac`，未 push

## 2. 命令与退出码

| 命令 | 退出码 | 结果 |
|---|---|---|
| `python .harness/scripts/check_qa_core.py --min-line-coverage 80` | 0 | 8/8 项通过 |
| `python -m unittest discover -s tests -p "test_qa_*.py"` | 0 | 79 项 OK（原 41 + 2026-12-07 新增 `test_qa_feedback.py` 13 + 2026-12-09 新增 QA-02 两套件 25） |
| `python -m unittest discover -s tests -p "test_*.py"` | 0 | 197 项 OK（含 IM-02 / IM-05 / IM-06 / QA-02 既有用例） |
| `python -m unittest discover -s .harness/scripts -p "test_*.py"` | 0 | 33 项 OK |
| `python .harness/scripts/harness.py validate` | 0 | 结构校验通过 |
| `python .harness/scripts/harness.py scan-secrets` | 0 | 密钥扫描通过 |
| `python .harness/scripts/harness.py ci` | 0 | CI Harness 校验通过 |
| `python .harness/scripts/harness.py pre-commit` | 0 | pre-commit Harness 校验通过 |

## 3. 用例数与阈值

- QA 独立用例数：**79**（5 个测试文件，`assertRaises` 28 处，阈值 ≥8 处）。2026-12-09 复核：QA-02 新增的两个套件（25 项）同样匹配 `test_qa_*.py`，因此计入本数；它们测的是 `connectors/` 与 `src/runtime/`，不改变 `src/core` 的覆盖率分母。
- 行覆盖率：**93.2%**，阈值 `min-line-coverage 80`（数值直接写在验证命令中）。分母为 `src/core/*.py` 的 385 个可执行行，命中 359 行；统计只运行 `test_qa_*.py`，不拿既有用例凑数。2026-12-07 复核：IM-06 新增 `src/core/feedback.py`（134 行）进入分母后覆盖率一度降为 62.1%，由新增的 `tests/test_qa_feedback.py` 13 项独立用例覆盖恢复，阈值未改、未删除任何用例。
- 核心模块被测引用 6/6；场景覆盖 6/6（格式映射、幂等去重、状态机流转、解析失败、发送失败、死信与重试）；故障注入 5/5（duplicate、VersionConflict、parse_failed、send_failed、retry_send）；无 skip 与未完成标记，ast 解析 2/2。

## 4. 证据路径

- 阈值判定器：`.harness/scripts/check_qa_core.py`
- QA 独立用例：`tests/test_qa_core_boundaries.py`、`tests/test_qa_core_faults.py`、`tests/test_qa_feedback.py`、`tests/test_qa_platform_faults.py`、`tests/test_qa_auth_boundaries.py`（后两个属 QA-02，报告见 `exception-boundary-report.md`）
- 本报告：`docs/testing/core-unit-report.md`
- 任务证据：`.harness/evidence/QA-01/result.json`（由 `verify QA-01` 生成，含命令摘要、退出码与文件 SHA-256）
- 状态指针：`.harness/feature_list.json` 中 QA-01 的 `last_verification`

## 5. 边界

- 本轮只做单元测试与代码内故障注入：重复事件、解析失败、版本冲突、发送失败、重试耗尽、空回复、未知路由、重复回复请求。
- 未连接真实平台、未启动 API 服务、未做浏览器联调或登录实测；覆盖率反映 QA 用例对 `src/core` 可执行行的命中，不代表集成或端到端覆盖。
- 发现的产品缺陷应报告对应 Dev 修复，QA 不改产品代码、不删除失败用例、不降低阈值。
