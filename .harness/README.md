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

```bash
python .harness/scripts/harness.py doctor
python .harness/scripts/harness.py status
# 完成一个已解锁任务后
python .harness/scripts/harness.py report path/to/report.json
python .harness/scripts/harness.py verify TASK_ID
python .harness/scripts/harness.py gate GX
```

本地 `ci` 与 GitHub Actions 使用同一命令。其他 CI 只需安装 Python 3.10+，依次运行单元测试和 `python .harness/scripts/harness.py ci`。GitHub Actions 额外运行 `history <BASE> HEAD` 校验提交历史中的状态跃迁；本地提交后可执行 `python .harness/scripts/harness.py history HEAD^ HEAD`。在 GitHub Actions 手动执行门禁后，下载 `gate-evidence-*` artifact 并将真实结果随后续提交归档，避免批准记录只存在于临时 runner。

连通截图归档后，必须把哈希写入 `.harness/evidence/PREP-03/manifest.json`；跨平台计算方式：

```bash
# Linux / macOS / Git Bash
sha256sum path/to/evidence.png

# Windows PowerShell
(Get-FileHash path/to/evidence.png -Algorithm SHA256).Hash.ToLowerInvariant()
```

## 当前状态导航（数字会过期）

Harness 建立不等于产品阶段完成。历史起点为 2026-11-13 的 0/33；之后 DS-07 删除、G5/G6/G7 任务新增，当前任务总数 38。**截至 2026-12-17**：`python .harness/scripts/harness.py status` 显示 **35/38** 通过，G0–G4 与 G7 全闭、G5=4/5（必需任务全过，仅可选 IM-07 待验）、G6=2/4（CL-02 录屏、CL-04 答辩待人工完成）；`gate_state.json` 记录 G0–G5 与 G7 的通过归档（G6 尚无通过归档）。**本段只是导航**：唯一任务状态见 `feature_list.json` 与实时 `status`，唯一验收结论见验证命令与 `evidence/`，交接见 `progress.md`，项目背景快照见根目录 `PROJECT_CONTEXT.md` §7。
