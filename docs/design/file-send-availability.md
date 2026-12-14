# PROD-02 文件发送双 Adapter 设计与实测口径

任务：PROD-02（Dev-Connector，due 2026-12-17，human_required=true）。
目标：钉钉/飞书双 Adapter 支持文件与图片发送，msgKey/msg_type 依官方文档；失败走既有
send_failed/retry 语义；真机发文件证据须 Owner 另行批准真实发送。

## 候选接口（官方文档核实，2026-12-15）

- 钉钉上传媒体：POST https://oapi.dingtalk.com/media/upload（multipart 字段名 media，
  type=image|file，file 最大 20MB，支持 doc/docx/xls/xlsx/ppt/pptx/zip/pdf/rar），返回 media_id
  可复用。文档：https://open.dingtalk.com/document/development/upload-media-files
- 钉钉机器人文件消息：msgKey=sampleFile，msgParam={mediaId, fileName, fileType}
  （fileType 支持 xlsx/pdf/zip/rar/doc/docx）；图片 msgKey=sampleImageMsg，msgParam={photoURL=media_id}。
  文档：https://help.dingtalk.io/open/development/robot-message-type
- 飞书上传文件：POST https://open.feishu.cn/open-apis/im/v1/files（multipart：file_type∈
  opus/mp4/pdf/doc/xls/ppt/stream、file_name、file，≤30MB 非空），返回 file_key；
  图片 POST im/v1/images（image_type=message）返回 image_key。
  文档：https://open.feishu.cn/document/server-docs/im-v1/file/create?lang=zh-CN
- 飞书发送：msg_type=file，content={"file_key":…}；msg_type=image，content={"image_key":…}。
  文档：https://open.larkoffice.com/document/server-docs/im-v1/message-content-description/create_json

## 实现接缝（已落地，离线单测 13/13、全量 248/248 绿）

- transports.post_multipart：标准库 multipart/form-data 构造；media_upload 通道双平台装配。
  钉钉 oapi 与新版 accessToken 不兼容时回退旧版 gettoken（errcode 40014/40001/42001 触发，
  回退事实将记录于真机 findings，不隐藏）；飞书 99991668 重取 token 重试一次（沿用既有口径）。
- Adapter.build_send_payload 增加 media 分支：钉钉仅 robot_chat 通道（session_webhook/webhook
  发文件失败关闭）；飞书 reply/im_send 支持 file+image，webhook 仅 image（file 失败关闭）。
  缺 media_id/file_key/image_key 一律拒绝发送（失败关闭）。
- Adapter.upload_media(content, kind, file_name)：空文件/缺文件名/未装配 transport 失败关闭；
  上传失败抛 AdapterError，由 outbox 既有异常路径落 send_failed。
- outbox/repo/app：reply 受理可选 media 引用，随 outbox_events.payload_json 持久化；发送线程
  据此构造媒体载荷；失败/重试状态机不变（send_failed → mark_retrying → replying → replied）。

## 失败语义与边界

- 上传失败、平台拒收、缺标识：均走既有 send_failed/retry，单测 tests/test_file_send.py 以
  Mock transport/Adapter 验证（不触网），含一次失败后重试成功断言。
- 凭据仅环境变量/本地 .env；证据落盘脱敏（media_id/file_key 仅 SHA-256 前 32 位）。
- 静态判定边界：单测绿 ≠ 真机已发；check_prod_file_send 8 项阈值中真机项以证据 JSON 为准。

## 实测计划（待 Owner 批准真实发送后执行）

scripts/live_file_probe.py --approved-by "廖俊健"：对 Owner 已触发的测试会话（钉钉单聊 id6、
飞书群 id8）各发一条 pdf 文件与一条 png 图片（共 4 条），记录 errcode/code 与 http_status；
未批准前不执行、不冒充。实测结果与批准留痕写入 docs/testing/prod02-file-send-report.md。