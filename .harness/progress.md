# Harness 进度与交接

> 本文件只记录导航信息。唯一任务状态见 `feature_list.json`；唯一验收结论见验证命令与 evidence。

## 当前交接（2026-11-26 核对）

- 当前分支：`harness/bootstrap`。2026-11-26 10:40 核对：`0e22040` 及更早提交均已推送到 `origin/harness/bootstrap`；本地另有 `1194d96`（删 DS-07 / 取消 PDF）、`b39696c`（PREP-03 归档与 G0 转正）两笔**未推送，ahead 2**。11-23 记录中"提交均未推送"的说法已过时。未经用户明确批准不 push。
- 本轮完成：**G1、G2 门禁转正**。PREP-01（廖俊健人工批准，报名 47、赛题 A）、PREP-02（新增 `docs/accounts/checklist.md`）、RA-01~04（需求文档既有内容）、DS-01~06（含三个补齐：schema `msg_type` 别名说明、data-model 索引章节、新增 `docs/design/ui-prototype.md`）共 12 个任务 verify 通过；`gate G1`、`gate G2` 通过并归档。状态 12/32，G0=2/3、G1=4/4、G2=6/6。
- 提交：`31244e3`（验收前置文档）、`f7baea8`（Harness 验证与门禁状态）、`0e22040`（纠正过时交接，已推送）、`1194d96`（范围裁剪）、`b39696c`（PREP-03 / G0），后两笔未推送。
- **2026-11-26 用户裁决的范围变更**：删除 `DS-07`（初赛设计文档精简版），不再要求 PDF 成品与 ≤10 页实测；G4 必需任务从 5 项减为 4 项，QA-04 依赖同步移除 DS-07，任务总数 33→32。此变更来自用户明确指令，属范围裁剪；已删除任务不计为通过，也没有制造任何 `false→true` 状态变化。此项与 AGENTS.md 第 42 条"不得删除任务来取得通过"不冲突：删除理由是"不用 PDF"，不是为了让门禁假通过。
- 2026-11-26 核对：`0eae67f` 已把 `layout-format-audit.md` 的修改与 `review/assets/` 提交并推送；当前工作区仅剩 `.workbuddy/` 未跟踪（会话记忆，不入库）。
- **PREP-03 与 G0 已通过（2026-11-26）**：状态 **13/32**，G0=3/3、G1=4/4、G2=6/6。用户明确指令"直接归档，过了 PREP-03"，批准人廖俊健。证据取自 `main` 分支 `demo/统一消息管理_初赛提交/docs/assets/verify/` 的两张 2026-11-17 真实钉钉截图：`dingtalk-receive-2026-11-17.png`（Web 界面消息入库展示，**非平台侧 @机器人回调截图**）与 `dingtalk-send-2026-11-17.png`（钉钉群内机器人 webhook 推送，含"演示回复"）。已算 SHA-256、写 `.harness/evidence/PREP-03/manifest.json`、`connectivity` 预检通过、`verify PREP-03` 与 `gate G0` 均通过。
- **证据局限（如实记录）**：接收侧是应用侧 Web 界面而非平台侧入站回调，发送侧含"演示回复"字样，群成员头像与会话 ID 可见（未完全脱敏）。飞书截图仅有出站 webhook 推送、无入站成对证据，manifest 中如实记为未通过。此归档基于用户明确指令与人工批准，不改变证据本身的语义边界；不得在对外材料中把它表述为"完整的平台侧真实收发闭环验证"。
- 事实更正：11-23 记录"仓库无 demo"是不完整的——`demo/` 在 `main`/`origin/main` 分支（42 个文件），当前 `harness/bootstrap` 分支从未包含它。用户后来解除"忽略 demo"禁令，授权核查其中验证图。
- **IM-01 验证规则已补齐（2026-11-26）**：依 AGENTS.md 第 4 节第 38 条，由 Arch/Super 按 ADR-0001 技术栈定义并**单独提交**验证规则；未写任何产品实现，未改 `passes`、DoD、依赖、负责人。`verification.ready=false→true`，状态仍 **13/32**，IM-01 由 `[needs-verification]` 变为 `[ready]`，`passes=false` 不变；**未运行 `verify IM-01`**（脚手架尚不存在，避免生成无意义失败记录）。
- 新增治理层验证器 `.harness/scripts/check_scaffold.py`（受保护路径、仅标准库、跨平台、`--root` 可自测），把阈值变成可执行判定：①必需脚手架文件 8/8 ②Compose 服务 6/6（web/api/worker/mysql/redis/nginx）③入库 `.env` 类文件 0 个 ④`.env.example` 非空赋值 0 个（仅允许 `TOKEN_REFRESH_SKEW_SECONDS`、`SESSION_IDLE_MINUTES` 两个非敏感默认值）⑤源码硬编码凭据 0 处 ⑥lint 接线 4/4 ⑦分支规范 2/2 ⑧README 一键启动说明 1/1。
- IM-01 规则含 9 项 `files` 证据（含验证器自身；改动阈值会造成哈希变化，被 `ci` 判定需重新 verify）与 4 条 `commands`：`harness.py ci`、`check_scaffold.py`、Harness 27 项单测、`docker compose config --quiet`。
- 判定力实测：当前仓库 **4/8 FAIL**（脚手架未实现，退出码 1）；临时完整夹具 **8/8 PASS**（退出码 0）；注入一处硬编码凭据后 **7/8 FAIL** 并精确命中 `src/main.py:3`。`scan-secrets` 对新脚本无误报。
- **两处待 Super Agent / Owner 裁决（不得自行选择，AGENTS.md 第 2、5 条）**：
  1. `roles.json` 中 Dev-Core 仅可写 `src/`、`tests/`、`scripts/`、`.harness/evidence/IM-`；而规则要求的 `docker-compose.yml`、`pyproject.toml`、`README.md`（仓库根）、`web/package.json`（Dev-FE）、`.github/workflows/*.yml`（DevOps）均越界。按第 57 条须先由 Super Agent 调整任务或授权范围，Dev-Core 不得静默扩大权限。CI lint 步骤可新建 `.github/workflows/lint.yml`，无需改受保护的 `harness.yml`。
  2. DoD 写"lint 与 Harness CI 通过"，但 AGENTS.md 第 9 节要求 `verification.commands` 不依赖需额外安装第三方的命令，因此未把 `ruff` / `npm run lint` 写入 commands；验证器只判定 lint 已接线（配置 + 脚本 + CI 步骤 4/4），**lint 实际跑绿由 CI 必需检查承担**。此取舍不得表述为"lint 已通过"，需 Owner 确认是否为 lint 执行结果另立证据口径。
- 本轮改动落在受保护路径 `.harness/feature_list.json`、`.harness/scripts/`（见 `project.json.policy.protected_paths`）。本地提交不等于外部信任锚，合并 `main` 时须 CODEOWNERS Owner 审查与必需 CI 状态检查。
- **唯一推荐下一动作**：先由 Super Agent 裁决上述写路径与 lint 证据口径；裁决后 Dev-Core 再按已冻结的 8 项阈值实现 IM-01 脚手架，随后运行 `verify IM-01`。在此之前不得开工实现，也不得把 `[ready]` 说成任务已通过。
- 禁止：以静态原型、模拟数据或任何非平台侧真实交互的产物充当 PREP-03 证据；不得将本次归档的证据局限隐去后对外声称完整闭环已验证。
- 已核查替代路径：技能市场无"平台真实收发"技能；连接器候选中虽有钉钉/飞书官方 CLI，但当前账号仅绑定 GitHub；且 `connectivity` 校验强制要求真实文件 + SHA-256 + 真人 `confirmed_by`，因此 PREP-03 无法由 Agent 跳过或用人工以外方式完成。

## 历史摘要

### 2026-11-20 · 初赛资料基线与推送阻塞

- 当前分支：`harness/bootstrap`。
- 本轮完成：按用户确认的方案 A 整理初赛资料设计基线，生成 `docs/submissions/release/` 下 00～06 可编辑成品、契约与静态原型证据；全过程未读取 `demo`。
- 真实校验：消息 Schema、OpenAPI 解析及 4 个响应示例一致性校验通过；7 份 Word 转换/页面要素/目录校验通过；`00_提交清单.xlsx` 与发布文件逐项对应。
- 实测基线：`doctor`、`validate` 通过；`status` 仍为 **0/33 个任务通过**，所有质量门均未通过。提交资料整理不等于产品实现或 Harness 验收。
- 关键缺口：两份 PDF 成品未导出、AI 链接仍为占位、钉钉真实证据待归档、飞书未接通、统一 Web 产品源码与干净 checkout 运行记录暂缺。
- 唯一推荐下一动作：由人工在 Word/WPS 中导出两份 PDF、实测精简设计页数并替换 AI 对话链接；随后补齐平台/产品真实验证，再按 `review/final-acceptance-report.md` 复核。任何远程 push、发布或官方提交均须人工明确批准。
- 禁止：把静态原型、契约解析或 Harness 自检写成产品闭环验证通过；不得为 `page-budget` 虚构实测页数。
- Git 同步（2026-11-20 晚）：初赛资料本地提交 `656315b`（82 个文件），交接记录提交 `e10e72c`；两条均待推送。pre-commit 27 项测试与空白检查通过。用户明确批准后，`git push origin harness/bootstrap` 与 `git ls-remote` 多轮尝试全部失败（curl 55、SSL EOF、HTTP2 framing、502）。诊断结论：故障在本机网络层，与仓库和 Git 配置无关——环境变量代理 `127.0.0.1:11571` 返回 502，Git 配置的代理 `127.0.0.1:10090` 无法连接，绕过代理直连 github.com 超时；切换 HTTP/1.1 仍失败。已按协议停止重试。下一动作：先由人工修复网络或代理（两个代理端口需核实哪个有效），确认 `curl https://github.com` 能返回 HTTP 200 后，再用 `git ls-remote` 核对远端指向并重试 push，避免重复推送。

### 2026-11-13 · Harness bootstrap

- 新增仓库内角色、任务、门禁、报告 Schema、DSH 适配和本地/CI 验证入口。
- 原 `docs/index.md` 保留为管理基线；执行日期以 `execution-plan.json` 为准。
- 修正原依赖中 IM-03 → IM-04 的非必要串行；两者在核心与账号条件满足后可并行。
- 原 Phase 5 重复任务编号 `IM-07*` 规范为 `ENH-01`。
- 加入独立任务/门禁证据、SHA-256 指针、Git 历史状态锚点与 CODEOWNERS 外部信任边界。

## 会话结束检查单

1. 工作区只包含本任务相关改动，失败证据未删除。
2. 已运行必要验证，命令与退出码已写入报告。
3. 若任务通过，必须能看到对应 `last_verification`；否则不得声称完成。
4. 更新本文件的“当前交接”，写清唯一下一动作与阻塞。
5. 提交 Git；提交哈希写入会话交接模板或 Agent 报告。
