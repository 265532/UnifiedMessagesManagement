# Harness 进度与交接

> 本文件只记录导航信息。唯一任务状态见 `feature_list.json`；唯一验收结论见验证命令与 evidence。

## 当前交接（2026-11-22）

### 2026-11-22 未跟踪文件整理

- 未跟踪项共 5 类：`.workbuddy/`（2 份本地记忆）、`demo/统一消息管理_初赛提交/.workbuddy/`（1 份本地记忆）、`docs/submissions/release/site/`（WPS ribbon 缓存 PNG）、`output/p0-fix/backup/`（21 个修复前备份，1.9 MB）、最终提交 ZIP（1.7 MB）。
- 处理：前四类写入 `.gitignore`，保留在磁盘但不入库；最终 ZIP 作为交付物入库。已复核 ZIP SHA-256 `5fd61d2f4903f42505ece4a05eb108268beacd26c7c5b5363ee4595a5795d8c1` 与交接一致，内容为 9 个正式文件 + `06_其他/` 目录项。
- `harness pre-commit` 通过；本地提交 `f1de8a5`。未 push、未发布；未改 `passes`、未生成 harness 证据；`status` 仍为 0/33。
- 唯一推荐下一动作不变：人工在 Word/WPS 复核真实分页、目录页码与图片呈现，从非作者环境验证 AI 链接与仓库可访问性，核对官方入口规则后由人工上传 ZIP。

### 2026-11-21 提交包 P0 修复与归档（保留备查）

- 本轮补充（同日第四批）：按审查报告 P0 口径完成提交物修复。7 份 Word 已从统一 HTML 源稿重建；`00_提交清单.xlsx`、源稿、元数据、审查报告、发布清单和交接记录已同步。
- P0-01～P0-03：一级标题宋体小四加粗、二级标题/三级标题/正文宋体五号、1.5 倍行距；删除全部封面状态行；01～05 统一使用可点击 AI 专项对话链接并保留可复制 URL。
- P0-04：采用“验证清单契约化”方案，05 验证范围收敛为 4 项与设计工件一致的已验证内容；新增实际命令日志、日志图和 8 张原型截图拼版；运行时平台联调移至 3.4 后续实现验证计划。
- P0-05：按要求忽略，以重建后的 05 成品为准；P0-06：项目基线统一改为不要求 PDF，不生成 PDF 占位或虚构页数。
- 其他同步：删除第三人称叙述与“提交源稿/状态”口径，接口示例改为中性测试账号；`output/validate_openapi_examples.py` 改为相对仓库路径；`release-manifest.md` 已按当前磁盘 9 个文件重算 SHA-256。
- 本轮补充（同日第五批）：已生成最终 ZIP `初赛提交资料_报名序号47.zip`；根目录仅含 `release-manifest.md` 列出的 9 个正式文件及 `06_其他/` 目录项，排除 WPS 缓存、审查报告、源稿、脚本、备份、临时文件和 PDF。ZIP 回读哈希全部一致，SHA-256 `5fd61d2f4903f42505ece4a05eb108268beacd26c7c5b5363ee4595a5795d8c1`。
- 唯一推荐下一动作：人工在 Word/WPS 复核真实分页、目录页码与图片呈现，并从非作者环境验证 AI 链接和仓库可访问性，最后按官方入口规则上传该 ZIP。
- Git：本轮主要修复以本地提交 `42b6a9e` 归档，交接哈希记录提交 `b62f1f0`；ZIP 与交接补充未 push、未发布。
- 未做：不改 `feature_list.json` 的 `passes`，不运行 `verify`，不 push，不生成 harness 证据。

### 2026-11-21 第三批（提交前全面审查，保留备查）

- 完成初赛提交物提交前全面审查，新增 `docs/submissions/review/pre-submission-comprehensive-audit-2026-11-21.md`；该报告第 0 节记录 P0 修复结果，后文保留为历史审查依据。
- 两个独立 Explore 子任务曾因 429 频率限制失败，报告未引用其结果。

### 2026-11-21 第二批（钉钉证据补充，保留备查）

- 本轮补充（同日第二批）：按用户指令把钉钉平台侧验证补入 `05_初步验证.docx` 3.4 节与表 1 第 4/5/6 项。证据来自 `main` 分支独立可运行原型 demo（Flask+SQLite、UMM_MODE=mock），与本设计文档技术选型不是同一套实现；按 A 真实平台实测 / B 仅单测覆盖 / C 未验证三层如实分层，明确平台回执、HTTP 回调联调、飞书接收方向仍未验证，不写成统一 Web 产品闭环验证通过。
- 归档证据：`assets/validation/evidence-05-dingtalk-{group-01,stream-02}.png`（真实姓名/群名/会话 ID/内部聊天/头像已脱敏）、`evidence-05-dingtalk-verification.txt`（口径、分层、可复跑命令与退出码）。本会话实跑 demo 单测 `python -m unittest discover -s tests -v` → 40 tests OK、退出码 0；未配置真实凭证、未连接平台，不作为连通证据。
- 同步：`source/05-preliminary-validation.md`、`output/submission-05/stage2/` 中间件、`open-issues` OI-01、`final-acceptance-report`、`security-redaction-report`、`release-manifest`（7 项哈希按当前磁盘文件全部重算并逐项复核一致）。脚本在 `output/fig-fix/{redact_dingtalk,patch_05_dingtalk,sync_05_sources,sync_05_reports,finalize_05}.py`。
- 注意：`01`～`05` 五份 Word 曾被 Word/WPS 打开重存，正文与目录 `PAGEREF` 结果未变，仅 OOXML 序列化属性变化，故清单哈希已全部重算。补充版 docx 采用底层 OOXML 最小改动，仅替换 3.4 段落与表格单元格，目录域结果 `1,1,2,2,3,4,5,5,6` 完整保留。
- 唯一推荐下一动作：由人工在 Word/WPS 逐页复核脱敏截图与目录页码，并接入平台回执/状态订阅、打通飞书接收方向后，再按 `review/final-acceptance-report.md` 复核；其余待办（PDF 导出、实测页数、AI 链接、产品源码）不变。
- 本轮完成（同日第一批）：按用户指令修复初赛提交资料的图片布局问题，共 6 张源图 / 8 处 docx 内嵌插图（遮挡框、连线穿字、双线、标签竖排）。修复方式、验证证据与 SHA-256 见 `docs/submissions/review/layout-format-audit.md` 第 6 节；生成源补入 `output/fig-fix/`。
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
