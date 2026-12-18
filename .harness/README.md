# 项目 Harness

这是跨 AI 工具的执行层。先看根目录 `AGENTS.md`，设计理由见 `docs/harness-design.md`，DSH 映射见 `dsh/README.md`。

## 状态文件分工

| 文件 | 用途 | 是否可手工改 |
|---|---|---|
| `feature_list.json` | 任务、依赖、DoD、验证规则、通过状态 | 可维护任务和验证规则；**不得手工改 passes** |
| `gates.json` | G0–G7 必需任务与命令（G7 为产品化首批） | 仅经 Super Agent 审查 |
| `gate_state.json` | 每个门禁最新结果归档的 SHA-256 指针与结论 | 只能由 `gate` 命令更新 |
| `execution-plan.json` | 当前日期、范围与里程碑 | 变更须保留历史原因 |
| `roles.json` / `roles/` | 工具权限与 persona | 权限扩大须审批 |
| `evidence/` | 验证、截图、门禁结果、演练等证据 | 只允许追加真实证据；失败记录也提交保留 |
| `progress.md` | 会话交接导航 | 每会话更新，不能代替任务状态 |

## 最小闭环

运行环境：Python 3.12+ 且已安装 `deploy/requirements.txt`。`python .harness/scripts/harness.py doctor` 会检查解释器版本与关键运行依赖；Windows 上如果 PATH 的 `python` 不是 3.12，请先激活对应的虚拟环境或用该环境的解释器执行。

```bash
python .harness/scripts/harness.py doctor
python .harness/scripts/harness.py status
# 完成一个已解锁任务后
python .harness/scripts/harness.py report path/to/report.json
python .harness/scripts/harness.py verify TASK_ID
python .harness/scripts/harness.py gate GX
```

本地 `ci` 与 GitHub Actions 使用同一命令。其他 CI 需要 Python 3.12+、先安装 `python -m pip install -r deploy/requirements.txt`，再依次运行单元测试和 `python .harness/scripts/harness.py ci`。GitHub Actions 额外运行 `history <BASE> HEAD` 校验提交历史中的状态跃迁；本地提交后可执行 `python .harness/scripts/harness.py history HEAD^ HEAD`。在 GitHub Actions 手动执行门禁后，下载 `gate-evidence-*` artifact 并将真实结果随后续提交归档，避免批准记录只存在于临时 runner。

连通截图归档后，必须把哈希写入 `.harness/evidence/PREP-03/manifest.json`；跨平台计算方式：

```bash
# Linux / macOS / Git Bash
sha256sum path/to/evidence.png

# Windows PowerShell
(Get-FileHash path/to/evidence.png -Algorithm SHA256).Hash.ToLowerInvariant()
```

## 当前状态导航（数字会过期）

本段只是导航：**实时状态运行 `python .harness/scripts/harness.py status` 查看**，不在文档中维护通过数或门禁闭合快照。历史起点为 2026-11-13 的 0/33；之后 DS-07 删除、G5/G6/G7 任务新增，当前任务总数 38。唯一任务状态见 `feature_list.json` 与实时 `status`，唯一验收结论见验证命令与 `evidence/`；当前交接见 `progress.md`，历史交接归档在 `.harness/history/`，项目背景快照见根目录 `PROJECT_CONTEXT.md` §7。Harness 建立不等于产品阶段完成。
