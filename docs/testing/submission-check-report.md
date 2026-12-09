# QA-04 初赛提交包完整性核查报告

> 记录时间：2026-12-09 ｜ 分支 `harness/bootstrap` ｜ 核查基线提交 `f7bf083`
> 结论：机器可查的部分已完成并通过；**人工复核尚未完成**，远程仓库链接与提交历史待队长本人复核签署。QA-04 当前未通过。

## 1. 执行记录

| 项目 | 内容 |
|---|---|
| 命令 | 验证器：`python .harness/scripts/check_submission.py --min-items 4`；其余：`python .harness/scripts/harness.py validate`、`python .harness/scripts/harness.py scan-secrets`、`python -m unittest discover -s tests -p "test_*.py"`、`python -m unittest discover -s .harness/scripts -p "test_*.py"` |
| 退出码 | 验证器 **1**（FAIL，7/8 项通过，未通过项只有“远程仓库人工复核”）；`validate` 0；`scan-secrets` 0；产品单测 0（215 项通过）；Harness 单测 0（33 项通过） |
| 环境 | Windows-11-10.0.26300-SP0；Python 3.13.16（标准库）；验证器只读取本地文件和本地 git 历史 |
| 证据路径 | `.harness/evidence/QA-04/submission-manifest.json`，SHA-256 `230157cf3a5d2216887a5ad1ca3f028193e51880b4c4426af4482abd3d319394` |
| 四项 | 设计文档 5 个文件、可行性分析 1 个文件、验证证据 4 个文件、可运行源码入口 5 个文件，均已登记 SHA-256 且与实际文件一致；另有 4 个文件属于提交包或验证证据但未登记哈希（见第 4 节） |
| 人工复核 | **未完成**。清单 `remote` 中的 `commit`、`reviewed_by`、`reviewed_at` 为空，等待队长本人复核远端后填写 |

本验证器**不访问远程仓库**，登记的提交只做本地 git 历史解析；远端状态以人工复核为准，机器核查通过不等于远端仓库已包含提交包对应的提交。

## 2. 核查范围

验证器共 8 项判定，本次结果：

| 判定 | 结果 | 说明 |
|---|---|---|
| 四项交付物 4/4 | 通过 | 三份 DOCX 均为有效文件，运行说明非空 |
| 验证证据链 3/3 | 通过 | PREP-03 清单、QA-03 走查证据与报告均可解析 |
| 源码可运行入口 4/4 | 通过 | 运行入口、两个平台连接器、前端工程文件、compose 与 README 启动说明齐全 |
| 提交清单与哈希绑定 1/1 | 通过 | 四类共 15 个文件的 SHA-256 与实际文件一致 |
| 远程仓库人工复核 1/1 | **未通过** | 复核人与复核时间未签署，属待办，不是文件缺陷 |
| 核查报告与绑定 1/1 | 通过 | 本报告登记了清单的 SHA-256 |
| 提交包凭据扫描 0 处 | 通过 | 提交包内文本文件与清单均无凭据字面量 |
| 提交清单与说明 2/2 | 通过 | 提交清单表格有效；运行说明含仓库链接与 `docker compose up`，已无过时表述 |

## 3. 本轮改动

- `docs/submissions/release/06_其他/代码仓库与运行说明.md` 由“目标运行方式”改写为仓库已实现的状态：写明当前提交范围、已实际执行过的验证、尚未完成的验证、容器与本机两种运行方式。该文件不在 QA 角色的可写路径内，本轮以 Super-Agent 角色修改。
- 新增 `.harness/evidence/QA-04/submission-manifest.json`（清单草稿）与本报告。
- 未修改任何 DOCX、XLSX、产品代码或受保护的验证器。

## 4. 未登记哈希的文件

验证器按文件的原始字节计算 SHA-256，而文本文件的换行符会随检出平台变化（仓库的 `.gitattributes` 只固定了 `.py`、`.json`、`.yml` 的换行）。下列文件因此没有登记哈希，它们仍受 Harness 自身的证据哈希约束：

| 文件 | 原因 |
|---|---|
| `docs/submissions/release/06_其他/代码仓库与运行说明.md` | Markdown，换行符未固定 |
| `docs/testing/e2e-walkthrough.md` | Markdown，换行符未固定 |
| `.harness/evidence/IM-03/adapter-live-run-2026-12-07.json` | 当前工作副本含 CRLF，重新检出后字节会变化 |
| `.harness/evidence/IM-04/adapter-live-run-2026-12-07.json` | 同上 |

## 5. 核查发现

以下问题机器核查不判定，需要队长决定如何处理：

1. **远端落后于本地。** 清单生成时本地领先远端 10 笔：远端 `harness/bootstrap` 指向 `2ba07b7`，本地为 `f7bf083`；此后本任务的提交还会增加领先数，实时值以 `git status -sb` 为准。提交包对应的提交尚未推送，是否推送由队长决定。
2. **仓库默认分支不是评审分支。** 2026-12-09 一次未登录访问 `https://github.com/265532/UnifiedMessagesManagement` 成功，页面显示仓库为 Public，默认分支是 `main`（7 笔提交），其 README 仍是早期结构。评审人打开链接默认看到的是 `main`，不是 `harness/bootstrap`。这是一次访问的数据点，不替代队长本人的复核。
3. **提交包内多份文档的表述与现状不一致。** `00_提交清单.xlsx`、`01_需求分析.docx`、`05_初步验证.docx`（3.4 节）、`06_其他/可行性分析.docx`、`06_其他/设计文档精简版.docx`（第 6 节）仍写着“当前提交以设计工件与静态原型验证为主，平台联调和统一 Web 运行时闭环列入后续实现验证计划”。仓库现在已经实现并留有真机运行证据。这些文件不在 QA 角色的可写路径内，是否改写由队长决定；改写后需要重新生成清单。
4. **根目录 README 过时。** `README.md` 仍写着 `src/main.py` 只提供健康检查接口、未在本机执行 `docker compose up`。该文件不在任何角色的可写路径内，需要队长指定更新人。
5. **已知未完成项。** 纯净 Linux 环境的从零部署演练尚未执行；应用尚未接入 MySQL 与 Redis；平台回执确认的入口尚未接通。运行说明中已如实写明。

## 6. 待队长完成的人工复核

1. 决定是否推送本地提交；推送前先执行 `git ls-remote` 核对远端。
2. 在非作者环境打开仓库链接，确认可以访问，确认评审分支与评审提交。
3. 在 `.harness/evidence/QA-04/submission-manifest.json` 的 `remote` 中填写 `commit`、`reviewed_by`、`reviewed_at`。
4. 更新本报告中的清单 SHA-256 与人工复核状态。
5. 运行 `python .harness/scripts/harness.py verify QA-04 --human-approved-by "廖俊健"`，通过后运行 `python .harness/scripts/harness.py gate G4`。

## 7. 复现方式

```bash
python .harness/scripts/check_submission.py --min-items 4
python .harness/scripts/harness.py validate
python .harness/scripts/harness.py scan-secrets
```

验证器只需要 Python 标准库和本地 git，不联网。
