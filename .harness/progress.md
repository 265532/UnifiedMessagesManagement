# Harness 进度与交接

> 本文件只记录导航信息。唯一任务状态见 `feature_list.json`；唯一验收结论见验证命令与 evidence。

## 当前交接（2026-11-21）

- 本轮完成：按用户指令修复初赛提交资料的图片布局问题，共 6 张源图 / 8 处 docx 内嵌插图（遮挡框、连线穿字、双线、标签竖排）。修复方式、验证证据与 SHA-256 见 `docs/submissions/review/layout-format-audit.md` 第 6 节；生成源补入 `output/fig-fix/`。
- 验证：`python output/fig-fix/verify_fixes.py` 与 `python .harness/scripts/harness.py pre-commit` 均 exit 0；4 份 docx 的 `document.xml` 逐字节未变，图片显示尺寸/分页/目录域不受影响；`release-manifest.md` 的 4 行哈希已重算。
- 保持原状、需人工拍板：① 精简版「图 1 业务闭环」图文不符（需新绘闭环图，属内容创作）；② 契约校验日志图留白（属验证证据，重采样会改变证据呈现；等比放大预览已生成于临时目录、未落地）；③ 图片 100% 版心宽与图题 `keepNext=false`（需改 `document.xml`，会牵动分页）；④ 第 1 节其余文档结构/样式问题；⑤ 真实分页与页数仍须人工在 Word/WPS 实测。
- 唯一推荐下一动作：由用户确认上述 ①～③ 是否纳入下一轮修复；若确认，优先处理精简版闭环图（P1 且影响「是否讲清业务闭环」），再单独一批处理文档排版，避免分页变化反复。
- 禁止：把图片修复写成 Phase/质量门通过；`status` 仍为 0/33，本轮不改任何 `passes`、不生成 harness 证据；不得为 `page-budget` 虚构实测页数。
- Git：本轮本地提交 `4267c0a`（17 个文件：6 张源图、4 份 docx、2 份 review 报告、4 个 `output/fig-fix/` 脚本、progress）；未 push、未发布。远程仍需人工明确批准且先修复代理网络故障（见下方上一轮交接）。

### 上一轮交接（2026-11-20，保留备查）

- 当前分支：`harness/bootstrap`。
- 本轮完成：按用户确认的方案 A 整理初赛资料设计基线，生成 `docs/submissions/release/` 下 00～06 可编辑成品、契约与静态原型证据；全过程未读取 `demo`。
- 真实校验：消息 Schema、OpenAPI 解析及 4 个响应示例一致性校验通过；7 份 Word 转换/页面要素/目录校验通过；`00_提交清单.xlsx` 与发布文件逐项对应。
- 实测基线：`doctor`、`validate` 通过；`status` 仍为 **0/33 个任务通过**，所有质量门均未通过。提交资料整理不等于产品实现或 Harness 验收。
- 关键缺口：两份 PDF 成品未导出、AI 链接仍为占位、钉钉真实证据待归档、飞书未接通、统一 Web 产品源码与干净 checkout 运行记录暂缺。
- 唯一推荐下一动作：由人工在 Word/WPS 中导出两份 PDF、实测精简设计页数并替换 AI 对话链接；随后补齐平台/产品真实验证，再按 `review/final-acceptance-report.md` 复核。任何远程 push、发布或官方提交均须人工明确批准。
- 禁止：把静态原型、契约解析或 Harness 自检写成产品闭环验证通过；不得为 `page-budget` 虚构实测页数。
- Git 同步（2026-11-20 晚）：初赛资料本地提交 `656315b`（82 个文件），交接记录提交 `e10e72c`；两条均待推送。pre-commit 27 项测试与空白检查通过。用户明确批准后，`git push origin harness/bootstrap` 与 `git ls-remote` 多轮尝试全部失败（curl 55、SSL EOF、HTTP2 framing、502）。诊断结论：故障在本机网络层，与仓库和 Git 配置无关——环境变量代理 `127.0.0.1:11571` 返回 502，Git 配置的代理 `127.0.0.1:10090` 无法连接，绕过代理直连 github.com 超时；切换 HTTP/1.1 仍失败。已按协议停止重试。下一动作：先由人工修复网络或代理（两个代理端口需核实哪个有效），确认 `curl https://github.com` 能返回 HTTP 200 后，再用 `git ls-remote` 核对远端指向并重试 push，避免重复推送。

## 历史摘要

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
