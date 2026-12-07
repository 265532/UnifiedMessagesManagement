# ADR-0002：独立脚本平台客户端截图的证据等价裁决

| 项 | 内容 |
| --- | --- |
| 状态 | 已采纳（Owner 明确裁决） |
| 日期 | 2026-12-07 |
| 决策人 | 廖俊健（队长 / 真人批准人；姓名依据用户 2026-11-30 自述「我是廖俊健」） |
| 裁决来源 | 2026-12-07 10:12（GMT+8）用户在本对话明确指令「走等价裁决，按 ADR 留痕归档」 |
| 整理 | Super Agent。**AI 未自行选择该路径**：上一轮交接把它列为「属 Super/Owner 权限，AI 不得自行选择」的待裁决项 |
| 适用范围 | 仅 `IM-03`（飞书）/ `IM-04`（钉钉）的 M1 / M2 **证据来源口径** |
| 关联文档 | `docs/平台客户端截图证据核查.md`、`docs/平台接入三项确认归档记录.md`、`docs/飞书凭证联调记录.md`、`docs/钉钉Stream联调记录.md` |

## 背景

`IM-03` / `IM-04` 的验证规则已冻结（`check_connector.py` 8 项阈值），两平台 Adapter 与离线单测均已就位，阈值稳定在 `FAIL (4/8)`；剩余 4 项全部因 `.harness/evidence/IM-03|IM-04/manifest.json` 不存在而失败。

2026-11-30 用户提供了两张平台客户端截图（飞书 10:54、钉钉 10:31），可见真人消息与机器人回复。但这两张图的时间与系统临时目录 `%TEMP%\umm-stream-test` 的**独立临时脚本 + 官方 SDK** 联调完全对应，画面无平台返回码、无 message_id / msgId、无接口或进程标识，因此此前只登记为「证据线索」，未归档为 M1/M2（`docs/平台客户端截图证据核查.md` 第 5、6 节）。

按 AGENTS.md 第 2 节事实源顺序与第 4 节完成定义，是否接受「独立脚本证据等价替代本仓库 Adapter 证据」属验收基线变更，须由 Owner 裁决并留痕。

## 决策

用户以 Owner 身份明确裁决：**接受等价路径**。两张平台客户端截图配合已入库的两份脱敏联调记录，可作为 `IM-03` / `IM-04` 的 M1 / M2 真实收发等价证据归档。

落地方式：

1. 两张截图原图按原始字节复制到 `.harness/evidence/IM-03/` 与 `.harness/evidence/IM-04/`，逐文件绑定 SHA-256。
2. 两份 manifest 以 `evidence_type=real` 表示「证据来自真实平台交互（非 Mock）」——这是 `check_connector.py` 第 8 项要求的取值；**同时**以 `source_type=independent_script` 与 `producer` 字段明确交互由独立脚本产生，而非本仓库 `connectors/` 下的 Adapter。二者是不同维度，不得混为一谈。
3. `confirmed_by` 记录真人确认人，`decision_ref` 指向本 ADR，`boundary_ref` 指向证据核查文档；`limitations` 完整保留第 5 节语义局限。
4. `passes` 仍只由 `harness.py verify <TASK_ID> --human-approved-by <姓名>` 写入。

## 不变项（本裁决明确不触碰）

1. 不改写 `.harness/feature_list.json` 中两任务的 DoD、依赖、`human_required`、`manual`、`verification.files` / `commands`、`owner`、日期。
2. 不修改 `check_connector.py` 的 8 项阈值或任何判定逻辑——**没有降低阈值**。
3. 不手工编辑 `passes` / `last_verification`；不删除、不覆盖既有失败证据（`verify` 对同一 `result.json` 的覆盖属 Harness 自身行为，如实记录）。
4. 不改 `.gitignore`、`roles.json`、`gates.json`、赛题原文或其他需求基线条目；不改 `src/` 与 `connectors/` 下的实现代码。
5. 不改 `docs/平台客户端截图证据核查.md` 第 3～5 节的事实描述与语义局限，只更新其裁决状态。

## 语义局限（随证据永久保留，不得隐去）

1. 两张截图是**平台客户端界面**：画面无 `code=0` / `errcode=0`、无 message_id / msgId、无接口路径或进程标识，无法把回复归因到本仓库任何代码。
2. 平台成功返回码来自已入库的**脱敏联调记录**（飞书 `docs/飞书凭证联调记录.md` 10:54:30 `code=0` / `msg=success`；钉钉 `docs/钉钉Stream联调记录.md` 10:31:51 `errcode=0` / `errmsg=ok`），**不是截图画面内容，也不是本仓库 Adapter 的回执**。
3. 交互由系统临时目录的独立临时脚本 + 官方 SDK 产生；两份联调记录自身写明「未改动 demo 源码、Harness 状态或任何平台配置」。
4. 截图含真人昵称、姓名引用与头像，会话标题可见，**未完全脱敏**；按 `PREP-03` 先例如实记录，不得对外扩散。截图不含任何密钥、token 或 Webhook 地址。按该先例采用**原图入库 + 局限如实标注**，未做打码处理，以保留原始证据完整性与 SHA-256 可复核性；如后续需改为打码版，须替换文件、重算哈希、更新 manifest 并重新 `verify`，不得静默替换。
5. 本裁决是**证据来源口径的等价认定**，不等于「本仓库 `connectors/` Adapter 已完成真实平台调用」，也不等于产品闭环、部署或平台侧完整回调链路已验证。
6. 两任务的 `passes=true` 仅表示「按冻结的 8 项阈值与本 ADR 的证据口径通过 `verify`」，不得对外表述为平台侧完整闭环已验证。

## 证据清单

| 任务 | 截图（仓库内路径） | SHA-256 | manifest | 旁证记录 |
| --- | --- | --- | --- | --- |
| IM-03 飞书 | `.harness/evidence/IM-03/feishu-receive-send-2026-11-30.png` | `d7cf569f70c7399b173d5c5a90cd048a97979803afcaa7d0d5b4773aaca5acfb` | `.harness/evidence/IM-03/manifest.json` | `docs/飞书凭证联调记录.md` |
| IM-04 钉钉 | `.harness/evidence/IM-04/dingtalk-receive-send-2026-11-30.png` | `591322257d4e4b06c8ae364ff2f0bea74e8cb2c19eaa309f338e444bfc5a606b` | `.harness/evidence/IM-04/manifest.json` | `docs/钉钉Stream联调记录.md` |

> 同一张截图同时呈现入站消息与出站回复，故 `receive` / `send` 两个观测条目引用同一文件，并以 `same_frame_as_send` / `same_frame_as_receive` 与 `observation` 如实标注，不虚构第二份独立文件。

## 审批与留痕

- 批准人：廖俊健。姓名依据用户 2026-11-30 本人自述；本次裁决由用户 2026-12-07 明确下达，AI 未代拟姓名或裁决。
- `verify` 的 `--human-approved-by "廖俊健"` 由真人在命令中显式传入，符合 AGENTS.md 第 4 节。
- 本 ADR、两份 manifest、两张截图与两份 `verify` 证据随同一提交入库；合并 `main` 时仍须 `.github/CODEOWNERS` Owner 审查与必需 CI 状态检查。
- 与 AGENTS.md 第 7 节的关系：`IM-04` 此前两次 `verify` 失败属「缺 M2 证据」的自动重试；本轮有**新证据 + Owner 基线裁决 + 真人批准人**，属用户明确指令下的新验证周期，不是「无新证据的重复重试」。

## 失效条件

若后续发现截图被修改、SHA-256 与 manifest 不匹配、或截图内容与联调记录不一致，本裁决自动失效，相关 `passes` 须重新验证；是否回到「本仓库 Adapter 真实收发」的严格路径，由 Super/Owner 另行裁决。
