# 文件传输 · 双向闭环独立原型

> 本目录是**独立新增原型**，用于验证「传输文件」功能的价值与实现路径。它不是把功能并入主产品，
> 不改动任何 Harness 已绑定证据文件，也不产生任何 Harness / 验收证据。
> 平台调用一律为离线 `MockTransport`，**不连真实平台、不读取真实凭据、不向真实用户发消息**。
> 界面与时间线里的 `errcode=0` / `code=0` 均为 mock 响应，不代表平台连通或真机验收。

## 1. 为什么做成独立原型

| 层 | 核查结论 |
|---|---|
| 契约层（G2 冻结） | `contracts/message.schema.json` 已有 `message_type=file` 与 `content.attachments[]`（5 字段）；`contracts/schema.sql` 有 `attachments` 表；`contracts/openapi.json` 有 `ReplyAttachment` 与 `ReplyMessageRequest.attachments` |
| 传输/适配器 | `src/runtime/transports.py` 已实现钉钉 `media/upload`、飞书 `im/v1/files` / `im/v1/images`；两个 Adapter 已有 `upload_media()` 及 file/image 出站载荷组装（PROD-02） |
| 实际缺口 | 后端无文件上传/下载端点，`/reply` 只收元数据不收字节流；运行时无附件落地、`storage_path`、哈希校验；`web/src/` 无上传/下载 UI；入站文件消息（`platform_file_id` → 下载展示）未接线 |

项目当前 `38/38`、G0–G7 全闭，`contracts/` 是 G2 冻结契约，改已绑定文件会让已通过任务级联失效。
因此本轮按「**纯新增、可逆、离线**」推进，先验证方案再决定是否立项。

## 2. 已实现的闭环

```
入站：平台文件事件（离线注入）→ 文件名净化 / 类型与大小校验 → 内容寻址落盘 + SHA-256
      → 统一消息（message_type=file，attachments[] 契约形状）→ received → stored
展示：→ displayed → processed → 下载（重新校验 SHA-256 与契约 checksum 一致）
出站：选择文件 → 复用既有 Adapter.upload_media（钉钉 media_id / 飞书 file_key）
      → 复用 build_send_payload（钉钉 sampleFile / 飞书 msg_type=file）
      → 复用 send 的重试与幂等编排 → outbound 消息 replying → replied
回流：入站消息 replying → replied →（模拟回执）confirmed；全程状态时间线可查
```

复用的都是仓库既有代码，本目录**没有复制或改写** Adapter / transport 逻辑，只注入离线 I/O。

- 幂等：入站 `platform_event_id`、出站 `client_request_id`，重复请求返回原记录。
- 校验：空文件、>8 MiB、扩展名/MIME 白名单、非法状态跃迁、路径穿越、blob 标识、SHA-256 篡改，均失败关闭。
- 存储：消息态 `state.json` 原子写，文件字节按 SHA-256 内容寻址存 `blobs/<sha>`，下载只按内部 id 映射，绝不接受路径参数。
- 形状对齐：`content.attachments[]` 严格只含契约允许的 5 个字段；原型元数据（blob、storage_path、mock、平台调用）放在消息级 `prototype` 对象，不污染契约字段。

## 3. 运行

```bash
# 启动原型服务（仅监听 127.0.0.1，无认证，勿暴露到公网）
python prototype/file_transfer/server.py --port 8010
# 浏览器打开 http://127.0.0.1:8010/

# 一键闭环演示（纯服务层，临时目录，飞书 + 钉钉各一条完整闭环）
python prototype/file_transfer/demo.py

# 离线单测（21 项）
python -m unittest discover -s prototype/file_transfer -p "test_*.py" -v
```

页面操作顺序：右侧「注入入站」→ 左侧选中该消息 →「标记已展示」→「标记已处理」→「下载附件」
→ 选择回复文件并「上传并回复」→「回执确认」。左侧可切换查看入站/出站两条消息与时间线。

### HTTP 接口

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` | 原型状态（mode=offline-prototype） |
| GET | `/api/messages`、`/api/messages/{id}`、`/api/messages/{id}/timeline` | 列表 / 详情 / 时间线 |
| GET | `/api/files/{id}/download` | 附件下载，服务端复核 SHA-256 |
| POST | `/api/inbound` | multipart：`platform`、`platform_event_id`、`file`，可选 `platform_file_id`、`mime_type`、`sender`、`text` |
| POST | `/api/messages/{id}/displayed`、`/process`、`/confirm` | 状态推进 |
| POST | `/api/messages/{id}/reply` | multipart：`file`、`client_request_id`，可选 `text` |

统一错误响应：`{code, message, retryable, mock}`。

## 4. 治理边界（务必如实转述）

- **未改动** `contracts/`、`src/runtime/app.py`、`src/core/`、`web/src/`、`web/package.json`、
  `.harness/feature_list.json`、`gates.json`、`roles.json`、任何 `evidence/`，也未改 `AGENTS.md` / `README.md`。
  新增文件均在未绑定路径，理论上不触发 SHA-256 证据级联；实测校验结果见本轮交接记录。
- **不是** Harness 任务、不改变任何 `passes`、不参与门禁、不替代 CL-02 / CL-04 等交付物。
- **不是** 平台连通证据。真实发消息、真实凭据接入、真机联调须 Owner 单独明确授权（AGENTS.md §6）。
- 服务无认证、仅本地回环；`state.json` 与 `blobs/` 落在 `prototype/file_transfer/.storage/`，由**本目录** `.gitignore` 排除（根 `.gitignore` 属 IM-01 文件证据，本轮未改）。

## 5. 若要正式立项（后续由 Owner 决定，本轮未做）

1. 由 Arch/Super 定范围：入站文件下载（平台 `file_key` / `media_id` → 落地）与出站上传是否都纳入，
   附件是否需要 DB 持久化（现契约 `attachments` 表已存在）、大小/类型/留存策略、鉴权与防病毒策略。
2. 契约变更需 ADR + 审批（G2 后口径）；`openapi.json` 增加上传/下载端点会触发其 8 个绑定任务级联。
3. 新增 Harness 任务并**先单独提交冻结验证规则**（`verification.ready=false` 不得开工），
   再按依赖顺序 `verify`，人工任务须 `--human-approved-by 廖俊健`。
4. 前端接线会触碰 `web/src/App.vue`、`api/client.js`、`MessageWorkbench.vue` 等已绑定文件，
   需事前按 `feature_list.json` 实算闭包并准备级联重验。
