# PROD-15 设计：入站附件下载并入主产品

- 任务：`.harness/feature_list.json` → PROD-15（G8 / phase 8 / Must，依赖 PROD-08）
- 契约依据：ADR-0007「附件下载路由（内部 id 映射，不接受路径参数）」
- 实施日期：2026-12-20
- 关联：`src/runtime/attachments.py`、`src/runtime/app.py`、`src/runtime/transports.py`、
  `connectors/feishu_adapter.py`、`connectors/dingtalk_adapter.py`、`src/core/mapping.py`、
  `contracts/openapi.json`、`web/src/api/client.js`、`web/src/components/ConversationReply.vue`、
  `tests/test_prod15_inbound_files.py`

## 1. 目标与边界

把 `prototype/file_transfer/` 已验证的「校验 + 内容寻址 + SHA-256 复核」思路并入主产品：

1. 入站消息 `content.attachments[]`（冻结契约字段 `file_name` / `mime_type` / `size_bytes` /
   `platform_file_id` / `checksum_sha256`）按声明白名单校验后，经平台下载通道取字节；
2. 下载后计算 SHA-256，与声明 `checksum_sha256`（如有）比对；落**内容寻址** blob
   （`<blob_dir>/<sha256>`，默认 `.runtime/attachments/`，可用 `UM_ATTACHMENT_DIR` 覆盖），
   回读复核哈希；元数据落 `attachments` 侧表；
3. 附件清单与下载入口接入工作台（`ConversationReply.vue` 原消息区下方）。

边界（如实登记）：平台下载走注入的 `Adapter.download_media()` / MockTransport，**不连接
真实平台**；真实 `transports.py` 的 `media_download` 分支按官方接口形状实现但未做真机联调。
MIME 白名单按声明 + 扩展名（不做魔数嗅探）；下载先读入内存再按上限拒绝（不流式）；不改
`messages` 表、不改 status/version、不写 outbox、不发送；`attachments` 声明变化后重新下载
会覆盖旧记录。`prototype/file_transfer/` 原样保留、不反向依赖。

## 2. 数据模型（attachments 侧表）

与运行时同库同连接（SQLite/MySQL 双后端 DDL 幂等），主键 `(message_id, attachment_index)`。

| 列 | 说明 |
|---|---|
| message_id | 入站消息 id（内部数字 id） |
| attachment_index | 该消息 `content.attachments[]` 下标（0-based） |
| file_name / mime_type / size_bytes | 净化后的文件名、白名单 MIME、**实算**字节数 |
| platform_file_id | 平台文件标识（飞书 `file_key` / 钉钉 `downloadCode`，兼容 `media_id`） |
| sha256 / storage_key | 内容 SHA-256；blob 路径即 `<blob_dir>/<sha256>` |
| downloaded_at | 落地时间（ISO-8601 UTC） |

## 3. 白名单与校验（与原型同口径）

- 扩展名（`ALLOWED_EXTENSIONS`）：`txt md csv json log pdf png jpg jpeg gif webp bmp doc docx
  xls xlsx ppt pptx zip mp4 opus mp3`；MIME 白名单 `ALLOWED_MIME_TYPES` 对应上述类型 +
  `application/octet-stream`；默认上限 `MAX_ATTACHMENT_BYTES = 8 MiB`。
- `safe_file_name`：去路径（`\` `/` 取最后一段）、去控制字符、拒绝空/`.`/`..`/超长（>200）。
- 校验顺序：声明结构 → 扩展名 → MIME → 声明 size（非负整数，>上限 422）→ `platform_file_id`
  存在性（缺失 409）→ 下载 → 非空、实际大小 ≤ 上限 → SHA-256 → 声明校验和比对（不符 422
  `checksum_mismatch`，不落库不落盘）→ 写 blob → 回读复核 → 写元数据。
- 错误映射（`AttachmentError(status, code, message)`）：404 `attachment_not_found` /
  `blob_missing`；409 `attachment_not_linked`；422 `unsupported_file_type` /
  `unsupported_mime` / `file_too_large` / `empty_file` / `checksum_mismatch` /
  `invalid_file_name`；502 `download_failed` / `download_unavailable` / `platform_unavailable`；
  500 `blob_corrupt`。
- 重复下载：已落地且 blob 存在 → 直接读缓存（`cached=True`，不再请求平台）；blob 被删/被篡改
  则失败关闭（`blob_missing` / `blob_corrupt`），不会悄悄返回坏数据。

## 4. 平台入站与下载通道

- **归一化**：`FeishuAdapter.normalize` 识别 `message_type=file|image`，把 `file_key` /
  `image_key` 映射为 `content.attachments[0].platform_file_id`；`DingTalkAdapter.normalize`
  识别 `msgtype=file|image`，把 `downloadCode`（兼容 `media_id`）映射为 `platform_file_id`；
  `mapping.to_unified` 把 `attachments` 原样带入 `content.attachments[]`（纯文本消息不受影响）。
- **下载**：`Adapter.download_media(platform_file_id, message_id)` → 调 `transport` 的
  `{"channel":"media_download", ...}`；`transports.py` 新增 `get_bytes()` 与两平台
  `media_download` 分支（飞书 `GET im/v1/messages/{message_id}/resources/{file_key}?type=file`；
  钉钉 `POST v1.0/robot/messageFiles/download` 取 `downloadUrl` 再 GET 二进制）；
  离线测试用 MockTransport 返回 `{"content_bytes": ...}`，**不发任何网络请求**。
- **默认下载器**（app.py）：`adapters[platform].download_media(file_id, platform_message_id)`；
  平台未装配/未提供方法 → 502 失败关闭（不伪造成功）；`create_app(..., attachment_downloader=)`
  可注入测试用 downloader。

## 5. API（契约增量，ADR-0007：25 → 27 路径 / 49 → 51 schema）

| 方法与路径 | 说明 |
|---|---|
| `GET /api/v1/messages/{messageId}/attachments` | 清单（登录用户可读）：`{items: AttachmentItem[], total}`；未落地项 `downloaded=false` 且 `sha256` 为声明校验和或 null |
| `POST /api/v1/messages/{messageId}/attachments/{attachmentIndex}/download` | 下载并落地一条附件（幂等，成功后写 `attachment.download` 审计），返回 `AttachmentItem` |
| `GET .../attachments/{attachmentIndex}/download` | 未落地时按 POST 同口径下载/校验/落地后返回字节；响应头 `Content-Disposition`（ASCII 回退 + `filename*=UTF-8''…`）、`X-Content-SHA256`、`X-Content-Type-Options: nosniff`、`Cache-Control: no-store` |

鉴权：全部要求登录会话（未登录 401）；任意已登录角色可读/下载（值班员需要看附件）。
越权/未找到消息 404；索引越界 404；校验失败 422；平台未装配/下载异常 502；缺 `platform_file_id` 409。
审计：每次成功下载（POST 或 GET）写 `attachment.download`（object_id=`<message_id>:<index>`，
result=`ok`，actor=登录用户名）；`AuditLogEntry.action` 枚举同步。

## 6. 前端接线

- `client.js`：`API_ROUTES.attachments` / `attachmentDownload`；`expand()` 支持
  `{attachmentIndex}`；新增 `listAttachments(messageId)`、`downloadAttachment(messageId, index)`
  （POST）、`attachmentDownloadUrl(messageId, index)`（GET 链接）。
- `ConversationReply.vue`：`watch` 消息 id → `listAttachments`；原消息块下方渲染附件清单
  （文件名、MIME、格式化大小、未下载「待下载」标签、`<a href=attachmentDownloadUrl>`「下载」）。
  下载走带 Cookie 的 GET，未落地时服务端自动校验并落地；刷新消息后 `downloaded` 变为 true。
- `styles.css`：`.conv-attachments` / `.att-list` / `.att-row` / `.att-name` / `.att-link`
  （复用既有令牌，暗/亮主题自适应）。

## 7. 验证映射（tests/test_prod15_inbound_files.py，35 项）

- `AttachmentStoreUnitTests`：内容寻址与去重、blob 篡改/缺失失败关闭、路径穿越净化、白名单、
  未落地清单标注。
- `DownloadUnitTests`：成功落地 + 缓存幂等、校验和不符/相符、扩展名/MIME 拒绝、声明/实际
  超限、空文件/非字节/下载器异常、缺 platform_file_id / 无下载器 / 越界索引、clear_all。
- `AdapterFileTests`：飞书/钉钉文件事件归一化带 `platform_file_id`、`to_unified` 保留 attachments、
  两平台 `download_media` MockTransport 载荷、无 transport / 错误响应失败关闭、纯文本不变。
- `AttachmentHttpTests`：未登录 401、清单/未下载→已下载、POST 元数据+SHA、GET 字节+响应头、
  错误映射 404/422/502、校验和不符不落库、无通道失败关闭、`attachment.download` 审计 +
  agent 可读可下、两平台 MockTransport 端到端。
- `AttachmentContractAndWiringTests`：OpenAPI 2 路径 / 2 schema / 审计枚举、client 方法/路由在
  契约内、`ConversationReply` 附件入口、app/transports/adapter 接线。
- `MySQLAttachmentParityTests`：`UM_TEST_MYSQL_URL` 存在时真实 MySQL 写入/清单/读 blob 对照（默认跳过）。

口径：离线单测 + 内存库 + 临时 blob 目录 + MockTransport；未连接真实平台、未发送真实消息。
