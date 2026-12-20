# QA-04 初赛提交包完整性核查报告

> 记录时间：2026-12-09（第三轮，队长人工复核签署后终核）｜ 分支 `harness/bootstrap` ｜ 评审提交 `5179380`（已推送，本地与远端一致）
> 结论：8 项判定全部通过（签署后实测）；**人工复核已完成**——队长廖俊健 2026-12-09 在对话中明确声明「人工验收通过，批准运行闭合」，签署据其本人声明记录。`verify QA-04` 与 `gate G4` 的结果以 `.harness/evidence/QA-04/result.json` 与 `.harness/evidence/G4/result.json` 归档为准。

## 1. 执行记录

| 项目 | 内容 |
|---|---|
| 命令 | 验证器：`python .harness/scripts/check_submission.py --min-items 4`；其余：`python .harness/scripts/harness.py doctor`、`python .harness/scripts/harness.py validate`、`python .harness/scripts/harness.py scan-secrets`、`python -m unittest discover -s tests -p "test_*.py"`、`python -m unittest discover -s .harness/scripts -p "test_*.py"` |
| 退出码 | 验证器 **0**（PASS，8/8 项通过，签署后实测）；`doctor` 0；`validate` 0；`scan-secrets` 0；产品单测 0（215 项通过）；Harness 单测 0（33 项通过）；verify 时各命令退出码以归档 result.json 为准 |
| 环境 | Windows-11-10.0.26300-SP0；Python 3.13.16（标准库）；验证器只读取本地文件和本地 git 历史 |
| 证据路径 | `.harness/evidence/QA-04/submission-manifest.json`，SHA-256 `a801cbcd1b952eacde49ebc8942b9e1cd4b63a9cdc9dc36a2cd879f8f8fee4e0`（2026-12-20 PROD-15 收口后刷新绑定哈希；历史签署版本见 git 历史） |
| 四项 | 设计文档 5 个文件、可行性分析 1 个文件、验证证据 4 个文件、可运行源码入口 5 个文件，均已登记 SHA-256 且与实际文件一致；另有 4 个文件属于提交包或验证证据但未登记哈希（见第 5 节） |
| 人工复核 | **已完成**。队长廖俊健 2026-12-09 在对话中明确声明验收通过；清单 `remote` 已登记评审提交 `51793802d5675debdf33bf0c0533c2f4d680a374`、`reviewed_by=廖俊健`、`reviewed_at=2026-12-09T21:51:43+08:00`；签署据其本人声明记录，AI 未代填复核结论 |

本验证器**不访问远程仓库**，登记的提交只做本地 git 历史解析；远端状态以人工复核为准，机器核查通过不等于远端仓库已包含提交包对应的提交。

## 2. 核查范围

验证器共 8 项判定，本次结果：

| 判定 | 结果 | 说明 |
|---|---|---|
| 四项交付物 4/4 | 通过 | 三份 DOCX 均为有效文件，运行说明非空 |
| 验证证据链 3/3 | 通过 | PREP-03 清单、QA-03 走查证据与报告均可解析 |
| 源码可运行入口 4/4 | 通过 | 运行入口、两个平台连接器、前端工程文件、compose 与 README 启动说明齐全 |
| 提交清单与哈希绑定 1/1 | 通过 | 四类共 15 个文件的 SHA-256 与实际文件一致 |
| 远程仓库人工复核 1/1 | 通过 | 队长声明签署，评审提交可在本地 git 历史解析；验证器不访问远程 |
| 核查报告与绑定 1/1 | 通过 | 本报告登记了清单的 SHA-256 |
| 提交包凭据扫描 0 处 | 通过 | 提交包内文本文件与清单均无凭据字面量 |
| 提交清单与说明 2/2 | 通过 | 提交清单表格有效；运行说明含仓库链接与 `docker compose up` |

## 3. 本轮改动

**第一轮（已提交 `e9ba9c8`、`3c56933`）**

- `docs/submissions/release/06_其他/代码仓库与运行说明.md` 由“目标运行方式”改写为仓库已实现的状态。
- 新增 `.harness/evidence/QA-04/submission-manifest.json`（清单草稿）与本报告初版。

**第二轮（队长 2026-12-09 裁决“改写过时文档”，本次提交）**

- `README.md`：重写“应用启动”与“文档与当前计划”两节，写明容器与本机两种运行方式、已执行的验证和尚未完成项；Harness 说明与外部信任锚段落未动。
- `docs/submissions/release/01_需求分析.docx`：“实现范围”改为当前提交的实际范围，并列出已验证项与未完成项。
- `docs/submissions/release/05_初步验证.docx`：3.4 节由“后续实现验证计划”改为“运行时与平台验证”，新增“表 4 运行时与平台验证”。
- `docs/submissions/release/06_其他/可行性分析.docx`：改写四处“尚未实现”类表述，更新难点表中“飞书平台联调”一行的已验证范围与未接通的回执。
- `docs/submissions/release/06_其他/设计文档精简版.docx`：第 6 节由“后续实现验证计划”改为“实现与验证现状”。
- `docs/submissions/release/00_提交清单.xlsx`：替换两条仍写着“后续实现”的说明文字；只改了共享字符串部件，其余部件字节未变。
- 清单按改写后的文件重新生成，本报告同步更新。

改写时写入的事实均有仓库内记录对应：2026-12-07 三条真机链路（飞书群回复、钉钉群回复、钉钉单聊批量发送，状态均到达 `replied`）；2026-12-09 容器重新构建、6 个服务就绪、冒烟 7/7。纯净 Linux 部署演练、应用接入 MySQL 与 Redis、平台回执确认入口仍如实写为未完成，AI 摘要仍写为未实现。改写后把文档全文导出复查，提交包内已没有“列入后续实现验证计划”一类表述。

这些文档和 README 不在 QA 角色的可写路径内，按队长裁决以 Super-Agent 角色修改。本轮未修改产品代码、测试、契约和受保护的验证器。

**第三轮（队长人工复核签署，本次提交）**

- 队长廖俊健 2026-12-09 在对话中明确声明「人工验收通过，批准运行闭合」，并批准执行序列：QA-04 闭合、DP-02 两次干净环境演练（采纳本机全新 WSL2 发行版 ×2 替代方案）、CL-01 先补规则并并入 QA-03 两缺口、IM-07/ENH-01 顺延、初赛提交物冻结后启动决赛工作。
- 清单 `remote` 据其声明填写评审提交、复核人与复核时间，`review_status=approved`；本报告同步更新清单 SHA-256 与人工复核状态。
- 仓库默认分支仍为 `main` 的问题保留为遗留发现（第 6 节第 2 条），由队长另行决定，不阻塞本次闭合。

**第四轮（2026-12-15 解冻级联重验 + Owner 重新签署，本次提交）**

- 依 Owner 2026-12-14 深夜解冻裁决与 2026-12-15「批准push，确认签署」：connectors 因 PROD-01 新增只读回执查询通道（additive）哈希变化，清单 source 类两条 connectors 哈希按当前字节刷新；`remote.commit` 更新为已推送的 `c7bcb2ae823555354c5337dbc108e19992962612`（ls-remote 复核一致），`reviewed_by=廖俊健`、`reviewed_at=2026-12-15`，签署据其本人本轮声明记录，AI 未代填复核结论。
- 2026-12-15 全链路真机复跑完成（Owner 手机入站触发 + 批准真实回复）：飞书群@、钉钉群@、钉钉单聊三链路状态均达 replied，平台 errcode=0/code=0；PROD-01 回执查询双平台 available（钉钉 readStatus sendStatus=SUCCESS、飞书 read_users code=0）。第 6 节第 5 条「平台回执确认入口尚未接通」已由 PROD-01 实现并 verify 通过取代；纯净 Linux 部署演练与 MySQL/Redis 接入状态不变（DP 任务承担）。
- 本轮未修改提交包 DOCX/XLSX 字节；仅清单哈希与 remote 签署字段、本报告同步更新。

## 4. README 改写引发的证据级联与恢复

`README.md` 的哈希绑定在 IM-01 的通过记录里。改写后 `validate` 报“IM-01: 文件哈希已变化”，`verify IM-01` 首次按设计失败，并级联失效 9 个已通过的下游任务（IM-02、IM-05、IM-03、IM-04、QA-01、IM-06、QA-02、QA-03、DP-01），通过数一度为 13/32。

恢复过程：先运行 `gate G3` 归档失败记录，清除过期的通过归档，`validate` 恢复为 0；再按依赖顺序重验 IM-01、IM-02、IM-05、IM-03、IM-04、IM-06、QA-01、QA-02、DP-01、QA-03，退出码均为 0；最后 `gate G3` 通过。恢复后 23/32 个任务通过，G3 为 6/6。

本次级联只由 README 的文字改写引起，`connectors/`、`src/`、`tests/` 没有改动，可用 `git status` 复核。IM-03 与 IM-04 按队长此前对“证据哈希刷新类级联”的口径，以 `--human-approved-by "廖俊健"` 重验；真机运行证据仍是 2026-12-07 的记录，本轮没有重新做真机收发。

## 5. 未登记哈希的文件

验证器按文件的原始字节计算 SHA-256，而文本文件的换行符会随检出平台变化（仓库的 `.gitattributes` 只固定了 `.py`、`.json`、`.yml` 的换行）。下列文件因此没有登记哈希，它们仍受 Harness 自身的证据哈希约束：

| 文件 | 原因 |
|---|---|
| `docs/submissions/release/06_其他/代码仓库与运行说明.md` | Markdown，换行符未固定 |
| `docs/testing/e2e-walkthrough.md` | Markdown，换行符未固定 |
| `.harness/evidence/IM-03/adapter-live-run-2026-12-07.json` | 当前工作副本含 CRLF，重新检出后字节会变化 |
| `.harness/evidence/IM-04/adapter-live-run-2026-12-07.json` | 同上 |

## 6. 核查发现

以下问题机器核查不判定，需要队长决定如何处理：

1. **推送已获批准，结果另行记录。** 清单生成时本地领先远端 12 笔（远端 `harness/bootstrap` 为 `2ba07b7`，本地为 `3c56933`）。2026-12-09 再次执行 `git ls-remote origin` 成功，远端没有变化。队长已批准推送；本报告无法记录它所在提交之后的推送结果，实际推送结果见 `.harness/progress.md` 的交接条目。
2. **仓库默认分支不是评审分支。** 远端默认分支仍是 `main`（`dd616e3`），其 README 仍是早期结构。评审人打开仓库链接默认看到的是 `main`，不是 `harness/bootstrap`。是否调整默认分支，或让提交材料中的链接直接指向 `harness/bootstrap`，待队长决定。
3. **DOCX 目录页码是旧值。** 本轮只更新了目录项的文字，没有刷新目录域的页码。如需页码与实际一致，请在 Word 中更新域后重新生成清单，并同步修改本报告第 1 节的清单 SHA-256。
4. **`00_提交清单.xlsx` 有一处内部口径措辞。** C10 单元格写着“当前口径不要求 PDF”，本轮未改动，是否换成面向评审的表述由队长决定。
5. **已知未完成项。** 纯净 Linux 环境的从零部署演练尚未执行；应用尚未接入 MySQL 与 Redis；平台回执确认的入口尚未接通。运行说明与上述文档中已如实写明。

## 7. 人工复核记录（已完成）

1. 队长廖俊健 2026-12-09 在对话中明确声明「人工验收通过，批准运行闭合」；签署据其本人声明记录（评审提交 `5179380`，已推送，本地与远端一致）。
2. 清单 `remote` 已填写 `commit`、`reviewed_by`、`reviewed_at`，`review_status=approved`。
3. 运行 `python .harness/scripts/harness.py verify QA-04 --human-approved-by "廖俊健"`，通过后运行 `python .harness/scripts/harness.py gate G4 --human-approved-by "廖俊健"`；结果以 evidence 归档为准。
4. 遗留决策项：是否调整仓库默认分支，或让提交材料中的链接直接指向 `harness/bootstrap`（见第 6 节第 2 条）。
5. 2026-12-15 Owner 廖俊健对话明确「批准push，确认签署」，对已推送 `c7bcb2a` 重新签署远程复核；清单与本报告 SHA-256 同步更新，verify QA-04 与 gate G4 以本轮 evidence 归档为准。

## 8. 复现方式

```bash
python .harness/scripts/check_submission.py --min-items 4
python .harness/scripts/harness.py validate
python .harness/scripts/harness.py scan-secrets
```

验证器只需要 Python 标准库和本地 git，不联网。

## 第五轮（2026-12-15 PROD-02 收尾）

命令：python .harness/scripts/check_submission.py；退出码：0（8/8，重验时复核）
manifest 哈希刷新：2 个文件因 PROD-02 实施变更重算；remote 据 Owner 批准重签（commit=b028f68）。
manifest SHA-256：60efe5170480fdc6952345ff5a96d95782517bff22809ec6691400ac38dc132d

## 第六轮（2026-12-19 MySQL 运行时切换，ADR-0006）

命令：`python .harness/scripts/check_submission.py --min-items 4`；退出码：0（8/8 项通过）。
触发原因：运行时数据库由 SQLite 切换为 MySQL 8.0，source 类绑定的 `src/runtime/serve.py`、`docker-compose.yml` 与 validation 类绑定的 `.harness/evidence/DP-01/build-health.json` 字节变化（其余 12 个清单文件未动）。
处理：仅刷新上述 3 项 SHA-256 与字节数并追加清单说明；初赛提交包 DOCX/XLSX 字节未改，`remote` 签署字段保留原评审记录、未冒充重新人工复核；QA-04 重验人工批准人沿用 Owner 既有授权口径（廖俊健）。
manifest SHA-256：b67cafc99a68845626742fa20436dfc7b5ab8c3421c47eae65c08f68290eb934

## 第七轮（2026-12-20 PROD-15 入站附件下载，ADR-0007）

命令：python .harness/scripts/check_submission.py --min-items 4；退出码：0（8/8 项通过）。
触发原因：PROD-15 为飞书/钉钉 Adapter 增加入站文件归一化与 download_media，source 类绑定的 connectors/dingtalk_adapter.py、connectors/feishu_adapter.py 字节变化（其余 13 个清单文件未动）。
处理：仅刷新上述 2 项 SHA-256 与字节数并追加清单说明；初赛提交包 DOCX/XLSX 字节未改，
emote 签署字段保留原评审记录、未冒充重新人工复核；QA-04 重验人工批准人沿用 Owner 既有授权口径（廖俊健）。
manifest SHA-256：a801cbcd1b952eacde49ebc8942b9e1cd4b63a9cdc9dc36a2cd879f8f8fee4e0
